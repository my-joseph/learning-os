"""Text-free session store and JSON bridge for English unified practice reading (Step 4b-1).

Local and gitignored: ``progress/_english/unified_sessions.json``. No model calls and
no network use. Never writes ``word_stages.json`` or ``sentences.json``.

CLI (one JSON object on stdin, one JSON object on stdout, no tracebacks):
    python -m english_engine.unified_session
"""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
import sys
from datetime import date
from pathlib import Path
from typing import Any

from english_engine import archetype_vault, progress_files, skill_channels, unified_items, unified_results
from english_engine import word_stages as ws

SESSION_STORE_VERSION = 1
SESSION_STORE_FILENAME = "unified_sessions.json"
MAX_SESSION_STORE_BYTES = 512 * 1024
MAX_RECENT_ITEM_IDS = 60
MAX_REQUEST_BYTES = 16 * 1024

_STORE_KEYS = frozenset({"version", "sessions", "recentItemIds"})
_SESSION_KEYS = frozenset({"sessionId", "unitCode", "skillChannel", "date", "seed", "itemIds", "cursor", "answered"})
_ANSWERED_REQ_KEYS = frozenset({"attemptId", "outcome"})
_ANSWERED_ALL_KEYS = frozenset({"attemptId", "outcome", "trapTag"})
_SEED_RE = re.compile(r"\A[A-Za-z0-9_-]{1,64}\Z")
_UNIT_CODE_RE = re.compile(r"\AENG-T[0-9]{2}-C[0-9]{2}-U[0-9]{2}\Z")

_ALLOWED_CMD_KEYS: dict[str, frozenset[str]] = {
    "units": frozenset({"cmd", "today"}),
    "start": frozenset({"cmd", "unitCode", "skillChannel", "today", "fresh"}),
    "item": frozenset({"cmd", "sessionId", "today"}),
    "answer": frozenset({"cmd", "sessionId", "itemId", "answer", "today"}),
    "summary": frozenset({"cmd", "sessionId", "today"}),
}

_CORRUPT = "unified sessions store is corrupt or not the current shape; it was not changed. Fix or remove it by hand"
_OVERSIZED = "unified sessions store exceeds the maximum allowed size; it was not changed"
_BAD_PATH = "unified sessions path must be a regular file inside the English progress directory"

_EXIT = {
    "bad_request": 2,
    "empty_answer": 2,
    "unknown_unit": 3,
    "unknown_session": 4,
    "session_expired": 5,
    "stale_item": 6,
    "channel_unavailable": 7,
    "channel_not_ready": 8,
    "corrupt_store": 9,
}


