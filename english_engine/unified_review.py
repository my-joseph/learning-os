"""Text-free review loop for English unified practice (Ph1).

Local and gitignored: ``progress/_english/unified_review.json``. No model call, no network. The store
keeps one entry per ``unitCode x archetypeKey x skillChannel x trapTag`` with a stage, ISO dates and
counters. It never holds learner text, word text, item text, item IDs or session IDs; the only IDs it
keeps are the last 200 opaque ``attemptId``s so a replayed answer is never counted twice. Unit results
still never feed ``word_stages.json`` or ``sentences.json``.

Rules (pattern from Math, own store):
- An ``incorrect`` attempt with a registered ``trapTag`` creates the entry or resets it to stage 1, due the
  next day, and adds one miss.
- A ``correct`` attempt on the same ``unitCode x archetypeKey x skillChannel`` advances every entry that is
  due that day (``dueDate <= attempt date``) by one stage. Entries that are not yet due are left alone, so
  ordinary practice cannot cram a review. Stage 5 stays at 5 and is due again in 35 days.
- ``form_checked`` and ``self_checked`` never change an entry.
- Intervals are Math's ``scripts/review_items.py`` ``REVIEW_INTERVALS``: 1, 3, 7, 16, 35 days (a test pins
  the two tables together).

Shape is checked on load and on write; the vault is only read at write time (``apply_attempt``) and when
listing or serving, so retiring an archetype or renaming a trap never breaks an existing store.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import random
import stat
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from english_engine import progress_files, skill_channels, unified_items, unified_results

STORE_VERSION = 1
STORE_FILENAME = "unified_review.json"
MAX_STORE_BYTES = 256 * 1024
MAX_ENTRIES = 400
MAX_APPLIED_IDS = 200
MAX_MISSES = 999
MIN_STAGE = 1
MAX_STAGE = 5
REVIEW_INTERVALS: dict[int, int] = {1: 1, 2: 3, 3: 7, 4: 16, 5: 35}
REVIEW_PRACTICE_MAX_ITEMS = 8
LIST_LIMIT = 20

STORE_KEYS = frozenset({"version", "entries", "applied"})
ENTRY_KEYS = frozenset(
    {
        "unitCode",
        "archetypeKey",
        "skillChannel",
        "trapTag",
        "stage",
        "dueDate",
        "lastDate",
        "lastMissDate",
        "misses",
    }
)

_CORRUPT = "unified review store is corrupt or not the current shape; it was not changed. Fix or remove it by hand"
_OVERSIZED = "unified review store exceeds the maximum allowed size; it was not changed"


def store_path() -> Path:
    from english_engine import word_stages as ws

    return ws.english_dir() / STORE_FILENAME


def new_store() -> dict[str, Any]:
    return {"version": STORE_VERSION, "entries": [], "applied": []}


def entry_key(entry: dict[str, Any]) -> tuple[str, str, str, str]:
    return (entry["unitCode"], entry["archetypeKey"], entry["skillChannel"], entry["trapTag"])


# --- Validation (shape only; never echoes values) ---------------------------------------------------------------------
def validate_entry_shape(entry: Any) -> None:
    if not isinstance(entry, dict) or set(entry) != ENTRY_KEYS:
        raise ValueError("review entry has invalid keys")
    if not (isinstance(entry["unitCode"], str) and unified_results._UNIT_CODE_RE.fullmatch(entry["unitCode"])):
        raise ValueError("review entry unitCode is invalid")
    if not unified_results._is_slug(entry["archetypeKey"]) or not unified_results._is_slug(entry["trapTag"]):
        raise ValueError("review entry archetypeKey or trapTag is invalid")
    if entry["skillChannel"] not in skill_channels.CHANNELS:
        raise ValueError("review entry skillChannel is invalid")
    stage = entry["stage"]
    if type(stage) is not int or not MIN_STAGE <= stage <= MAX_STAGE:
        raise ValueError("review entry stage is out of range")
    misses = entry["misses"]
    if type(misses) is not int or not 1 <= misses <= MAX_MISSES:
        raise ValueError("review entry misses is out of range")
    for name in ("dueDate", "lastDate", "lastMissDate"):
        unified_results._parse_iso_date(entry[name], name)


def validate_store(store: Any) -> None:
    if not isinstance(store, dict) or set(store) != STORE_KEYS:
        raise ValueError("review store must have exactly version, entries and applied")
    if type(store["version"]) is not int or store["version"] != STORE_VERSION:
        raise ValueError("unsupported review store version")
    entries = store["entries"]
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
        raise ValueError("entries must be a bounded list")
    seen: set[tuple[str, str, str, str]] = set()
    for entry in entries:
        validate_entry_shape(entry)
        key = entry_key(entry)
        if key in seen:
            raise ValueError("duplicate review entry")
        seen.add(key)
    applied = store["applied"]
    if not isinstance(applied, list) or len(applied) > MAX_APPLIED_IDS:
        raise ValueError("applied must be a bounded list")
    if any(not unified_results._is_id("attemptId", aid) for aid in applied) or len(set(applied)) != len(applied):
        raise ValueError("applied entries must be distinct attemptIds")


def _serialize(store: dict[str, Any]) -> str:
    payload = json.dumps(store, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if len(payload.encode("utf-8")) > MAX_STORE_BYTES:
        raise ValueError(_OVERSIZED)
    return payload


def load_store(path: Path | None = None) -> dict[str, Any]:
    """Empty store if missing; corrupt, oversized, symlinked or escaping stores raise without touching disk."""
    resolved = unified_results._assert_in_english_dir(store_path() if path is None else Path(path))
    if not resolved.exists():
        return new_store()
    try:
        if resolved.stat(follow_symlinks=False).st_size > MAX_STORE_BYTES:
            raise ValueError(_OVERSIZED)
        with resolved.open("rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raise ValueError(unified_results._BAD_PATH)
            raw = fh.read(MAX_STORE_BYTES + 1)
    except OSError:
        raise ValueError(_CORRUPT) from None
    if len(raw) > MAX_STORE_BYTES:
        raise ValueError(_OVERSIZED)
    try:
        store = json.loads(raw.decode("utf-8"), parse_constant=unified_results._reject_json_constant)
    except (UnicodeDecodeError, ValueError):
        raise ValueError(_CORRUPT) from None
    try:
        validate_store(store)
    except ValueError:
        raise ValueError(_CORRUPT) from None
    return store


def write_store_unlocked(store: dict[str, Any], path: Path | None = None) -> Path:
    """Validate and atomically write; the caller already holds ``progress_files.locked()``."""
    resolved = unified_results._assert_in_english_dir(store_path() if path is None else Path(path))
    validate_store(store)
    progress_files.atomic_write(resolved, _serialize(store))
    return resolved


def save_store(store: dict[str, Any], path: Path | None = None) -> Path:
    resolved = unified_results._assert_in_english_dir(store_path() if path is None else Path(path))
    validate_store(store)
    payload = _serialize(store)
    with progress_files.locked():
        progress_files.atomic_write(resolved, payload)
    return resolved


# --- Feed -------------------------------------------------------------------------------------------------------------
def _add_days(iso: str, days: int) -> str:
    return (date.fromisoformat(iso) + timedelta(days=days)).isoformat()


def _enforce_entry_cap(store: dict[str, Any]) -> None:
    entries = store["entries"]
    if len(entries) <= MAX_ENTRIES:
        return
    # Drop the most settled and oldest entries first.
    entries.sort(key=lambda e: (-e["stage"], e["lastDate"], entry_key(e)))
    del entries[: len(entries) - MAX_ENTRIES]


def apply_attempt(
    store: dict[str, Any],
    attempt: dict[str, Any],
    *,
    archetypes_by_key: dict[str, dict[str, Any]],
    known_formats: dict[str, dict[str, str]],
) -> bool:
    """Idempotently feed one recorded attempt into ``store`` (caller saves).

    Returns True when the attempt was applied and its ``attemptId`` remembered, False for a replay or an
    outcome that never changes a review entry (``form_checked`` and ``self_checked``).

    A forged, unregistered ``trapTag`` or a retired or unknown archetype is rejected with ``ValueError``.
    """
    if not isinstance(attempt, dict):
        raise ValueError("attempt must be an object")
    unified_results.validate_attempt_against_vault(
        attempt, archetypes_by_key=archetypes_by_key, known_formats=known_formats
    )
    attempt_id = attempt["attemptId"]
    if attempt_id in store["applied"]:
        return False
    outcome = attempt["outcome"]
    if outcome not in unified_results.GRADED_OUTCOMES:
        return False

    day = attempt["date"]
    base = (attempt["unitCode"], attempt["archetypeKey"], attempt["skillChannel"])
    if outcome == "incorrect":
        tag = attempt.get("trapTag")
        if tag is not None:
            key = (*base, tag)
            existing = next((e for e in store["entries"] if entry_key(e) == key), None)
            if existing is None:
                store["entries"].append(
                    {
                        "unitCode": base[0],
                        "archetypeKey": base[1],
                        "skillChannel": base[2],
                        "trapTag": tag,
                        "stage": MIN_STAGE,
                        "dueDate": _add_days(day, REVIEW_INTERVALS[MIN_STAGE]),
                        "lastDate": day,
                        "lastMissDate": day,
                        "misses": 1,
                    }
                )
            else:
                existing["stage"] = MIN_STAGE
                existing["dueDate"] = _add_days(day, REVIEW_INTERVALS[MIN_STAGE])
                existing["lastDate"] = day
                existing["lastMissDate"] = day
                existing["misses"] = min(MAX_MISSES, existing["misses"] + 1)
    else:  # correct
        for entry in store["entries"]:
            if entry_key(entry)[:3] == base and entry["dueDate"] <= day:
                entry["stage"] = min(MAX_STAGE, entry["stage"] + 1)
                entry["dueDate"] = _add_days(day, REVIEW_INTERVALS[entry["stage"]])
                entry["lastDate"] = day

    store["applied"] = [*store["applied"], attempt_id][-MAX_APPLIED_IDS:]
    _enforce_entry_cap(store)
    return True


# --- Reading ----------------------------------------------------------------------------------------------------------
def servable_entries(
    store: dict[str, Any],
    archetypes_by_key: dict[str, dict[str, Any]],
    *,
    channels: tuple[str, ...] = ("reading", "writing"),
    items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Entries whose archetype is still ``reviewed``, unit matches, trap is still registered, channel allowed.

    With ``items`` (the SERVED items), an entry also needs at least one graded, non-guided served item in its
    unit x archetype x channel; entries with none are left out of counts and lists (they stay in the store).
    """
    available = (
        None
        if items is None
        else {
            (it["unitCode"], it["archetypeKey"], it["skillChannel"]) for it in items if not unified_items.is_guided(it)
        }
    )
    out: list[dict[str, Any]] = []
    for entry in store["entries"]:
        arch = archetypes_by_key.get(entry["archetypeKey"])
        if not isinstance(arch, dict) or arch.get("status") != "reviewed":
            continue
        if arch.get("unitCode") != entry["unitCode"] or entry["skillChannel"] not in channels:
            continue
        traps = {ep.get("trapTag") for ep in arch.get("errorPatterns", []) if isinstance(ep, dict)}
        if entry["trapTag"] not in traps:
            continue
        if available is not None and (entry["unitCode"], entry["archetypeKey"], entry["skillChannel"]) not in available:
            continue
        out.append(entry)
    return out


