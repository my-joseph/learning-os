"""JSON bridge for the Practice Studio "My words" session (local, deterministic, no model calls).

Practice Studio calls this module once per request: `python -m english_engine.word_session`, one JSON object on stdin
(`{"cmd": ..., ...}`), one JSON object on stdout. It plans a session from the local vocabulary snapshot and the
word-stage store, hands out ONE public item at a time, grades answers on the server and records text-free attempts
through `english_engine.word_stages`. Answer keys, accepted sets and the learner's other words never leave this process.

Privacy: the plan and summary views carry opaque ids and counts only. A word's text appears only in the one item being
asked (`item`), in the explicit `words` list, or in the answer reveal after an answer. `originalLine` and `metIn` appear
only in the stage-1 meet card returned by `item`. Errors are short codes: no learner text is ever put in an error.

Design and rules: docs/english_word_fluency.md.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

from english_engine import sentence_progress, vocab_bank
from english_engine import word_items as wi
from english_engine import word_stages as ws

SPEED_ROUND_MAX = 6  # words in one optional speed round (provisional)
MAX_ANSWER_CHARS = 200
MAX_LATENCY_MS = 10 * 60 * 1000
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_SKIP_FLAGS = ("duplicate", "check-spelling")  # not offered as new words until the learner has cleaned them up
MODES = ("due", "speed", "retry")
LISTS = ("slipping", "exhausted", "missing")
USAGE_FILE = "usage_checks.json"  # learner-authored closed usage checks (stage 4), optional, under progress/_english/
HINT_FILE = (
    "hints.json"  # which items had a hint in which session (opaque ids): the server, not the client, decides "help"
)
MAX_USAGE_BYTES = 256 * 1024
MAX_CHECK_WORDS = 2000
MAX_CHECKS_PER_WORD = 20
MAX_HINTS = 300


class BridgeError(Exception):
    """A short error code the caller maps to an HTTP status. Never carries learner text."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class Context:
    state: str  # ok | no_bank | empty_bank
    today: str
    entries: list[dict[str, Any]]
    by_id: dict[str, dict[str, Any]]
    store: dict[str, Any]
    usage: dict[str, list[dict[str, Any]]]  # opaque word id -> authored closed usage checks
    usage_status: str  # missing | ok | invalid
    seen_sentences: frozenset[str] = frozenset()
    skipped_sentences: frozenset[str] = frozenset()


def _valid_check(check: Any) -> bool:
    if not isinstance(check, dict) or set(check) != {"prompt", "options", "answer"}:
        return False
    prompt, options, answer = check["prompt"], check["options"], check["answer"]
    return (
        isinstance(prompt, str)
        and 1 <= len(prompt) <= 300
        and isinstance(options, list)
        and 3 <= len(options) <= 6
        and all(isinstance(o, str) and 1 <= len(o) <= 120 for o in options)
        and isinstance(answer, int)
        and not isinstance(answer, bool)
        and 0 <= answer < len(options)
    )