class BridgeError(Exception):
    """Short fixed error code for the JSON bridge. Never carries learner text."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class CorruptStoreError(ValueError):
    """Raised when an on-disk store is corrupt, invalid shape, or oversized without overwriting it."""


def _reject_json_constant(_token: str) -> Any:
    raise CorruptStoreError(_CORRUPT)


def session_store_path() -> Path:
    return ws.english_dir() / SESSION_STORE_FILENAME


def new_session_store() -> dict[str, Any]:
    """Return an empty version-1 unified reading session store."""
    return {
        "version": SESSION_STORE_VERSION,
        "sessions": {},
        "recentItemIds": [],
    }


def _validate_answered_entry(item_id: str, session_id: str, entry: Any) -> None:
    if not isinstance(entry, dict):
        raise ValueError("answered entry must be an object")
    keys = set(entry)
    if not _ANSWERED_REQ_KEYS.issubset(keys) or keys - _ANSWERED_ALL_KEYS:
        raise ValueError("answered entry has invalid keys")
    attempt_id = entry["attemptId"]
    if not unified_results._is_id("attemptId", attempt_id):
        raise ValueError("answered attemptId has the wrong format")
    if attempt_id != unified_results.make_attempt_id(session_id, item_id):
        raise ValueError("answered attemptId does not match sessionId and itemId")
    outcome = entry["outcome"]
    if not isinstance(outcome, str) or outcome not in unified_results.GRADED_OUTCOMES:
        raise ValueError("answered outcome must be correct or incorrect")
    if "trapTag" in entry:
        if outcome != "incorrect" or not unified_results._is_slug(entry["trapTag"]):
            raise ValueError("answered trapTag is invalid")


def validate_session_store(store: Any) -> None:
    """Validate text-free unified session store shape."""
    if not isinstance(store, dict) or set(store) != _STORE_KEYS:
        raise ValueError("session store must have exactly version, sessions and recentItemIds")
    if type(store["version"]) is not int or store["version"] != SESSION_STORE_VERSION:
        raise ValueError("unsupported session store version")

    recent = store["recentItemIds"]
    if not isinstance(recent, list) or len(recent) > MAX_RECENT_ITEM_IDS:
        raise ValueError("recentItemIds must be a bounded list")
    if any(not unified_results._is_id("itemId", iid) for iid in recent):
        raise ValueError("recentItemIds entries must be itemIds")

    sessions = store["sessions"]
    if not isinstance(sessions, dict):
        raise ValueError("sessions must be an object")

    seen_session_ids: set[str] = set()
    for skey, sess in sessions.items():
        if not isinstance(skey, str) or skey.count(":") != 1:
            raise ValueError("session key has the wrong format")
        u_code, channel = skey.split(":", 1)
        if not isinstance(sess, dict) or set(sess) != _SESSION_KEYS:
            raise ValueError("session entry has invalid keys")
        if sess["unitCode"] != u_code or not _UNIT_CODE_RE.fullmatch(u_code):
            raise ValueError("session unitCode is invalid")
        if sess["skillChannel"] != channel or channel not in skill_channels.CHANNELS:
            raise ValueError("session skillChannel is invalid")
        sid = sess["sessionId"]
        if not unified_results._is_id("session", sid) or sid in seen_session_ids:
            raise ValueError("sessionId is invalid or duplicated")
        seen_session_ids.add(sid)
        unified_results._parse_iso_date(sess["date"], "date")
        seed = sess["seed"]
        if not isinstance(seed, str) or not _SEED_RE.fullmatch(seed):
            raise ValueError("session seed has the wrong format")

        item_ids = sess["itemIds"]
        if not isinstance(item_ids, list) or not item_ids:
            raise ValueError("session itemIds must be a non-empty list")
        if any(not unified_results._is_id("itemId", iid) for iid in item_ids):
            raise ValueError("session itemIds entries must be itemIds")
        if len(set(item_ids)) != len(item_ids):
            raise ValueError("session itemIds must be distinct")

        cursor = sess["cursor"]
        if type(cursor) is not int or not 0 <= cursor <= len(item_ids):
            raise ValueError("session cursor out of range")

        answered = sess["answered"]
        if not isinstance(answered, dict):
            raise ValueError("session answered must be an object")
        item_set = set(item_ids)
        for iid, entry in answered.items():
            if iid not in item_set:
                raise ValueError("answered itemId is not in session itemIds")
            _validate_answered_entry(iid, sid, entry)


def _serialize_session_store(store: dict[str, Any]) -> str:
    payload = json.dumps(store, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if len(payload.encode("utf-8")) > MAX_SESSION_STORE_BYTES:
        raise CorruptStoreError(_OVERSIZED)
    return payload


def load_session_store(path: Path | None = None) -> dict[str, Any]:
    """Return an empty store if missing; reject corrupt, oversized, or escaping stores without modifying disk."""
    resolved = unified_results._assert_in_english_dir(session_store_path() if path is None else Path(path))
    if not resolved.exists():
        return new_session_store()
    try:
        if resolved.stat(follow_symlinks=False).st_size > MAX_SESSION_STORE_BYTES:
            raise CorruptStoreError(_OVERSIZED)
        with resolved.open("rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raise ValueError(_BAD_PATH)
            raw = fh.read(MAX_SESSION_STORE_BYTES + 1)
    except CorruptStoreError:
        raise
    except OSError:
        raise CorruptStoreError(_CORRUPT) from None
    if len(raw) > MAX_SESSION_STORE_BYTES:
        raise CorruptStoreError(_OVERSIZED)
    try:
        store = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, ValueError):
        raise CorruptStoreError(_CORRUPT) from None
    try:
        validate_session_store(store)
    except ValueError:
        raise CorruptStoreError(_CORRUPT) from None
    return store


def _save_session_store_unlocked(store: dict[str, Any], path: Path | None = None) -> Path:
    resolved = unified_results._assert_in_english_dir(session_store_path() if path is None else Path(path))
    validate_session_store(store)
    payload = _serialize_session_store(store)
    progress_files.atomic_write(resolved, payload)
    return resolved


def save_session_store(store: dict[str, Any], path: Path | None = None) -> Path:
    """Validate session store shape and write atomically under the English lock."""
    resolved = unified_results._assert_in_english_dir(session_store_path() if path is None else Path(path))
    validate_session_store(store)
    payload = _serialize_session_store(store)
    with progress_files.locked():
        progress_files.atomic_write(resolved, payload)
    return resolved


def _resolve_today(today: Any) -> str:
    if today is None:
        return date.today().isoformat()
    try:
        return unified_results._parse_iso_date(today, "today").isoformat()
    except ValueError:
        raise BridgeError("bad_request") from None


def _session_summary(session: dict[str, Any]) -> dict[str, Any]:
    total = len(session["itemIds"])
    answered = session["answered"]
    correct = sum(1 for rec in answered.values() if rec["outcome"] == "correct")
    incorrect = sum(1 for rec in answered.values() if rec["outcome"] == "incorrect")
    traps: dict[str, int] = {}
    for rec in answered.values():
        tag = rec.get("trapTag")
        if tag:
            traps[tag] = traps.get(tag, 0) + 1
    return {
        "unitCode": session["unitCode"],
        "skillChannel": session["skillChannel"],
        "date": session["date"],
        "totalItems": total,
        "answeredItems": len(answered),
        "correctCount": correct,
        "incorrectCount": incorrect,
        "done": session["cursor"] >= total,
        "trapCounts": {k: traps[k] for k in sorted(traps)},
    }


def _find_session(store: dict[str, Any], session_id: str) -> dict[str, Any]:
    for sess in store["sessions"].values():
        if sess["sessionId"] == session_id:
            return sess
    raise BridgeError("unknown_session")


def _load_bank_context() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, str]], list[dict[str, Any]]]:
    archetypes = unified_items.load_chapter_archetypes()
    known_formats = archetype_vault.load_known_formats()
    items = unified_items.load_reading_bank(archetypes_by_key=archetypes, known_formats=known_formats)
    return archetypes, known_formats, items


def units(*, today: str | None = None) -> dict[str, Any]:
    """List available reading units with active-today session counts (zero keys or answers)."""
    day = _resolve_today(today)
    archetypes, _known_formats, items = _load_bank_context()
    store = load_session_store()

    by_unit: dict[str, dict[str, str]] = {}
    for item in items:
        ucode = item["unitCode"]
        akey = item["archetypeKey"]
        arch = archetypes[akey]
        by_unit.setdefault(ucode, {})[akey] = arch["name"]

    unit_rows: list[dict[str, Any]] = []
    for ucode in sorted(by_unit):
        arch_rows = [{"archetypeKey": akey, "name": by_unit[ucode][akey]} for akey in sorted(by_unit[ucode])]
        active = store["sessions"].get(f"{ucode}:reading")
        if active is not None and active["date"] == day:
            total = len(active["itemIds"])
            active_summary: dict[str, Any] | None = {
                "totalItems": total,
                "answeredItems": len(active["answered"]),
                "cursor": active["cursor"],
                "done": active["cursor"] >= total,
            }
        else:
            active_summary = None
        unit_rows.append(
            {
                "unitCode": ucode,
                "archetypes": arch_rows,
                "selectableChannels": ["reading"],
                "activeSession": active_summary,
            }
        )
    return {"today": day, "units": unit_rows}


def start(
    unit_code: Any,
    skill_channel: Any,
    *,
    today: str | None = None,
    fresh: Any = False,
) -> dict[str, Any]:
    """Start or resume today's reading session for ``(unit_code, skill_channel)``."""
    day = _resolve_today(today)
    if type(fresh) is not bool:
        raise BridgeError("bad_request")
    if not isinstance(unit_code, str) or not isinstance(skill_channel, str):
        raise BridgeError("bad_request")

    archetypes, known_formats, items = _load_bank_context()
    try:
        skill_channels.require_selectable_channel(skill_channel, known_formats)
    except ValueError:
        if skill_channel in skill_channels.CHANNELS:
            raise BridgeError("channel_unavailable") from None
        raise BridgeError("bad_request") from None

    if skill_channel != "reading":
        raise BridgeError("channel_not_ready")

    unit_items = [it for it in items if it["unitCode"] == unit_code]
    if not unit_items:
        raise BridgeError("unknown_unit")

    items_by_id = {it["itemId"]: it for it in unit_items}
    sessions_path = unified_results._assert_in_english_dir(session_store_path())

    with progress_files.locked():
        unified_results.sweep_stale_temps(sessions_path.parent)
        store = load_session_store(sessions_path)
        skey = f"{unit_code}:{skill_channel}"
        existing = store["sessions"].get(skey)
        can_resume = (
            not fresh
            and existing is not None
            and existing["date"] == day
            and existing["cursor"] < len(existing["itemIds"])
        )
        if can_resume:
            session = existing
            resumed = True
        else:
            existing_ids = {s["sessionId"] for s in store["sessions"].values()}
            while True:
                sid = ws.opaque_id("session", secrets.token_hex(16))
                if sid not in existing_ids:
                    break
            seed = secrets.token_hex(16)
            selected = unified_items.select_reading_items(
                unit_code,
                seed=seed,
                recent_item_ids=store["recentItemIds"],
                items=items,
            )
            selected_ids = [it["itemId"] for it in selected]
            session = {
                "sessionId": sid,
                "unitCode": unit_code,
                "skillChannel": skill_channel,
                "date": day,
                "seed": seed,
                "itemIds": selected_ids,
                "cursor": 0,
                "answered": {},
            }
            store["sessions"][skey] = session
            store["recentItemIds"] = (store["recentItemIds"] + selected_ids)[-MAX_RECENT_ITEM_IDS:]
            _save_session_store_unlocked(store, sessions_path)
            resumed = False

    cursor = session["cursor"]
    total = len(session["itemIds"])
    done = cursor >= total
    if done:
        public = None
    else:
        target_id = session["itemIds"][cursor]
        if target_id not in items_by_id:
            raise BridgeError("stale_item")
        public = unified_items.public_item(items_by_id[target_id], seed=session["seed"])

    return {
        "sessionId": session["sessionId"],
        "unitCode": session["unitCode"],
        "skillChannel": session["skillChannel"],
        "date": session["date"],
        "resumed": resumed,
        "totalItems": total,
        "cursor": cursor,
        "done": done,
        "item": public,
    }


