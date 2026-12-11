"""Text-free session store and JSON bridge for English unified practice reading and writing (Steps 4b-1, 4b-2).

Local and gitignored: ``progress/_english/unified_sessions.json``. No model calls and
no network use. Never writes ``word_stages.json`` or ``sentences.json``.

CLI (one JSON object on stdin, one JSON object on stdout, no tracebacks):
    python -m english_engine.unified_session

Contract for callers (Studio, step 4c): the date is always the server's own local clock. The CLI
rejects any request carrying a ``today`` key, so a browser value can never reach it. Guided writing
items (``writing-guided-mini-paragraph``, ``writing-guided-dialogue``) accept only
``{cmd, sessionId, itemId, checks: [bool]}``; the learner's text stays in the browser and is never sent.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
import sys
from collections.abc import Collection
from datetime import date
from pathlib import Path
from typing import Any

from english_engine import (
    archetype_vault,
    progress_files,
    skill_channels,
    unified_items,
    unified_results,
    unified_review,
)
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
_ANSWERED_OUTCOMES = (*unified_results.GRADED_OUTCOMES, "self_checked")
BRIDGE_CHANNELS = ("reading", "writing")
REVIEW_UNIT = "review"  # session key `review:<channel>`: a mixed-unit review session, one channel
_SEED_RE = re.compile(r"\A[A-Za-z0-9_-]{1,64}\Z")
_UNIT_CODE_RE = re.compile(r"\AENG-T[0-9]{2}-C[0-9]{2}-U[0-9]{2}\Z")

_ALLOWED_CMD_KEYS: dict[str, frozenset[str]] = {
    "units": frozenset({"cmd"}),
    "start": frozenset({"cmd", "unitCode", "skillChannel", "fresh"}),
    "start_combined": frozenset({"cmd", "unitCode", "fresh"}),
    "item": frozenset({"cmd", "sessionId", "itemId"}),
    "answer": frozenset({"cmd", "sessionId", "itemId", "answer", "checks"}),
    "summary": frozenset({"cmd", "sessionId"}),
    "combined_summary": frozenset({"cmd", "readingSessionId", "writingSessionId"}),
    "review_due": frozenset({"cmd"}),
    "wrong_list": frozenset({"cmd", "unitCode"}),
    "review_practice": frozenset({"cmd", "skillChannel", "fresh"}),
}
_MISSING: Any = object()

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
    "nothing_to_review": 10,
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
    if not isinstance(outcome, str) or outcome not in _ANSWERED_OUTCOMES:
        raise ValueError("answered outcome must be correct, incorrect or self_checked")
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
        if sess["unitCode"] != u_code or not (u_code == REVIEW_UNIT or _UNIT_CODE_RE.fullmatch(u_code)):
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
    self_checked = sum(1 for rec in answered.values() if rec["outcome"] == "self_checked")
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
        "selfCheckedCount": self_checked,
        "done": session["cursor"] >= total,
        "trapCounts": {k: traps[k] for k in sorted(traps)},
    }


def _find_session(store: dict[str, Any], session_id: str) -> dict[str, Any]:
    for sess in store["sessions"].values():
        if sess["sessionId"] == session_id:
            return sess
    raise BridgeError("unknown_session")


def _load_bank_context(
    *, all_forms: bool = False
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, str]], list[dict[str, Any]]]:
    """Archetypes, formats and the SERVED items (see ``unified_items.SERVED_RESPONSE_FORMS``).

    ``all_forms=True`` returns every bank item; only ``start`` and ``start_combined`` use it, to tell a unit
    with no servable item (``channel_not_ready``) from an unknown unit.
    """
    archetypes = unified_items.load_chapter_archetypes()
    known_formats = archetype_vault.load_known_formats()
    items = unified_items.load_reading_bank(
        archetypes_by_key=archetypes, known_formats=known_formats
    ) + unified_items.load_writing_bank(archetypes_by_key=archetypes, known_formats=known_formats)
    return archetypes, known_formats, (items if all_forms else unified_items.served_only(items))


def units(*, today: str | None = None) -> dict[str, Any]:
    """List available units with their selectable channels and active-today sessions (zero keys or answers)."""
    day = _resolve_today(today)
    archetypes, _known_formats, items = _load_bank_context()
    store = load_session_store()

    by_unit: dict[str, dict[str, str]] = {}
    channels_by_unit: dict[str, set[str]] = {}
    for item in items:
        ucode = item["unitCode"]
        akey = item["archetypeKey"]
        by_unit.setdefault(ucode, {})[akey] = archetypes[akey]["name"]
        channels_by_unit.setdefault(ucode, set()).add(item["skillChannel"])

    unit_rows: list[dict[str, Any]] = []
    for ucode in sorted(by_unit):
        arch_rows = [{"archetypeKey": akey, "name": by_unit[ucode][akey]} for akey in sorted(by_unit[ucode])]
        selectable = [c for c in BRIDGE_CHANNELS if c in channels_by_unit[ucode]]
        active_by_channel: dict[str, dict[str, Any] | None] = {}
        for channel in selectable:
            active = store["sessions"].get(f"{ucode}:{channel}")
            if active is not None and active["date"] == day:
                total = len(active["itemIds"])
                active_by_channel[channel] = {
                    "totalItems": total,
                    "answeredItems": len(active["answered"]),
                    "cursor": active["cursor"],
                    "done": active["cursor"] >= total,
                }
            else:
                active_by_channel[channel] = None
        unit_rows.append(
            {
                "unitCode": ucode,
                "archetypes": arch_rows,
                "selectableChannels": selectable,
                "combinedReadingWriting": "reading" in selectable and "writing" in selectable,
                "activeSession": active_by_channel.get("reading"),
                "activeSessions": active_by_channel,
            }
        )
    return {"today": day, "units": unit_rows}


def _check_start_channel(skill_channel: Any, known_formats: dict[str, dict[str, str]]) -> str:
    if not isinstance(skill_channel, str):
        raise BridgeError("bad_request")
    try:
        skill_channels.require_selectable_channel(skill_channel, known_formats)
    except ValueError:
        if skill_channel in skill_channels.CHANNELS:
            raise BridgeError("channel_unavailable") from None
        raise BridgeError("bad_request") from None
    if skill_channel not in BRIDGE_CHANNELS:
        raise BridgeError("channel_not_ready")
    return skill_channel


def _has_unanswered_hidden_item(session: dict[str, Any], served_ids: Collection[str]) -> bool:
    return any(iid not in served_ids and iid not in session["answered"] for iid in session["itemIds"])


def _resumable(existing: dict[str, Any] | None, day: str, served_ids: Collection[str]) -> bool:
    """A same-day unfinished session is resumed, unless it still holds an unanswered item that is now hidden."""
    if existing is None or existing["date"] != day or existing["cursor"] >= len(existing["itemIds"]):
        return False
    return not _has_unanswered_hidden_item(existing, served_ids)


def _open_session(
    store: dict[str, Any],
    unit_code: str,
    skill_channel: str,
    *,
    day: str,
    items: list[dict[str, Any]],
    all_items: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], bool, bool]:
    """Resume today's unfinished session or create a new one in ``store`` (caller saves). Returns (session, resumed, created).

    An unfinished same-day session is always resumed, so a timed-out answer retried later still finds its
    session. A finished or older session is replaced by a new one.
    """
    channel_items = [it for it in items if it["unitCode"] == unit_code and it["skillChannel"] == skill_channel]
    if not channel_items:
        known = items if all_items is None else all_items
        raise BridgeError("channel_not_ready" if any(it["unitCode"] == unit_code for it in known) else "unknown_unit")
    skey = f"{unit_code}:{skill_channel}"
    existing = store["sessions"].get(skey)
    if _resumable(existing, day, {it["itemId"] for it in channel_items}):
        return existing, True, False
    existing_ids = {s["sessionId"] for s in store["sessions"].values()}
    while True:
        sid = ws.opaque_id("session", secrets.token_hex(16))
        if sid not in existing_ids:
            break
    seed = secrets.token_hex(16)
    selected = unified_items.select_items(
        unit_code,
        seed=seed,
        recent_item_ids=store["recentItemIds"],
        count=unified_items.SESSION_TARGET_ITEMS,
        items=channel_items,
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
    return session, False, True


def _progress(session: dict[str, Any]) -> list[dict[str, Any]]:
    """Session order with an answered flag per item (opaque ids only), so a client can move freely."""
    answered = session["answered"]
    return [{"itemId": iid, "answered": iid in answered} for iid in session["itemIds"]]


def _start_payload(session: dict[str, Any], resumed: bool, items_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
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
        "progress": _progress(session),
    }


def start(
    unit_code: Any,
    skill_channel: Any,
    *,
    today: str | None = None,
    fresh: Any = False,
) -> dict[str, Any]:
    """Start or resume today's reading or writing session for ``(unit_code, skill_channel)``.

    An unfinished same-day session is resumed unless it still has an unanswered hidden item.
    ``fresh`` is validated but does not affect whether the session is resumed.
    """
    day = _resolve_today(today)
    if type(fresh) is not bool:
        raise BridgeError("bad_request")
    if not isinstance(unit_code, str):
        raise BridgeError("bad_request")

    _archetypes, known_formats, all_items = _load_bank_context(all_forms=True)
    items = unified_items.served_only(all_items)
    channel = _check_start_channel(skill_channel, known_formats)
    items_by_id = {it["itemId"]: it for it in items if it["unitCode"] == unit_code}
    sessions_path = unified_results._assert_in_english_dir(session_store_path())

    with progress_files.locked():
        unified_results.sweep_stale_temps(sessions_path.parent)
        store = load_session_store(sessions_path)
        session, resumed, created = _open_session(store, unit_code, channel, day=day, items=items, all_items=all_items)
        if created:
            _save_session_store_unlocked(store, sessions_path)
    return _start_payload(session, resumed, items_by_id)


def start_combined(unit_code: Any, *, today: str | None = None, fresh: Any = False) -> dict[str, Any]:
    """Open a Reading and a Writing session for one unit: two independent sessionIds, scored separately."""
    day = _resolve_today(today)
    if type(fresh) is not bool or not isinstance(unit_code, str):
        raise BridgeError("bad_request")
    _archetypes, _known_formats, all_items = _load_bank_context(all_forms=True)
    items = unified_items.served_only(all_items)
    items_by_id = {it["itemId"]: it for it in items if it["unitCode"] == unit_code}
    sessions_path = unified_results._assert_in_english_dir(session_store_path())

    with progress_files.locked():
        unified_results.sweep_stale_temps(sessions_path.parent)
        store = load_session_store(sessions_path)
        opened = {
            ch: _open_session(store, unit_code, ch, day=day, items=items, all_items=all_items) for ch in BRIDGE_CHANNELS
        }
        if any(created for _s, _r, created in opened.values()):
            _save_session_store_unlocked(store, sessions_path)
    return {
        "unitCode": unit_code,
        "order": list(BRIDGE_CHANNELS),
        "sessions": {ch: _start_payload(sess, resumed, items_by_id) for ch, (sess, resumed, _c) in opened.items()},
    }


def combined_summary(reading_session_id: Any, writing_session_id: Any, *, today: str | None = None) -> dict[str, Any]:
    """Report a Reading and a Writing session side by side. Nothing is added across the two."""
    _resolve_today(today)
    if not unified_results._is_id("session", reading_session_id) or not unified_results._is_id(
        "session", writing_session_id
    ):
        raise BridgeError("bad_request")
    store = load_session_store()
    reading = _find_session(store, reading_session_id)
    writing = _find_session(store, writing_session_id)
    if reading["skillChannel"] != "reading" or writing["skillChannel"] != "writing":
        raise BridgeError("bad_request")
    if reading["unitCode"] != writing["unitCode"]:
        raise BridgeError("bad_request")
    return {
        "unitCode": reading["unitCode"],
        "reading": _session_summary(reading),
        "writing": _session_summary(writing),
    }


def item(session_id: Any, item_id: Any = None, *, today: str | None = None) -> dict[str, Any]:
    """Return a key-free item for ``session_id``.

    Without ``item_id``: the first unanswered item (or ``done: true``). With ``item_id``: that item, if it
    belongs to this session (answered or not); any other id is ``stale_item``. ``cursor`` is always the
    index of the first unanswered item.
    """
    day = _resolve_today(today)
    if not unified_results._is_id("session", session_id):
        raise BridgeError("bad_request")
    if item_id is not None and not unified_results._is_id("itemId", item_id):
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
    if item_id is not None:
        if item_id not in session["itemIds"] or item_id not in items_by_id:
            raise BridgeError("stale_item")
        public = unified_items.public_item(items_by_id[item_id], seed=session["seed"])
    elif done:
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
        "progress": _progress(session),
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
    answer_val: Any = _MISSING,
    *,
    checks: Any = _MISSING,
    today: str | None = None,
) -> dict[str, Any]:
    """Grade one item answer, or record a guided self-check, idempotently under a single shared lock.

    Auto-graded items take ``answer_val`` only. Guided writing items take ``checks`` only (a list of
    booleans, one per rubric check) and are recorded as ``self_checked``; any text is refused.
    """
    day = _resolve_today(today)
    if not unified_results._is_id("session", session_id) or not unified_results._is_id("itemId", item_id):
        raise BridgeError("bad_request")

    sessions_path = unified_results._assert_in_english_dir(session_store_path())
    results_path = unified_results._assert_in_english_dir(unified_results.store_path())
    review_path = unified_results._assert_in_english_dir(unified_review.store_path())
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
        # A session that needs replacing cannot return a visible next item after every answer.
        if target_item is None or _has_unanswered_hidden_item(session, items_by_id):
            raise BridgeError("stale_item")

        guided = unified_items.is_guided(target_item)
        if guided:
            if checks is _MISSING or answer_val is not _MISSING:
                raise BridgeError("bad_request")
            try:
                unified_items.validate_guided_checks(target_item, checks)
            except ValueError:
                raise BridgeError("bad_request") from None
        elif answer_val is _MISSING or checks is not _MISSING:
            raise BridgeError("bad_request")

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
            review_store = unified_review.load_store(review_path)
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
            # A crash between the results write and the review write is repaired here (idempotent by attemptId).
            try:
                fed = unified_review.apply_attempt(
                    review_store, existing_attempt, archetypes_by_key=archetypes, known_formats=known_formats
                )
            except ValueError:
                fed = False  # the archetype or trap was retired since; the old attempt just stays unreviewed
            if fed:
                unified_review.write_store_unlocked(review_store, review_path)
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

        # Any unanswered item of this session may be answered in any order (membership was checked above).
        if guided:
            graded = unified_items.grade_guided(target_item, checks)
        else:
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
        if unified_review.apply_attempt(
            review_store, stored_attempt, archetypes_by_key=archetypes, known_formats=known_formats
        ):
            unified_review.write_store_unlocked(review_store, review_path)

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


def review_due(*, today: str | None = None) -> dict[str, Any]:
    """What is due today: counts per channel and the due rows (plain names, no answers, no item ids)."""
    day = _resolve_today(today)
    archetypes, _known_formats, items = _load_bank_context()
    try:
        store = unified_review.load_store()
    except ValueError:
        raise CorruptStoreError(unified_review._CORRUPT) from None
    return unified_review.due_report(store, archetypes, day, items=items)


def wrong_list(*, unit_code: Any = None, today: str | None = None) -> dict[str, Any]:
    """ "What I get wrong": ranked recurring misses with plain archetype names (no answers, no item text)."""
    day = _resolve_today(today)
    if unit_code is not None and not (isinstance(unit_code, str) and _UNIT_CODE_RE.fullmatch(unit_code)):
        raise BridgeError("bad_request")
    archetypes, _known_formats, items = _load_bank_context()
    try:
        store = unified_review.load_store()
    except ValueError:
        raise CorruptStoreError(unified_review._CORRUPT) from None
    return unified_review.wrong_report(store, archetypes, day, unit_code=unit_code, items=items)


def review_practice(skill_channel: Any, *, today: str | None = None, fresh: Any = False) -> dict[str, Any]:
    """Start or resume today's review session (up to 8 items, one channel) through the normal answer path.

    Items come only from reviewed archetypes that have a review entry, from the existing banks, never from
    listening or speaking, and never from guided self-check items. An unfinished same-day review session
    is always resumed.
    """
    day = _resolve_today(today)
    if type(fresh) is not bool:
        raise BridgeError("bad_request")
    archetypes, known_formats, items = _load_bank_context()
    channel = _check_start_channel(skill_channel, known_formats)
    items_by_id = {it["itemId"]: it for it in items}
    sessions_path = unified_results._assert_in_english_dir(session_store_path())
    review_path = unified_results._assert_in_english_dir(unified_review.store_path())

    with progress_files.locked():
        unified_results.sweep_stale_temps(sessions_path.parent)
        store = load_session_store(sessions_path)
        try:
            review_store = unified_review.load_store(review_path)
        except ValueError:
            raise CorruptStoreError(unified_review._CORRUPT) from None
        skey = f"{REVIEW_UNIT}:{channel}"
        existing = store["sessions"].get(skey)
        if _resumable(existing, day, items_by_id):
            session, resumed, mode = existing, True, None
        else:
            existing_ids = {s["sessionId"] for s in store["sessions"].values()}
            while True:
                sid = ws.opaque_id("session", secrets.token_hex(16))
                if sid not in existing_ids:
                    break
            seed = secrets.token_hex(16)
            mode, chosen = unified_review.select_review_items(
                review_store,
                archetypes,
                items,
                channel=channel,
                day=day,
                seed=seed,
                recent_item_ids=store["recentItemIds"],
            )
            if not chosen:
                raise BridgeError("nothing_to_review")
            ids = [it["itemId"] for it in chosen]
            session = {
                "sessionId": sid,
                "unitCode": REVIEW_UNIT,
                "skillChannel": channel,
                "date": day,
                "seed": seed,
                "itemIds": ids,
                "cursor": 0,
                "answered": {},
            }
            store["sessions"][skey] = session
            store["recentItemIds"] = (store["recentItemIds"] + ids)[-MAX_RECENT_ITEM_IDS:]
            resumed = False
            _save_session_store_unlocked(store, sessions_path)
    payload = _start_payload(session, resumed, items_by_id)
    payload["mode"] = mode
    return payload


def dispatch(req: dict[str, Any], *, today: str | None = None) -> dict[str, Any]:
    """Validate and execute one JSON bridge request without leaking learner values.

    ``today`` is a test seam for in-process callers only. The CLI never passes it, and a ``today`` key
    inside ``req`` is rejected like any other unknown key, so the server clock is the only date source.
    """
    if not isinstance(req, dict):
        return {"error": "bad_request"}
    cmd = req.get("cmd")
    allowed = _ALLOWED_CMD_KEYS.get(cmd) if isinstance(cmd, str) else None
    if allowed is None or set(req) - allowed:
        return {"error": "bad_request"}

    try:
        if cmd == "units":
            return units(today=today)
        if cmd == "start":
            if "unitCode" not in req or "skillChannel" not in req:
                raise BridgeError("bad_request")
            return start(req["unitCode"], req["skillChannel"], today=today, fresh=req.get("fresh", False))
        if cmd == "start_combined":
            if "unitCode" not in req:
                raise BridgeError("bad_request")
            return start_combined(req["unitCode"], today=today, fresh=req.get("fresh", False))
        if cmd == "item":
            if "sessionId" not in req:
                raise BridgeError("bad_request")
            return item(req["sessionId"], req["itemId"] if "itemId" in req else None, today=today)
        if cmd == "answer":
            if "sessionId" not in req or "itemId" not in req:
                raise BridgeError("bad_request")
            return answer(
                req["sessionId"],
                req["itemId"],
                req["answer"] if "answer" in req else _MISSING,
                checks=req["checks"] if "checks" in req else _MISSING,
                today=today,
            )
        if cmd == "summary":
            sid_arg = req["sessionId"] if "sessionId" in req else None
            if "sessionId" in req and sid_arg is None:
                raise BridgeError("bad_request")
            return summary(session_id=sid_arg, today=today)
        if cmd == "review_due":
            return review_due(today=today)
        if cmd == "wrong_list":
            return wrong_list(unit_code=req["unitCode"] if "unitCode" in req else None, today=today)
        if cmd == "review_practice":
            if "skillChannel" not in req:
                raise BridgeError("bad_request")
            return review_practice(req["skillChannel"], today=today, fresh=req.get("fresh", False))
        if cmd == "combined_summary":
            if "readingSessionId" not in req or "writingSessionId" not in req:
                raise BridgeError("bad_request")
            return combined_summary(req["readingSessionId"], req["writingSessionId"], today=today)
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