def _load_usage(by_id: dict[str, dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], str]:
    """The learner's own closed usage checks from `progress/_english/usage_checks.json` (stage 4 has no other source yet).

    Format: {"version": 1, "checks": {"<word or w_<16 hex> id>": [{"prompt": str, "options": [3-6 str], "answer": int}]}}.
    A missing file means stage 4 has no items. A file outside `_english/` (a symlink), too large or of the wrong shape is
    refused as a whole ("invalid"); a single check that fails an item rule (a leak, Thai text) is skipped later."""
    try:
        path = ws._assert_in_english_dir(ws.english_dir() / USAGE_FILE)
    except ValueError:
        return {}, "invalid"
    if not path.exists():
        return {}, "missing"
    try:
        if path.stat().st_size > MAX_USAGE_BYTES:
            return {}, "invalid"
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, "invalid"
    checks = data.get("checks") if isinstance(data, dict) else None
    if (
        not isinstance(checks, dict)
        or set(data) != {"version", "checks"}
        or data["version"] != 1
        or len(checks) > MAX_CHECK_WORDS
    ):
        return {}, "invalid"
    by_word: dict[str, list[str]] = {}
    for wid, entry in by_id.items():
        by_word.setdefault(wi.normalize(entry["word"]), []).append(wid)
    out: dict[str, list[dict[str, Any]]] = {}
    for key, items in checks.items():
        if not isinstance(key, str) or not 1 <= len(key) <= 80 or not isinstance(items, list):
            return {}, "invalid"
        if not 1 <= len(items) <= MAX_CHECKS_PER_WORD or not all(_valid_check(c) for c in items):
            return {}, "invalid"
        targets = [key] if ws.ID_PATTERNS["wordId"].match(key) else by_word.get(wi.normalize(key), [])
        for wid in targets:
            if wid in by_id:
                out.setdefault(wid, []).extend(items)
    return out, "ok"


def _load(today: str) -> Context:
    ws._parse_date(today)
    store = ws.load_store()
    try:
        bank = vocab_bank.load_bank()
    except (FileNotFoundError, json.JSONDecodeError):
        return Context("no_bank", today, [], {}, store, {}, "missing")
    entries = [e for e in bank.get("entries", []) if e.get("id") and e.get("word")]
    by_id = {ws.opaque_word_id(e["id"]): e for e in entries}
    usage, usage_status = _load_usage(by_id)
    seen, skipped = sentence_progress.excluded_sentences()
    return Context(
        "ok" if entries else "empty_bank",
        today,
        entries,
        by_id,
        store,
        usage,
        usage_status,
        seen,
        skipped,
    )


@contextlib.contextmanager
def _locked():
    """Serialise read-modify-write of the store across concurrent requests (a lock file inside `_english/`)."""
    folder = ws.english_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".word_stages.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _practice_day(today: str) -> tuple[dict, dict, int]:
    """Open or resume today's time box under the shared lock."""
    ws._parse_date(today)
    now = time.time_ns() // 1_000_000
    state = sentence_progress.load()
    previous = state.get("daily")
    day = sentence_progress.practice_day(state, today, now, start=True)
    if not day or day["expires"] <= now:
        raise BridgeError("time_box")
    if day is not previous:
        sentence_progress.save(state)
    return state, day, day["expires"] - now


def _reserve_due(state: dict, day: dict, item_id: str) -> None:
    if item_id in day["wordDue"]:
        return  # Resuming an item or doing its same-round retest uses its original slot.
    if sentence_progress.remaining_due(day) <= 0:
        raise BridgeError("cap")
    day["wordDue"].append(item_id)
    sentence_progress.save(state)


# --- Items -----------------------------------------------------------------------------------------------------------
def _days_since_meet(ctx: Context, word_id: str) -> int:
    word = ctx.store["words"].get(word_id)
    if not word:
        return 0
    return max(0, (date.fromisoformat(ctx.today) - date.fromisoformat(word["introduced"])).days)


def _build(ctx: Context, word_id: str, stage: int) -> list[dict[str, Any]]:
    entry = ctx.by_id[word_id]
    pool = [e for e in ctx.entries if e is not entry]
    return wi.build_items(
        entry,
        stage,
        pool=pool,
        days_since_meet=_days_since_meet(ctx, word_id),
        usage_checks=ctx.usage.get(word_id),
        seen_sentences=ctx.seen_sentences,
        skipped_sentences=ctx.skipped_sentences,
    )


def _target_stage(stage: int) -> int:
    """The stage whose items give the next piece of evidence for a word at `stage`."""
    return min(max(stage, 0) + 1, 4)


def _fresh_for(ctx: Context, word_id: str, stage: int) -> list[dict[str, Any]]:
    return wi.remaining_items(_build(ctx, word_id, stage), ctx.store)