def item(session_id: Any, *, today: str | None = None) -> dict[str, Any]:
    """Return the current unanswered key-free item for ``session_id`` (or ``done: true``)."""
    day = _resolve_today(today)
    if not unified_results._is_id("session", session_id):
        raise BridgeError("bad_request")

    _archetypes, _known_formats, items = _load_bank_context()
    items_by_id = {it["itemId"]: it for it in items}
    store = load_session_store()
    session = _find_session(store, session_id)
    if session["date"] != day:
        raise BridgeError("session_expired")

    cursor = session["cursor"]
    total = len(session["itemIds"])
    done = cursor >= total
    if done:
        public = None
    else:
        target_id = session["itemIds"][cursor]
        if target_id not in items_by_id:
            raise BridgeError("stale_item")
        public = unified_items.public_item(items_by_id[target_id], seed=session["seed"])

    return {
        "sessionId": session["sessionId"],
        "unitCode": session["unitCode"],
        "skillChannel": session["skillChannel"],
        "date": session["date"],
        "totalItems": total,
        "cursor": cursor,
        "done": done,
        "item": public,
        "sessionSummary": _session_summary(session),
    }


def _advance_cursor(session: dict[str, Any]) -> None:
    item_ids = session["itemIds"]
    answered = session["answered"]
    while session["cursor"] < len(item_ids) and item_ids[session["cursor"]] in answered:
        session["cursor"] += 1


