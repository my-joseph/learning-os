"""Personal word-stage engine for the English word fluency loop (local only, no text stored).

Stages 1-5 per word, the lapse rule, the vocab review schedule, load caps and the optional speed measure.
Design: docs/english_word_fluency.md. Records live in `<progress root>/_english/word_stages.json`
(gitignored learner data) and hold only opaque ids, a stage, a result, latency, a help flag and dates:
never a word, a prompt, an answer or any other text.

Pure functions work on the store dict; `load_store` / `save_store` are the only file access, and
`save_store` refuses any path outside `<progress root>/_english/`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
from datetime import date, timedelta
from pathlib import Path
from typing import Any

STORE_VERSION = 1

# --- Stage model (design: "Word stages and their link to the measurement draft") ---------------------------------
STAGE_NAMES = {0: "new", 1: "meet", 2: "grasp", 3: "recall", 4: "use", 5: "fluent"}
# stage -> measurement-draft word state
STATE_FOR_STAGE = {0: "new", 1: "learning", 2: "learning", 3: "known", 4: "known", 5: "known"}

# Closed check kinds that can carry exit evidence. "meet" is the first session; "free" (own sentence) and
# "speed" never advance a stage on their own (free is only ever "self-checked").
KIND_GRASP = "grasp"  # tell it from near words / recognise its use
KIND_RECALL = "recall"  # typed from an intent, no option visible
KIND_USAGE = "usage"  # closed usage check: collocation, spot wrong use, pattern
KIND_MEET = "meet"
KIND_FREE = "free"
KIND_SPEED = "speed"
KINDS = (KIND_MEET, KIND_GRASP, KIND_RECALL, KIND_USAGE, KIND_FREE, KIND_SPEED)
_COUNTED_KINDS = (KIND_GRASP, KIND_RECALL, KIND_USAGE)

RESULT_CORRECT = "correct"
RESULT_MISS = "miss"
RESULT_SLIP = "spelling_slip"  # one letter off on the clearly meant word: never drops a stage
RESULT_ALT = "valid_alternative"  # another correct word: no credit, no drop
RESULTS = (RESULT_CORRECT, RESULT_MISS, RESULT_SLIP, RESULT_ALT)

# --- Exit counts (fresh items only) ---------------------------------------------------------------------------------
GRASP_ITEMS = 3  # stage 2: correct on >= 3 different items ...
GRASP_DAYS = 2  # ... across >= 2 sessions on different days
RECALL_ITEMS = 2  # stage 3: 2 different intent items ...
RECALL_DAYS = 2  # ... on 2 separate days
USAGE_ITEMS = 3  # stage 4: >= 3 closed usage checks

# --- Schedule: PROVISIONAL vocab values, separate from math's REVIEW_INTERVALS (not validated for vocab) ------------
EARLY_GAPS = (0, 1, 3)  # stages 1-2: same day / +1 / +3 days
LONG_GAPS = (2, 5, 17, 45)  # stage 3 and above, in days

# --- Load caps ----------------------------------------------------------------------------------------------------
MAX_NEW_PER_DAY = 2
MAX_DUE_PER_SESSION = 12

# --- Lapse rule ---------------------------------------------------------------------------------------------------
LAPSE_SESSIONS = 2  # misses in this many separate sessions drop one stage

# --- Speed (stage 5, optional, never lowers a stage) ----------------------------------------------------------------
SPEED_MIN_TRIALS = 3
SPEED_MIN_SESSIONS = 2
SPEED_MAX_LATENCY_MS = 30_000  # trials over this are discarded
CALIBRATION_MIN_TRIALS = 3
# PROVISIONAL: stage-5 speed passes when the median first-keystroke latency of valid trials is at most this
# multiple of the learner's own copy-type baseline on the same device. Needs the learner's real data to tune.
SPEED_RATIO_MAX = 3.0
NOT_MEASURED = "not yet measured"

# --- Record shape (no free text) ------------------------------------------------------------------------------------
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
ATTEMPT_KEYS = frozenset(
    {
        "attemptId",
        "wordId",
        "itemId",
        "promptId",
        "session",
        "kind",
        "stage",
        "result",
        "latencyMs",
        "help",
        "firstTry",
        "idle",
        "tabSwitch",
        "device",
        "date",
    }
)
_REQUIRED_KEYS = frozenset({"attemptId", "wordId", "itemId", "promptId", "session", "kind", "result", "help", "date"})
_ID_FIELDS = ("attemptId", "wordId", "itemId", "promptId", "session", "device")
_BOOL_FIELDS = ("help", "firstTry", "idle", "tabSwitch")


def opaque_word_id(source_id: str) -> str:
    """Stable opaque id for a vocab entry (hash of its Notion page id): reveals nothing about the word."""
    return "w_" + hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:16]


# --- Paths and persistence ------------------------------------------------------------------------------------------
def english_dir() -> Path:
    from progress_store import progress_root

    return Path(progress_root()) / "_english"


def store_path() -> Path:
    return english_dir() / "word_stages.json"


def _assert_in_english_dir(path: Path) -> Path:
    base = english_dir().resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(base):
        raise ValueError(f"word stage records may only be saved under {base}")
    return resolved


def new_store() -> dict[str, Any]:
    return {"version": STORE_VERSION, "words": {}, "calibration": {}}


def load_store(path: Path | None = None) -> dict[str, Any]:
    path = _assert_in_english_dir(path or store_path())
    if not path.exists():
        return new_store()
    store = json.loads(path.read_text(encoding="utf-8"))
    store.setdefault("words", {})
    store.setdefault("calibration", {})
    return store


def save_store(store: dict[str, Any], path: Path | None = None) -> Path:
    """Validate every record (no free text), then write atomically. Refuses paths outside `_english/`."""
    path = _assert_in_english_dir(path or store_path())
    validate_store(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(store, indent=2, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    return path


# --- Validation -----------------------------------------------------------------------------------------------------
def _parse_date(value: Any) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be an ISO date string")
    return date.fromisoformat(value)


def validate_attempt(rec: dict[str, Any]) -> None:
    """Raise ValueError unless the record is exactly the allowed shape: ids, enums, numbers, booleans, a date."""
    extra = set(rec) - ATTEMPT_KEYS
    if extra:
        raise ValueError(f"unexpected record keys: {sorted(extra)}")
    missing = _REQUIRED_KEYS - set(rec)
    if missing:
        raise ValueError(f"missing record keys: {sorted(missing)}")
    for key in _ID_FIELDS:
        if key in rec and not (isinstance(rec[key], str) and ID_RE.match(rec[key])):
            raise ValueError(f"{key} must be an opaque id ([A-Za-z0-9_-], up to 64 chars)")
    for key in _BOOL_FIELDS:
        if key in rec and not isinstance(rec[key], bool):
            raise ValueError(f"{key} must be a boolean")
    if rec["kind"] not in KINDS:
        raise ValueError("unknown kind")
    if rec["result"] not in RESULTS:
        raise ValueError("unknown result")
    if "stage" in rec and (
        not isinstance(rec["stage"], int) or isinstance(rec["stage"], bool) or not 0 <= rec["stage"] <= 5
    ):
        raise ValueError("stage must be an int 0-5")
    latency = rec.get("latencyMs")
    if latency is not None and (not isinstance(latency, int) or isinstance(latency, bool) or latency < 0):
        raise ValueError("latencyMs must be a non-negative int or null")
    _parse_date(rec["date"])


def validate_store(store: dict[str, Any]) -> None:
    for wid, word in store.get("words", {}).items():
        if not ID_RE.match(wid):
            raise ValueError("word ids must be opaque ids")
        _parse_date(word.get("introduced"))
        if set(word) - {"introduced", "attempts", "spontaneous"}:
            raise ValueError("unexpected word keys")
        for rec in word.get("attempts", []):
            validate_attempt(rec)
            if rec["wordId"] != wid:
                raise ValueError("attempt stored under the wrong word")
        for use in word.get("spontaneous", []):
            if set(use) != {"date", "activity"} or not ID_RE.match(use["activity"]):
                raise ValueError("spontaneous entries hold only a date and an activity type id")
            _parse_date(use["date"])
    for device, trials in store.get("calibration", {}).items():
        if not ID_RE.match(device) or not all(
            isinstance(t, int) and not isinstance(t, bool) and t >= 0 for t in trials
        ):
            raise ValueError("calibration holds only device ids and integer latencies")


# --- Replay: stage, schedule, speed ---------------------------------------------------------------------------------
def calibration_baseline(store: dict[str, Any], device: str | None) -> float | None:
    """Median copy-type latency for a device, or None with fewer than CALIBRATION_MIN_TRIALS valid trials."""
    trials = [t for t in store.get("calibration", {}).get(device or "", []) if 0 < t <= SPEED_MAX_LATENCY_MS]
    return float(statistics.median(trials)) if len(trials) >= CALIBRATION_MIN_TRIALS else None


def _gaps(stage: int) -> tuple[int, ...]:
    return EARLY_GAPS if stage <= 2 else LONG_GAPS


def _valid_speed_trial(a: dict[str, Any]) -> bool:
    latency = a.get("latencyMs")
    return (
        latency is not None
        and 0 < latency <= SPEED_MAX_LATENCY_MS
        and a["result"] == RESULT_CORRECT
        and not a["help"]
        and a.get("firstTry", False)
        and not a.get("idle", False)
        and not a.get("tabSwitch", False)
    )


def _speed_report(trials: list[dict[str, Any]], baseline: float | None) -> dict[str, Any]:
    sessions = {a["session"] for a in trials}
    if baseline is None or len(trials) < SPEED_MIN_TRIALS or len(sessions) < SPEED_MIN_SESSIONS:
        return {"measured": False, "ok": False, "trials": len(trials), "sessions": len(sessions), "ratio": None}
    ratio = statistics.median(a["latencyMs"] for a in trials) / baseline
    return {
        "measured": True,
        "ok": ratio <= SPEED_RATIO_MAX,
        "trials": len(trials),
        "sessions": len(sessions),
        "ratio": round(ratio, 2),
    }


def _stage_from_evidence(window: list[dict[str, Any]], started: bool, floor: int = 1) -> int:
    """Highest stage the counted evidence supports, never below `floor` (after a drop, lower gates are waived)."""
    if not started:
        return 0
    stage = max(1, floor)
    if stage < 2:
        items = {a["itemId"] for a in window}
        days = {a["date"] for a in window}
        sessions = {a["session"] for a in window}
        if len(items) >= GRASP_ITEMS and len(days) >= GRASP_DAYS and len(sessions) >= 2:
            stage = 2
    if 2 <= stage < 3:
        recall = [a for a in window if a["kind"] == KIND_RECALL]
        if len({a["itemId"] for a in recall}) >= RECALL_ITEMS and len({a["date"] for a in recall}) >= RECALL_DAYS:
            stage = 3
    if 3 <= stage < 4:
        usage = [a for a in window if a["kind"] == KIND_USAGE]
        if len({a["itemId"] for a in usage}) >= USAGE_ITEMS:
            stage = 4
    return stage


def _fluent_evidence(
    window: list[dict[str, Any]], speed_trials: list[dict[str, Any]], baseline: float | None, spont: list[str]
) -> bool:
    """Stage 5: speed measured and ok, spontaneous use seen, and a fresh closed usage check passed since."""
    if not spont or not _speed_report(speed_trials, baseline)["ok"]:
        return False
    return any(a["kind"] == KIND_USAGE and a["date"] >= spont[0] for a in window)


def evaluate_word(word: dict[str, Any], baseline: float | None = None) -> dict[str, Any]:
    """Replay one word's records into its current status. Deterministic; ignores duplicate attempt ids."""
    started = False
    floor = 1
    stage = 0
    reached5 = False
    window: list[dict[str, Any]] = []  # counted fresh correct attempts since the last drop
    seen_prompts: set[str] = set()
    seen_ids: set[str] = set()
    open_miss_sessions: set[str] = set()
    speed_trials: list[dict[str, Any]] = []
    discarded = 0
    spont: list[str] = []
    step = 0
    last_date: date | None = None
    due: date | None = None
    drops = 0
    ignored = 0

    def reschedule(on: date, new_step: int, gap_stage: int, *, same_day: bool = False) -> None:
        nonlocal step, due
        step = new_step
        gaps = _gaps(gap_stage)
        due = on if same_day else on + timedelta(days=gaps[min(step, len(gaps) - 1)])

    # Attempts and spontaneous-use days merged chronologically (attempts first on equal dates).
    events: list[tuple[str, int, int, Any]] = [(a["date"], 0, i, a) for i, a in enumerate(word.get("attempts", []))]
    events += [(d, 1, i, d) for i, d in enumerate(sorted({u["date"] for u in word.get("spontaneous", [])}))]
    events.sort(key=lambda e: (e[0], e[1], e[2]))

    for ev_date, ev_type, _i, ev in events:
        prev_stage = stage
        dropped = False
        on = date.fromisoformat(ev_date)
        if ev_type == 1:
            spont.append(ev_date)
        else:
            a = ev
            if a["attemptId"] in seen_ids:
                ignored += 1
                continue
            seen_ids.add(a["attemptId"])
            fresh = a["promptId"] not in seen_prompts
            seen_prompts.add(a["promptId"])
            last_date = on
            if not started:
                started = True
                reschedule(on, 0, 1, same_day=True)  # retest later in the first session
            if a["kind"] == KIND_SPEED:
                if fresh and _valid_speed_trial(a):
                    speed_trials.append(a)
                else:
                    discarded += 1
            elif a["kind"] in (KIND_MEET, KIND_FREE):
                pass  # first session is time-based; own sentences are "self-checked", never evidence
            elif a["result"] == RESULT_CORRECT and not a["help"]:
                if fresh:
                    window.append(a)
                    open_miss_sessions.clear()
                    reschedule(on, step + 1, max(stage, 1))
            elif a["result"] == RESULT_MISS:
                open_miss_sessions.add(a["session"])
                reschedule(on, max(step - 1, 0), max(stage, 1), same_day=True)  # answer shown, retest this session
                if len(open_miss_sessions) >= LAPSE_SESSIONS:
                    dropped = True
                    drops += 1
                    open_miss_sessions.clear()
                    floor = max(1, stage - 1)
                    window = []
                    reached5 = False
            # spelling slip, valid alternative, correct with help: neutral (no credit, no drop, schedule unchanged)
        base = max(floor, _stage_from_evidence(window, started, floor)) if started else 0
        if started and not reached5 and base >= 4 and _fluent_evidence(window, speed_trials, baseline, spont):
            reached5 = True
        stage = 5 if reached5 else base
        if dropped or (stage > prev_stage and prev_stage):
            reschedule(on, 0, stage)

    report = _speed_report(speed_trials, baseline)
    if stage == 5:
        fluent: str | None = "fluent"
    elif stage == 4:
        fluent = NOT_MEASURED if not (report["measured"] and spont) else "in progress"
    else:
        fluent = None
    labels = ["usable"] if stage >= 4 else []
    if stage == 5:
        labels.append("fluent")
    return {
        "stage": stage,
        "stageName": STAGE_NAMES[stage],
        "state": STATE_FOR_STAGE[stage],
        "labels": labels,
        "fluent": fluent,
        "due": due.isoformat() if due else None,
        "step": step,
        "lastSeen": last_date.isoformat() if last_date else None,
        "drops": drops,
        "ignored": ignored,
        "speed": {**report, "discardedTrials": discarded},
        "spontaneousDays": len(spont),
    }