def _find_item(ctx: Context, word_id: str, item_id: str | None, stage: int | None) -> dict[str, Any]:
    if word_id not in ctx.by_id:
        raise BridgeError("unknown_word")
    stages = (stage,) if stage else (1, 2, 3, 4)
    for st in stages:
        for item in _build(ctx, word_id, st):
            if item_id is None or item["itemId"] == item_id:
                return item
    raise BridgeError("stale_item")


def _expected_text(ctx: Context, item: dict[str, Any]) -> str:
    """The answer to show after a result: the word to practise, or the option the key points at."""
    if item.get("options"):
        wanted = {wi.normalize(a) for a in item["accepted"]}
        for option in item["options"]:
            if wi.normalize(option) in wanted:
                return option
    if item["type"] == wi.T_CLOZE_SENTENCE and item["accepted"]:
        return item["accepted"][0]
    return ctx.by_id[item["wordId"]]["word"]


# --- Plan ------------------------------------------------------------------------------------------------------------
def _new_candidates(ctx: Context, room: int) -> list[str]:
    """Words not met yet that can be practised afterwards (stage 2 or 3 items exist), in bank order, lazily."""
    out: list[str] = []
    for wid, entry in ctx.by_id.items():
        if len(out) >= room:
            break
        if wid in ctx.store["words"] or any(f in entry.get("flags", []) for f in _SKIP_FLAGS):
            continue
        pool = [e for e in ctx.entries if e is not entry]
        ready = wi.build_items(
            entry, 2, pool=pool, days_since_meet=wi.NEAR_AFTER_DAYS,
            seen_sentences=ctx.seen_sentences, skipped_sentences=ctx.skipped_sentences,
        ) or _build(ctx, wid, 3)  # fmt: skip
        if ready:
            out.append(wid)
    return out


def _speed_state(ctx: Context, device: str | None) -> dict[str, Any]:
    eligible, ready = 0, []
    for wid, word in ctx.store["words"].items():
        if wid not in ctx.by_id or ws.evaluate_word(word)["stage"] < ws.SPEED_MIN_STAGE:
            continue
        eligible += 1
        typed = [i for i in _fresh_for(ctx, wid, 3)]
        if typed and len(ready) < SPEED_ROUND_MAX:
            ready.append({"wordId": wid, "itemId": typed[0]["itemId"]})
    trials = 0
    if device:
        valid = [t for t in ctx.store["calibration"].get(device, []) if 0 < t["ms"] <= ws.SPEED_MAX_LATENCY_MS]
        trials = len(valid)
    return {
        "eligible": eligible,
        "ready": ready,
        "calibrationTrials": trials,
        "calibrationNeeded": max(0, ws.CALIBRATION_MIN_TRIALS - trials) if ready else 0,
    }