def _next_item_payload(
    session: dict[str, Any],
    items_by_id: dict[str, dict[str, Any]],
) -> tuple[bool, int, int, dict[str, Any] | None]:
    cursor = session["cursor"]
    total = len(session["itemIds"])
    done = cursor >= total
    if done:
        return True, cursor, total, None
    next_id = session["itemIds"][cursor]
    if next_id not in items_by_id:
        raise BridgeError("stale_item")
    return False, cursor, total, unified_items.public_item(items_by_id[next_id], seed=session["seed"])


def answer(
    session_id: Any,
    item_id: Any,
    answer_val: Any,
    *,
    today: str | None = None,
) -> dict[str, Any]:
    """Grade one reading item answer and record it idempotently under a single shared lock."""
    day = _resolve_today(today)
    if not unified_results._is_id("session", session_id) or not unified_results._is_id("itemId", item_id):
        raise BridgeError("bad_request")

    sessions_path = unified_results._assert_in_english_dir(session_store_path())
    results_path = unified_results._assert_in_english_dir(unified_results.store_path())
    archetypes, known_formats, items = _load_bank_context()
    items_by_id = {it["itemId"]: it for it in items}

    with progress_files.locked():
        unified_results.sweep_stale_temps(sessions_path.parent)
        sessions_store = load_session_store(sessions_path)
        session = _find_session(sessions_store, session_id)
        if session["date"] != day:
            raise BridgeError("session_expired")
        if item_id not in session["itemIds"]:
            raise BridgeError("stale_item")
        target_item = items_by_id.get(item_id)
        if target_item is None:
            raise BridgeError("stale_item")

        # Fast idempotent replay: item already recorded in session store.
        if item_id in session["answered"]:
            stored = session["answered"][item_id]
            trap_tag = stored.get("trapTag")
            done, cursor, total, next_item = _next_item_payload(session, items_by_id)
            return {
                "sessionId": session_id,
                "itemId": item_id,
                "attemptId": stored["attemptId"],
                "outcome": stored["outcome"],
                "trapTag": trap_tag,
                "reveal": unified_items.reveal_for_item(target_item, seed=session["seed"]),
                "explanation": target_item["explanation"],
                "feedback": unified_items.feedback_for_trap(target_item, trap_tag, archetypes),
                "idempotentReplay": True,
                "done": done,
                "cursor": cursor,
                "totalItems": total,
                "nextItem": next_item,
                "sessionSummary": _session_summary(session),
            }

        # Check results store under the same single lock to reconcile crash/late-commit.
        try:
            results_store = unified_results.load_store(results_path)
        except ValueError:
            raise CorruptStoreError(unified_results._CORRUPT) from None

        expected_attempt_id = unified_results.make_attempt_id(session_id, item_id)
        existing_attempt = next(
            (rec for rec in results_store["attempts"] if rec.get("attemptId") == expected_attempt_id),
            None,
        )
        if existing_attempt is not None:
            ans_entry: dict[str, Any] = {
                "attemptId": expected_attempt_id,
                "outcome": existing_attempt["outcome"],
            }
            if "trapTag" in existing_attempt:
                ans_entry["trapTag"] = existing_attempt["trapTag"]
            session["answered"][item_id] = ans_entry
            _advance_cursor(session)
            _save_session_store_unlocked(sessions_store, sessions_path)
            trap_tag = ans_entry.get("trapTag")
            done, cursor, total, next_item = _next_item_payload(session, items_by_id)
            return {
                "sessionId": session_id,
                "itemId": item_id,
                "attemptId": expected_attempt_id,
                "outcome": ans_entry["outcome"],
                "trapTag": trap_tag,
                "reveal": unified_items.reveal_for_item(target_item, seed=session["seed"]),
                "explanation": target_item["explanation"],
                "feedback": unified_items.feedback_for_trap(target_item, trap_tag, archetypes),
                "idempotentReplay": True,
                "done": done,
                "cursor": cursor,
                "totalItems": total,
                "nextItem": next_item,
                "sessionSummary": _session_summary(session),
            }

        # Enforce sequential cursor for new answers.
        cursor = session["cursor"]
        if cursor >= len(session["itemIds"]) or session["itemIds"][cursor] != item_id:
            raise BridgeError("stale_item")

        try:
            graded = unified_items.grade_item(
                target_item,
                answer_val,
                seed=session["seed"],
                archetypes_by_key=archetypes,
            )
        except ValueError as exc:
            if str(exc) == "empty_answer":
                raise BridgeError("empty_answer") from None
            raise BridgeError("bad_request") from None

        attempt_rec: dict[str, Any] = {
            "attemptId": expected_attempt_id,
            "sessionId": session_id,
            "itemId": item_id,
            "date": day,
            "unitCode": target_item["unitCode"],
            "archetypeKey": target_item["archetypeKey"],
            "formatId": target_item["formatId"],
            "content": target_item["content"],
            "skillChannel": target_item["skillChannel"],
            "role": target_item["role"],
            "outcome": graded["outcome"],
        }
        if graded["trapTag"] is not None:
            attempt_rec["trapTag"] = graded["trapTag"]

        stored_attempt, created = unified_results.record_attempt(
            results_store,
            attempt_rec,
            archetypes_by_key=archetypes,
            known_formats=known_formats,
        )
        if created:
            unified_results.compact_store(results_store, today=day)
            unified_results.validate_store(results_store)
            results_payload = unified_results._serialize_store(results_store)
            progress_files.atomic_write(results_path, results_payload)

        ans_entry = {
            "attemptId": stored_attempt["attemptId"],
            "outcome": stored_attempt["outcome"],
        }
        if "trapTag" in stored_attempt:
            ans_entry["trapTag"] = stored_attempt["trapTag"]
        session["answered"][item_id] = ans_entry
        _advance_cursor(session)
        _save_session_store_unlocked(sessions_store, sessions_path)

        done, new_cursor, total, next_item = _next_item_payload(session, items_by_id)
        return {
            "sessionId": session_id,
            "itemId": item_id,
            "attemptId": stored_attempt["attemptId"],
            "outcome": graded["outcome"],
            "trapTag": graded["trapTag"],
            "reveal": graded["reveal"],
            "explanation": graded["explanation"],
            "feedback": graded["feedback"],
            "idempotentReplay": False,
            "done": done,
            "cursor": new_cursor,
            "totalItems": total,
            "nextItem": next_item,
            "sessionSummary": _session_summary(session),
        }