# --- Store operations -----------------------------------------------------------------------------------------------
def introduced_on(store: dict[str, Any], day: str) -> list[str]:
    return sorted(wid for wid, w in store["words"].items() if w["introduced"] == day)


def introduce_word(store: dict[str, Any], word_id: str, today: str) -> str:
    """Start a word. Returns 'introduced', 'exists' or 'cap' (already MAX_NEW_PER_DAY new words today)."""
    if not ID_RE.match(word_id):
        raise ValueError("word id must be opaque")
    _parse_date(today)
    if word_id in store["words"]:
        return "exists"
    if len(introduced_on(store, today)) >= MAX_NEW_PER_DAY:
        return "cap"
    store["words"][word_id] = {"introduced": today, "attempts": [], "spontaneous": []}
    return "introduced"


def record_attempt(store: dict[str, Any], attempt: dict[str, Any]) -> str:
    """Add one attempt. Returns 'recorded', 'duplicate', 'unknown_word' or 'clock_backwards' (nothing stored)."""
    validate_attempt({k: v for k, v in attempt.items() if k != "stage"})
    word = store["words"].get(attempt["wordId"])
    if word is None:
        return "unknown_word"
    if any(a["attemptId"] == attempt["attemptId"] for a in word["attempts"]):
        return "duplicate"
    latest = max(
        [a["date"] for a in word["attempts"]] + [u["date"] for u in word["spontaneous"]] + [word["introduced"]]
    )
    if attempt["date"] < latest:
        return "clock_backwards"
    rec = dict(attempt)
    word["attempts"].append(rec)
    device = rec.get("device")
    rec["stage"] = evaluate_word(word, calibration_baseline(store, device))["stage"]
    return "recorded"