def plan(today: str, device: str | None = None) -> dict[str, Any]:
    """The session plan: opaque ids and counts only (no word text, no prompts, no keys)."""
    if device is not None and not ws.ID_PATTERNS["device"].match(device):
        raise BridgeError("bad_request")
    ctx = _load(today)
    caps = {
        "maxDueItems": ws.MAX_DUE_ITEMS_PER_SESSION,
        "maxNewPerDay": ws.MAX_NEW_PER_DAY,
        "newToday": len(ws.introduced_on(ctx.store, today)),
        "minutes": sentence_progress.PRACTICE_MINUTES,
    }
    if ctx.state != "ok":
        return {"state": ctx.state, "today": today, "caps": caps, "due": [], "new": [], "speed": None}
    planned = ws.plan_session(ctx.store, today)
    day = sentence_progress.load().get("daily")
    reserved = set(day["wordDue"]) if day and day["day"] == today else set()
    slots = sentence_progress.remaining_due(day) if day and day["day"] == today else ws.MAX_DUE_ITEMS_PER_SESSION
    due: list[dict[str, str]] = []
    offered: set[str] = set()
    out_of_items = deferred = 0
    for slot in planned["due"] + planned["deferred"]:
        wid = slot["wordId"]
        if wid not in ctx.by_id:
            continue  # the word left the bank
        status = ws.evaluate_word(ctx.store["words"][wid], ws.calibration_baselines(ctx.store))
        fresh = _fresh_for(ctx, wid, _target_stage(status["stage"]))
        if not fresh:
            out_of_items += 1
        else:
            iid = fresh[0]["itemId"]
            if iid in offered:
                continue
            if iid not in reserved:
                if slots <= 0:
                    deferred += 1
                    continue
                slots -= 1
            offered.add(iid)
            due.append({"wordId": wid, "itemId": iid})
    room = max(0, ws.MAX_NEW_PER_DAY - caps["newToday"])
    new = ws.plan_session(ctx.store, today, _new_candidates(ctx, room))["new"] if room else []
    speed = _speed_state(ctx, device)
    nothing = not due and not new and not speed["ready"]
    return {
        "state": "ok",
        "today": today,
        "caps": caps,
        "due": due,
        "deferred": deferred,
        "outOfItems": out_of_items,
        "new": [{"wordId": w} for w in new],
        "speed": speed,
        "nothing": nothing,
        "usageChecks": ctx.usage_status,
    }


# --- Item, hint, words list ------------------------------------------------------------------------------------------
def item(
    today: str, word_id: str, item_id: str | None = None, stage: int | None = None, *, mode: str = "due"
) -> dict[str, Any]:
    """ONE public item (no key). The stage-1 meet card also carries the local-only scene fields."""
    with _locked():
        ctx = _load(today)
        found = _find_item(ctx, word_id, item_id, stage)
        state, day, _ = _practice_day(today)
        out: dict[str, Any] = {"item": wi.public_item(found)}
        if found["type"] == wi.T_MEET:
            entry = ctx.by_id[word_id]
            raw_sentence = entry.get("sentence") or ""
            if raw_sentence.strip() and sentence_progress.sentence_id(raw_sentence) in ctx.skipped_sentences:
                entry = {**entry, "sentence": ""}
            out["card"] = wi.meet_card(entry)
        elif mode == "speed":
            _check_target(ctx, found, mode)
        else:
            _reserve_due(state, day, found["itemId"])
    return out


def _hint_path():
    return ws._assert_in_english_dir(ws.english_dir() / HINT_FILE)


def _load_hints() -> list[list[str]]:
    """Pairs [session id, item id] that had a hint: opaque ids only, newest last."""
    try:
        raw = json.loads(_hint_path().read_text(encoding="utf-8"))["hints"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    ok = ws.ID_PATTERNS
    return [p for p in raw if isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p)
            and ok["session"].match(p[0]) and ok["itemId"].match(p[1])]  # fmt: skip


def _save_hints(pairs: list[list[str]]) -> None:
    path = _hint_path()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"version": 1, "hints": pairs[-MAX_HINTS:]}) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _check_target(ctx: Context, found: dict[str, Any], mode: str) -> dict[str, Any]:
    """Answers and hints are accepted only for the item the plan would ask now: the word's target stage (stage + 1, at
    most 4), or a typed stage-3 item for a word at stage 4 or higher in a speed round. Returns the word's status."""
    word = ctx.store["words"].get(found["wordId"])
    if word is None:
        raise BridgeError("unknown_word")
    status = ws.evaluate_word(word, ws.calibration_baselines(ctx.store))
    if mode == "speed":
        ok = status["stage"] >= ws.SPEED_MIN_STAGE and found["stage"] == 3 and found["options"] is None
    else:
        ok = found["stage"] == _target_stage(status["stage"])
    if not ok:
        raise BridgeError("not_target")
    return status