def summary(*, session_id: Any = None, today: str | None = None) -> dict[str, Any]:
    """Return counts-only unified results summary plus optional session counts (zero text, zero answer keys)."""
    _resolve_today(today)
    try:
        results_report = unified_results.summarize(unified_results.load_store())
    except ValueError:
        raise CorruptStoreError(unified_results._CORRUPT) from None

    session_summary: dict[str, Any] | None = None
    if session_id is not None:
        if not unified_results._is_id("session", session_id):
            raise BridgeError("bad_request")
        store = load_session_store()
        session = _find_session(store, session_id)
        session_summary = _session_summary(session)

    return {**results_report, "sessionSummary": session_summary}


def dispatch(req: dict[str, Any]) -> dict[str, Any]:
    """Validate and execute one JSON bridge request without leaking learner values."""
    if not isinstance(req, dict):
        return {"error": "bad_request"}
    cmd = req.get("cmd")
    allowed = _ALLOWED_CMD_KEYS.get(cmd) if isinstance(cmd, str) else None
    if allowed is None or set(req) - allowed:
        return {"error": "bad_request"}

    try:
        today_arg = req["today"] if "today" in req else None
        if "today" in req and not isinstance(today_arg, str):
            raise BridgeError("bad_request")

        if cmd == "units":
            return units(today=today_arg)
        if cmd == "start":
            if "unitCode" not in req or "skillChannel" not in req:
                raise BridgeError("bad_request")
            return start(
                req["unitCode"],
                req["skillChannel"],
                today=today_arg,
                fresh=req.get("fresh", False),
            )
        if cmd == "item":
            if "sessionId" not in req:
                raise BridgeError("bad_request")
            return item(req["sessionId"], today=today_arg)
        if cmd == "answer":
            if "sessionId" not in req or "itemId" not in req or "answer" not in req:
                raise BridgeError("bad_request")
            return answer(req["sessionId"], req["itemId"], req["answer"], today=today_arg)
        if cmd == "summary":
            sid_arg = req["sessionId"] if "sessionId" in req else None
            if "sessionId" in req and sid_arg is None:
                raise BridgeError("bad_request")
            return summary(session_id=sid_arg, today=today_arg)
    except BridgeError as exc:
        return {"error": exc.code}
    except CorruptStoreError:
        return {"error": "corrupt_store"}
    except ValueError:
        return {"error": "bad_request"}
    return {"error": "bad_request"}


def main() -> int:
    """Stdin/stdout JSON bridge entry point (never prints tracebacks)."""
    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES or not raw.strip():
            raise ValueError
        req = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
        if not isinstance(req, dict):
            raise ValueError
    except (UnicodeDecodeError, ValueError):
        print(json.dumps({"error": "bad_request"}))
        return 2

    try:
        out = dispatch(req)
    except Exception:  # noqa: BLE001 - never print a traceback that could carry learner text
        print(json.dumps({"error": "internal"}))
        return 1

    print(json.dumps(out, ensure_ascii=False))
    return _EXIT.get(out.get("error", ""), 1 if out.get("error") else 0)


if __name__ == "__main__":
    raise SystemExit(main())