def rank(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Most missed first, then most recent miss, then a stable key."""
    return sorted(entries, key=lambda e: (-e["misses"], _neg_date(e["lastMissDate"]), entry_key(e)))


def _neg_date(iso: str) -> int:
    return -date.fromisoformat(iso).toordinal()


def is_due(entry: dict[str, Any], day: str) -> bool:
    return entry["dueDate"] <= day


def public_row(entry: dict[str, Any], archetypes_by_key: dict[str, dict[str, Any]], day: str) -> dict[str, Any]:
    return {
        "unitCode": entry["unitCode"],
        "archetypeKey": entry["archetypeKey"],
        "name": archetypes_by_key[entry["archetypeKey"]]["name"],
        "skillChannel": entry["skillChannel"],
        "trapTag": entry["trapTag"],
        "misses": entry["misses"],
        "recurring": entry["misses"] >= 2,
        "stage": entry["stage"],
        "dueDate": entry["dueDate"],
        "lastMissDate": entry["lastMissDate"],
        "due": is_due(entry, day),
    }


def due_report(
    store: dict[str, Any],
    archetypes_by_key: dict[str, dict[str, Any]],
    day: str,
    *,
    items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    due = rank([e for e in servable_entries(store, archetypes_by_key, items=items) if is_due(e, day)])
    by_channel = {ch: 0 for ch in ("reading", "writing")}
    for e in due:
        by_channel[e["skillChannel"]] += 1
    return {
        "today": day,
        "dueCount": len(due),
        "byChannel": by_channel,
        "entries": [public_row(e, archetypes_by_key, day) for e in due[:LIST_LIMIT]],
    }


def wrong_report(
    store: dict[str, Any],
    archetypes_by_key: dict[str, dict[str, Any]],
    day: str,
    *,
    unit_code: str | None = None,
    items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    pool = servable_entries(store, archetypes_by_key, items=items)
    if unit_code is not None:
        pool = [e for e in pool if e["unitCode"] == unit_code]
    ranked = rank(pool)
    return {
        "today": day,
        "total": len(ranked),
        "entries": [public_row(e, archetypes_by_key, day) for e in ranked[:LIST_LIMIT]],
    }


# --- Practice selection -----------------------------------------------------------------------------------------------
def _item_trap_tags(item: dict[str, Any]) -> set[str]:
    tags: set[str] = set()
    for field in ("distractorTraps", "wrongAnswerTraps"):
        value = item.get(field)
        if isinstance(value, dict):
            tags.update(v for v in value.values() if isinstance(v, str))
    default = item.get("defaultTrapTag")
    if isinstance(default, str):
        tags.add(default)
    return tags


def select_review_items(
    store: dict[str, Any],
    archetypes_by_key: dict[str, dict[str, Any]],
    items: list[dict[str, Any]],
    *,
    channel: str,
    day: str,
    seed: str,
    recent_item_ids: list[str],
    count: int = REVIEW_PRACTICE_MAX_ITEMS,
) -> tuple[str, list[dict[str, Any]]]:
    """Pick up to ``count`` graded items for due entries (else top-ranked entries) of one channel.

    Returns ``(mode, items)`` with ``mode`` ``"due"`` or ``"top"``. Only items of a reviewed archetype in an
    entry are served; guided (self-checked) items are never served; listening and speaking never appear
    because the bank has none and the channel is checked by the caller. Items whose traps include the
    entry's ``trapTag`` come first.
    """
    candidates = [e for e in servable_entries(store, archetypes_by_key, channels=(channel,), items=items)]
    if not candidates:
        return "none", []
    due = rank([e for e in candidates if is_due(e, day)])
    mode, ordered = ("due", due) if due else ("top", rank(candidates))

    seen = {iid: idx for idx, iid in enumerate(recent_item_ids)}
    rng = random.Random(int.from_bytes(hashlib.sha256(f"review:{channel}:{seed}".encode()).digest()[:8], "big"))
    queues: list[list[dict[str, Any]]] = []
    for entry in ordered:
        pool = [
            it
            for it in items
            if it["archetypeKey"] == entry["archetypeKey"]
            and it["unitCode"] == entry["unitCode"]
            and it["skillChannel"] == channel
            and not unified_items.is_guided(it)
        ]
        ranked_pool = sorted(
            pool,
            key=lambda it: (
                0 if entry["trapTag"] in _item_trap_tags(it) else 1,
                1 if it["itemId"] in seen else 0,
                seen.get(it["itemId"], -1),
                rng.random(),
                it["itemId"],
            ),
        )
        queues.append(copy.deepcopy(ranked_pool))

    chosen: list[dict[str, Any]] = []
    chosen_ids: set[str] = set()
    progressed = True
    while len(chosen) < count and progressed:
        progressed = False
        for queue in queues:
            while queue and queue[0]["itemId"] in chosen_ids:
                queue.pop(0)
            if queue and len(chosen) < count:
                it = queue.pop(0)
                chosen.append(it)
                chosen_ids.add(it["itemId"])
                progressed = True
    return (mode if chosen else "none"), chosen