def hint(today: str, word_id: str, item_id: str, session: str) -> dict[str, Any]:
    """The Thai gloss as a last hint. The server remembers it (per session and item), so the later answer counts as
    helped whatever the client says."""
    session_id = ws.opaque_id("session", _token(session))
    with _locked():
        ctx = _load(today)
        found = _find_item(ctx, word_id, item_id, None)
        if found["type"] == wi.T_MEET:
            raise BridgeError("bad_request")
        _check_target(ctx, found, "due")
        if not found.get("hasHint"):
            raise BridgeError("no_hint")
        state, day, _ = _practice_day(today)
        _reserve_due(state, day, item_id)
        pairs = _load_hints()
        if [session_id, item_id] not in pairs:
            pairs.append([session_id, item_id])
            _save_hints(pairs)
    return {"hint": ctx.by_id[word_id].get("meaningTh", "")}


def _slipping(store: dict[str, Any], word_id: str, status: dict[str, Any]) -> bool:
    counted = [a for a in store["words"][word_id]["attempts"] if a["kind"] in ("grasp", "recall", "usage")]
    last_missed = bool(counted) and counted[-1]["result"] == ws.RESULT_MISS
    return status["drops"] > 0 or last_missed


def _classify(ctx: Context) -> dict[str, Any]:
    baselines = ws.calibration_baselines(ctx.store)
    by_stage = {str(s): 0 for s in range(1, 6)}
    slipping: list[str] = []
    exhausted: list[str] = []
    missing: list[str] = []
    unmeasured = 0
    for wid, word in ctx.store["words"].items():
        status = ws.evaluate_word(word, baselines)
        if status["stage"] < 1:
            continue
        by_stage[str(status["stage"])] += 1
        if status["fluent"] == ws.NOT_MEASURED:
            unmeasured += 1
        if wid not in ctx.by_id:
            continue
        if _slipping(ctx.store, wid, status):
            slipping.append(wid)
        built = _build(ctx, wid, _target_stage(status["stage"]))
        if not built:
            missing.append(wid)
        elif not wi.remaining_items(built, ctx.store):
            exhausted.append(wid)
    return {
        "byStage": by_stage,
        "slipping": slipping,
        "exhausted": exhausted,
        "missing": missing,
        "unmeasured": unmeasured,
    }


def summary(today: str) -> dict[str, Any]:
    """Counts only: words per stage, fluent count, slipping words and words out of fresh items."""
    ctx = _load(today)
    if ctx.state != "ok":
        return {"state": ctx.state, "today": today}
    found = _classify(ctx)
    started = sum(found["byStage"].values())
    out_of_items = len(found["exhausted"]) + len(found["missing"])
    return {
        "state": "ok",
        "today": today,
        "inBank": len(ctx.entries),
        "started": started,
        "notStarted": max(0, len(ctx.entries) - started),
        "byStage": found["byStage"],
        "stageNames": {str(k): v for k, v in ws.STAGE_NAMES.items() if k >= 1},
        "fluent": found["byStage"]["5"],
        "usableNotMeasured": found["unmeasured"],
        "slipping": len(found["slipping"]),
        "exhausted": len(found["exhausted"]),
        "missing": len(found["missing"]),
        "needsItems": out_of_items > 0,
        "usageChecks": {"status": ctx.usage_status, "words": len(ctx.usage)},
    }


def words(today: str, which: str) -> dict[str, Any]:
    """Word text for one list of the summary (local display only; asked for explicitly by the learner)."""
    if which not in LISTS:
        raise BridgeError("bad_request")
    ctx = _load(today)
    if ctx.state != "ok":
        return {"words": []}
    ids = _classify(ctx)[which]
    return {
        "words": sorted(({"wordId": w, "word": ctx.by_id[w]["word"]} for w in ids), key=lambda r: r["word"].lower())
    }


# --- Mutations -------------------------------------------------------------------------------------------------------
def _token(value: Any) -> str:
    if not isinstance(value, str) or not _TOKEN_RE.match(value):
        raise BridgeError("bad_request")
    return value