def record_spontaneous(store: dict[str, Any], word_id: str, day: str, activity: str) -> str:
    """Keep the evidence field for spontaneous use (detection itself is a later build step). Once a day per word."""
    word = store["words"].get(word_id)
    if word is None:
        return "unknown_word"
    if not ID_RE.match(activity):
        raise ValueError("activity must be an opaque type id")
    _parse_date(day)
    if any(u["date"] == day for u in word["spontaneous"]):
        return "duplicate"
    word["spontaneous"].append({"date": day, "activity": activity})
    return "recorded"


def record_calibration(store: dict[str, Any], device: str, latency_ms: int) -> None:
    if not ID_RE.match(device) or not isinstance(latency_ms, int) or isinstance(latency_ms, bool) or latency_ms < 0:
        raise ValueError("calibration needs a device id and an integer latency")
    store["calibration"].setdefault(device, []).append(latency_ms)


def word_status(store: dict[str, Any], word_id: str, device: str | None = None) -> dict[str, Any] | None:
    word = store["words"].get(word_id)
    return None if word is None else evaluate_word(word, calibration_baseline(store, device))


def plan_session(
    store: dict[str, Any],
    today: str,
    new_candidates: list[str] | None = None,
    *,
    device: str | None = None,
) -> dict[str, list[str]]:
    """Due words (capped, oldest and weakest first, ties by id) and the new words that still fit today's cap."""
    _parse_date(today)
    due: list[tuple[str, int, str]] = []
    for wid, word in store["words"].items():
        status = evaluate_word(word, calibration_baseline(store, device))
        if status["stage"] >= 1 and status["due"] is not None and status["due"] <= today:
            due.append((status["due"], status["stage"], wid))
    due.sort()
    ids = [wid for _d, _s, wid in due]
    room = max(0, MAX_NEW_PER_DAY - len(introduced_on(store, today)))
    fresh = [w for w in (new_candidates or []) if w not in store["words"]][:room]
    return {"due": ids[:MAX_DUE_PER_SESSION], "deferred": ids[MAX_DUE_PER_SESSION:], "new": fresh}