def meet(today: str, word_id: str, session: str, attempt_key: str) -> dict[str, Any]:
    """The learner has seen the meet card: start the word (cap: 2 new words a day) and record the first session."""
    session, attempt_key = _token(session), _token(attempt_key)
    with _locked():
        ctx = _load(today)
        found = _find_item(ctx, word_id, None, 1)
        _practice_day(today)
        word = ctx.store["words"].get(word_id)
        if word is None:
            if ws.introduce_word(ctx.store, word_id, today) == "cap":
                raise BridgeError("cap")
        elif word["attempts"]:
            return {"status": "exists"}
        rec = wi.attempt_for(found, wi.CORRECT, session=session, day=today, attempt_key=attempt_key)
        status = ws.record_attempt(ctx.store, rec)
        ws.save_store(ctx.store)
    return {"status": status}


def answer(
    today: str,
    word_id: str,
    item_id: str,
    text: str,
    *,
    session: str,
    attempt_key: str,
    mode: str = "due",
    latency_ms: int | None = None,
    first_try: bool = True,
    idle: bool = False,
    tab_switch: bool = False,
    device: str | None = None,
) -> dict[str, Any]:
    """Grade an answer on the server and record a text-free attempt.

    `due` records the graded attempt. `speed` records a speed trial (never a failure: a miss is neutral). `retry` is the
    second try after a spelling slip: graded and shown, never recorded, so it cannot create a miss; it is accepted only
    when the latest recorded attempt on this item in this session is a spelling slip, so it is no answer oracle.
    Only the word's target-stage item is accepted, and "help" comes from the server's own hint record."""
    if mode not in MODES or not isinstance(text, str) or len(text) > MAX_ANSWER_CHARS:
        raise BridgeError("bad_request")
    session, attempt_key = _token(session), _token(attempt_key)
    if device is not None and not ws.ID_PATTERNS["device"].match(device):
        raise BridgeError("bad_request")
    if latency_ms is not None and not (
        isinstance(latency_ms, int) and not isinstance(latency_ms, bool) and 0 <= latency_ms <= MAX_LATENCY_MS
    ):
        raise BridgeError("bad_request")
    with _locked():
        ctx = _load(today)
        found = _find_item(ctx, word_id, item_id, None)
        if found["type"] == wi.T_MEET:
            raise BridgeError("bad_request")
        before = _check_target(ctx, found, mode)
        session_id = ws.opaque_id("session", session)
        if mode == "retry":
            mine = [
                a
                for a in ctx.store["words"][word_id]["attempts"]
                if a["itemId"] == item_id and a["session"] == session_id
            ]
            if not mine or mine[-1]["result"] != ws.RESULT_SLIP:
                raise BridgeError("retry_not_allowed")
        state, day, _ = _practice_day(today)
        if mode == "due":
            _reserve_due(state, day, item_id)
        detail = wi.check_detail(found, text)
        result = detail["result"]
        helped = [session_id, item_id] in _load_hints()
        recorded = "not_recorded"
        if mode != "retry":
            rec = wi.attempt_for(
                found, result, session=session, day=today, attempt_key=attempt_key,
                help=helped, latency_ms=latency_ms, first_try=bool(first_try),
            )  # fmt: skip
            if mode == "speed":
                rec["kind"] = ws.KIND_SPEED
            if device:
                rec["device"] = device
            if idle:
                rec["idle"] = True
            if tab_switch:
                rec["tabSwitch"] = True
            recorded = ws.record_attempt(ctx.store, rec)
            if recorded in ("clock_backwards", "unknown_word"):
                raise BridgeError(recorded)
            ws.save_store(ctx.store)
        after = ws.evaluate_word(ctx.store["words"][word_id], ws.calibration_baselines(ctx.store))
    out: dict[str, Any] = {
        "result": result,
        "note": detail["note"],
        "recorded": recorded,
        "stageBefore": before["stage"],
        "stageAfter": after["stage"],
        "stageName": after["stageName"],
        "due": after["due"],
    }
    if result != wi.CORRECT and result != wi.SLIP:
        out["expected"] = _expected_text(ctx, found)  # a slip keeps the word hidden: the learner fixes the spelling
    if mode == "retry" and result == wi.SLIP:
        out["expected"] = _expected_text(ctx, found)
    return out


def calibrate(today: str, device: str, latency_ms: int) -> dict[str, Any]:
    """One copy-type calibration trial for this device."""
    if not isinstance(device, str) or not ws.ID_PATTERNS["device"].match(device):
        raise BridgeError("bad_request")
    if not (
        isinstance(latency_ms, int) and not isinstance(latency_ms, bool) and 0 < latency_ms <= ws.SPEED_MAX_LATENCY_MS
    ):
        raise BridgeError("bad_request")
    with _locked():
        _practice_day(today)
        store = ws.load_store()
        ws.record_calibration(store, device, latency_ms, today)
        ws.save_store(store)
    valid = [t for t in store["calibration"][device] if 0 < t["ms"] <= ws.SPEED_MAX_LATENCY_MS]
    return {"trials": len(valid), "ready": device in ws.calibration_baselines(store)}


# --- CLI -------------------------------------------------------------------------------------------------------------
def dispatch(req: dict[str, Any]) -> dict[str, Any]:
    cmd = req.get("cmd")
    today = req.get("today") or date.today().isoformat()
    try:
        if cmd == "plan":
            return plan(today, req.get("device"))
        if cmd == "start":
            with _locked():
                _, _, remaining_ms = _practice_day(today)
            return {"remainingMs": remaining_ms}
        if cmd == "summary":
            return summary(today)
        if cmd == "words":
            return words(today, str(req.get("which")))
        if cmd == "item":
            mode = req.get("mode", "due")
            if mode not in ("due", "speed"):
                raise BridgeError("bad_request")
            return item(today, str(req.get("wordId")), req.get("itemId"), req.get("stage"), mode=mode)
        if cmd == "hint":
            return hint(today, str(req.get("wordId")), str(req.get("itemId")), req.get("session"))
        if cmd == "meet":
            return meet(today, str(req.get("wordId")), req.get("session"), req.get("attemptKey"))
        if cmd == "answer":
            return answer(
                today, str(req.get("wordId")), str(req.get("itemId")), req.get("answer", ""),
                session=req.get("session"), attempt_key=req.get("attemptKey"), mode=req.get("mode", "due"),
                latency_ms=req.get("latencyMs"), first_try=bool(req.get("firstTry", True)),
                idle=bool(req.get("idle")), tab_switch=bool(req.get("tabSwitch")),
                device=req.get("device"),
            )  # fmt: skip
        if cmd == "calibrate":
            return calibrate(today, req.get("device"), req.get("latencyMs"))
    except BridgeError as exc:
        return {"error": exc.code}
    except ValueError:
        return {"error": "bad_request"}
    return {"error": "bad_request"}


_EXIT = {
    "bad_request": 2, "unknown_word": 3, "stale_item": 4, "cap": 5, "no_hint": 6, "clock_backwards": 7,
    "retry_not_allowed": 8, "not_target": 9, "time_box": 10,
}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    try:
        req = json.loads(sys.stdin.read() or "{}")
        if not isinstance(req, dict):
            raise ValueError
    except ValueError:
        print(json.dumps({"error": "bad_request"}))
        return 2
    try:
        out = dispatch(req)
    except Exception:  # noqa: BLE001 - never print a traceback: it could carry learner text
        print(json.dumps({"error": "internal"}))
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return _EXIT.get(out.get("error", ""), 1 if out.get("error") else 0)


if __name__ == "__main__":
    raise SystemExit(main())
