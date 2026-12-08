"""Text-free local results store for English unified practice (Step 4a).

Local and gitignored: ``progress/_english/unified_results.json``. NO model is called
and no network is used. Stores only opaque typed IDs, ISO dates, curriculum/archetype/
format slugs, closed enums, 4 boolean form-check flags, and compacted integer counters.
Never writes to ``word_stages.json`` or ``sentences.json``.

Validation is split cleanly:
- Load time (``validate_attempt_shape``, ``validate_store``): checks structure, types,
  closed enums, regexes, deterministic ``attemptId``, and unique IDs. Never reads the
  language vault or format registry so retiring an archetype or renaming a trap never
  breaks an existing store.
- Write time (``validate_attempt_against_vault``): verifies active archetype status,
  matching ``unitCode``, bound ``(formatId, role, content)``, ``known_formats`` channel,
  selectable channel (refuses ``listening``/``speaking`` while 0 cards), and registered
  ``trapTag``.

CLI (counts only, no text or IDs):
    python -m english_engine.unified_results summary [--json]
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import json
import math
import os
import re
import stat
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from code_engine.sandbox import assert_safe_contained_path
from english_engine import progress_files, skill_channels
from english_engine import word_stages as ws
from progress_store import progress_root

STORE_VERSION = 1
STORE_FILENAME = "unified_results.json"
MAX_STORE_BYTES = 2 * 1024 * 1024
COMPACT_AFTER_DAYS = 90
MAX_RECENT_ATTEMPTS = 2000

CONTENTS = ("grammar", "vocabulary")
ROLES = ("recognise", "produce", "use")
OUTCOMES = ("correct", "incorrect", "form_checked", "self_checked")
GRADED_OUTCOMES = ("correct", "incorrect")
FORM_CHECK_KEYS = frozenset({"containsWord", "wordCount", "english", "ownSentence"})

STORE_KEYS = frozenset({"version", "attempts", "compacted"})
REQUIRED_ATTEMPT_KEYS = frozenset(
    {
        "attemptId",
        "sessionId",
        "itemId",
        "date",
        "unitCode",
        "archetypeKey",
        "formatId",
        "content",
        "skillChannel",
        "role",
        "outcome",
    }
)
OPTIONAL_ATTEMPT_KEYS = frozenset({"wordId", "trapTag", "checks"})
ATTEMPT_KEYS = REQUIRED_ATTEMPT_KEYS | OPTIONAL_ATTEMPT_KEYS

COMPACTED_KEYS = frozenset({"byAxis", "byArchetypeChannel"})
AXIS_BUCKET_KEYS = frozenset({"gradedCorrect", "gradedTotal", "formChecked", "formPassed", "selfChecked"})
ARCHETYPE_BUCKET_KEYS = AXIS_BUCKET_KEYS | frozenset({"trapCounts"})

_UNIT_CODE_RE = re.compile(r"^(?:ENG-T[0-9]{2}-C[0-9]{2}-U[0-9]{2}|cross-unit)$")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_MAX_SLUG_LEN = 120
_ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_MIN_SALT_BYTES = 16

_CORRUPT = "unified results store is corrupt or not the current shape; it was not changed. Fix or remove it by hand"
_OVERSIZED = "unified results store exceeds the maximum allowed size; it was not changed"
_BAD_PATH = "unified results path must be a regular file inside the English progress directory"


# --- Primitive validators (never echo input values in errors) ---------------------------------------------------------
def _is_slug(value: Any) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= _MAX_SLUG_LEN and bool(_SLUG_RE.fullmatch(value))


def _is_id(field: str, value: Any) -> bool:
    return isinstance(value, str) and bool(ws.ID_PATTERNS[field].fullmatch(value))


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_pos_int(value: Any) -> bool:
    return type(value) is int and value > 0


def _parse_iso_date(value: Any, name: str) -> date:
    """Fixed-message date check: `date.fromisoformat` may echo input values."""
    if not (isinstance(value, str) and _ISO_DATE_RE.fullmatch(value)):
        raise ValueError(f"{name} must be an ISO date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} must be an ISO date") from None


def _reject_json_constant(token: str) -> Any:
    raise ValueError(_CORRUPT)


# --- ID helpers -------------------------------------------------------------------------------------------------------
def make_attempt_id(session_id: str, item_id: str) -> str:
    """Deterministic opaque attemptId (`a_<16 hex>`) derived from `(sessionId, itemId)`."""
    if not _is_id("session", session_id):
        raise ValueError("sessionId must be a typed opaque id")
    if not _is_id("itemId", item_id):
        raise ValueError("itemId must be a typed opaque id")
    return ws.opaque_id("attemptId", f"unified:{session_id}:{item_id}")


def make_public_item_id(archetype_key: str, format_id: str, variant_id: str) -> str:
    """Deterministic opaque itemId (`i_<16 hex>`) for a public (non-bank) item."""
    if not _is_slug(archetype_key):
        raise ValueError("archetypeKey has the wrong format")
    if not _is_slug(format_id):
        raise ValueError("formatId has the wrong format")
    if not (isinstance(variant_id, str) and variant_id.strip()):
        raise ValueError("variantId must be a non-empty string")
    return ws.opaque_id("itemId", f"pub:{archetype_key}:{format_id}:{variant_id}")


def make_bank_item_id(kind: str, source_key: str, salt: bytes) -> str:
    """Keyed-HMAC opaque itemId (`i_<16 hex>`) for bank-derived items using a local secret salt."""
    if not (isinstance(kind, str) and kind.strip()):
        raise ValueError("kind must be a non-empty string")
    if not (isinstance(source_key, str) and source_key.strip()):
        raise ValueError("sourceKey must be a non-empty string")
    if not isinstance(salt, bytes) or len(salt) < _MIN_SALT_BYTES:
        raise ValueError("salt must be at least 16 bytes")
    digest = hmac.new(salt, f"itemId:{kind}:{source_key}".encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    return f"i_{digest}"


# --- Paths & containment ----------------------------------------------------------------------------------------------
def store_path() -> Path:
    return ws.english_dir() / STORE_FILENAME


def _resolved_english_dir() -> Path:
    return assert_safe_contained_path(
        ws.english_dir(),
        Path(progress_root()),
        expect_file=False,
        label="english progress directory",
        allow_missing=True,
    )


def _assert_english_dir_path(directory: Path) -> Path:
    try:
        base_resolved = _resolved_english_dir()
        resolved = assert_safe_contained_path(
            directory,
            Path(progress_root()),
            expect_file=False,
            label="english progress directory",
            allow_missing=True,
        )
    except ValueError:
        raise ValueError(_BAD_PATH) from None
    if not resolved.is_relative_to(base_resolved):
        raise ValueError(_BAD_PATH)
    return resolved


def _assert_in_english_dir(path: Path) -> Path:
    try:
        base_resolved = _resolved_english_dir()
        resolved = progress_files.contained_file(path)
    except ValueError:
        raise ValueError(_BAD_PATH) from None
    if resolved == base_resolved or not resolved.is_relative_to(base_resolved):
        raise ValueError(_BAD_PATH)
    return resolved


# --- Store shape & validation -----------------------------------------------------------------------------------------
def _new_axis_bucket() -> dict[str, int]:
    return {
        "gradedCorrect": 0,
        "gradedTotal": 0,
        "formChecked": 0,
        "formPassed": 0,
        "selfChecked": 0,
    }


def _new_archetype_bucket() -> dict[str, Any]:
    bucket: dict[str, Any] = _new_axis_bucket()
    bucket["trapCounts"] = {}
    return bucket


def new_store() -> dict[str, Any]:
    """Return an empty version-1 unified results store."""
    return {
        "version": STORE_VERSION,
        "attempts": [],
        "compacted": {"byAxis": {}, "byArchetypeChannel": {}},
    }


def validate_attempt_shape(rec: Any) -> None:
    """Validate attempt shape only (load-time safe: never accesses vault or format registry)."""
    if not isinstance(rec, dict):
        raise ValueError("attempt must be an object")
    extra = set(rec) - ATTEMPT_KEYS
    if extra:
        raise ValueError(f"{len(extra)} unexpected attempt key(s)")
    missing = REQUIRED_ATTEMPT_KEYS - set(rec)
    if missing:
        raise ValueError(f"missing attempt keys: {sorted(missing)}")

    if not _is_id("attemptId", rec["attemptId"]):
        raise ValueError("attemptId must be a typed opaque id")
    if not _is_id("session", rec["sessionId"]):
        raise ValueError("sessionId must be a typed opaque id")
    if not _is_id("itemId", rec["itemId"]):
        raise ValueError("itemId must be a typed opaque id")
    if "wordId" in rec and not _is_id("wordId", rec["wordId"]):
        raise ValueError("wordId must be a typed opaque id")
    if rec["attemptId"] != make_attempt_id(rec["sessionId"], rec["itemId"]):
        raise ValueError("attemptId does not match sessionId and itemId")

    _parse_iso_date(rec["date"], "date")

    if not (isinstance(rec["unitCode"], str) and _UNIT_CODE_RE.fullmatch(rec["unitCode"])):
        raise ValueError("unitCode has the wrong format")
    for key in ("archetypeKey", "formatId"):
        if not _is_slug(rec[key]):
            raise ValueError(f"{key} has the wrong format")

    if not (isinstance(rec["content"], str) and rec["content"] in CONTENTS):
        raise ValueError("content must be grammar or vocabulary")
    if not (isinstance(rec["skillChannel"], str) and rec["skillChannel"] in skill_channels.CHANNELS):
        raise ValueError("skillChannel must be one of the closed skill channels")
    if not (isinstance(rec["role"], str) and rec["role"] in ROLES):
        raise ValueError("role must be recognise, produce or use")
    if not (isinstance(rec["outcome"], str) and rec["outcome"] in OUTCOMES):
        raise ValueError("outcome must be one of the closed outcomes")

    if "trapTag" in rec:
        if rec["outcome"] != "incorrect":
            raise ValueError("trapTag is allowed only when outcome is incorrect")
        if not _is_slug(rec["trapTag"]):
            raise ValueError("trapTag has the wrong format")

    if rec["outcome"] == "form_checked":
        if "checks" not in rec:
            raise ValueError("checks is required when outcome is form_checked")
        checks = rec["checks"]
        if not isinstance(checks, dict):
            raise ValueError("checks must be an object")
        extra_checks = set(checks) - FORM_CHECK_KEYS
        if extra_checks:
            raise ValueError(f"{len(extra_checks)} unexpected checks key(s)")
        missing_checks = FORM_CHECK_KEYS - set(checks)
        if missing_checks:
            raise ValueError(f"missing checks keys: {sorted(missing_checks)}")
        if not all(type(val) is bool for val in checks.values()):
            raise ValueError("checks values must be booleans")
    elif "checks" in rec:
        raise ValueError("checks is allowed only when outcome is form_checked")


def _validate_bucket(bucket: Any, *, is_archetype: bool) -> None:
    if not isinstance(bucket, dict):
        raise ValueError("bucket must be an object")
    expected = ARCHETYPE_BUCKET_KEYS if is_archetype else AXIS_BUCKET_KEYS
    extra = set(bucket) - expected
    if extra:
        raise ValueError(f"{len(extra)} unexpected bucket key(s)")
    missing = expected - set(bucket)
    if missing:
        raise ValueError(f"missing bucket keys: {sorted(missing)}")
    for key in AXIS_BUCKET_KEYS:
        if not _is_nonneg_int(bucket[key]):
            raise ValueError(f"{key} must be a non-negative integer")
    if bucket["gradedCorrect"] > bucket["gradedTotal"]:
        raise ValueError("gradedCorrect cannot exceed gradedTotal")
    if bucket["formPassed"] > bucket["formChecked"]:
        raise ValueError("formPassed cannot exceed formChecked")
    if is_archetype:
        traps = bucket["trapCounts"]
        if not isinstance(traps, dict):
            raise ValueError("trapCounts must be an object")
        for tag, count in traps.items():
            if not _is_slug(tag) or not _is_pos_int(count):
                raise ValueError("trapCounts must map valid trap slugs to positive integers")


def validate_store(store: Any) -> None:
    """Validate full store shape (load-time safe: never accesses vault or format registry)."""
    if not isinstance(store, dict) or set(store) != STORE_KEYS:
        raise ValueError("store must have exactly version, attempts and compacted")
    if type(store["version"]) is not int or store["version"] != STORE_VERSION:
        raise ValueError("unsupported store version")
    if not isinstance(store["attempts"], list):
        raise ValueError("attempts must be a list")

    seen_ids: set[str] = set()
    for rec in store["attempts"]:
        validate_attempt_shape(rec)
        aid = rec["attemptId"]
        if aid in seen_ids:
            raise ValueError("duplicate attemptId in attempts")
        seen_ids.add(aid)

    compacted = store["compacted"]
    if not isinstance(compacted, dict) or set(compacted) != COMPACTED_KEYS:
        raise ValueError("compacted must have exactly byAxis and byArchetypeChannel")

    by_axis = compacted["byAxis"]
    if not isinstance(by_axis, dict):
        raise ValueError("byAxis must be an object")
    for key, bucket in by_axis.items():
        if not isinstance(key, str) or key.count(":") != 1:
            raise ValueError("byAxis key has the wrong format")
        content, channel = key.split(":", 1)
        if content not in CONTENTS or channel not in skill_channels.CHANNELS:
            raise ValueError("byAxis key has unknown content or skillChannel")
        _validate_bucket(bucket, is_archetype=False)

    by_arch = compacted["byArchetypeChannel"]
    if not isinstance(by_arch, dict):
        raise ValueError("byArchetypeChannel must be an object")
    for key, bucket in by_arch.items():
        if not isinstance(key, str) or key.count(":") != 1:
            raise ValueError("byArchetypeChannel key has the wrong format")
        arch_key, channel = key.split(":", 1)
        if not _is_slug(arch_key) or channel not in skill_channels.CHANNELS:
            raise ValueError("byArchetypeChannel key has invalid archetypeKey or skillChannel")
        _validate_bucket(bucket, is_archetype=True)


def validate_attempt_against_vault(
    rec: dict[str, Any],
    *,
    archetypes_by_key: dict[str, dict[str, Any]],
    known_formats: dict[str, dict[str, str]],
) -> None:
    """Write-time validation against active vault archetypes and known format contracts."""
    validate_attempt_shape(rec)
    skill_channels.require_selectable_channel(rec["skillChannel"], known_formats)

    arch = archetypes_by_key.get(rec["archetypeKey"])
    if not isinstance(arch, dict):
        raise ValueError("unknown archetypeKey")
    if arch.get("status") == "retired":
        raise ValueError("retired archetypeKey cannot receive new attempts")
    if rec["unitCode"] != arch.get("unitCode"):
        raise ValueError("unitCode does not match archetype")

    bindings = {
        (fmt.get("formatId"), fmt.get("role"), fmt.get("content"))
        for fmt in arch.get("formats", [])
        if isinstance(fmt, dict)
    }
    if (rec["formatId"], rec["role"], rec["content"]) not in bindings:
        raise ValueError("formatId, role and content are not bound on this archetype")

    fmt_contract = known_formats.get(rec["formatId"])
    if not isinstance(fmt_contract, dict):
        raise ValueError("formatId is missing from known_formats")
    if fmt_contract.get("skillChannel") != rec["skillChannel"]:
        raise ValueError("skillChannel does not match format contract")

    if "trapTag" in rec:
        traps = {ep.get("trapTag") for ep in arch.get("errorPatterns", []) if isinstance(ep, dict)}
        if rec["trapTag"] not in traps:
            raise ValueError("trapTag is not registered in archetype errorPatterns")


# --- Temp sweep & file I/O --------------------------------------------------------------------------------------------
def sweep_stale_temps(
    directory: Path | None = None,
    *,
    min_age_seconds: float = 60.0,
    now: float | None = None,
) -> int:
    """Delete stale regular non-symlink ``tmp*`` files in ``_english/`` without logging names."""
    if isinstance(min_age_seconds, bool) or not isinstance(min_age_seconds, (int, float)):
        raise ValueError("min_age_seconds must be a non-negative finite number")
    min_age = float(min_age_seconds)
    if not math.isfinite(min_age) or min_age < 0:
        raise ValueError("min_age_seconds must be a non-negative finite number")

    if now is not None:
        if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(float(now)):
            raise ValueError("now must be a finite number")
        current = float(now)
    else:
        current = time.time()

    target = _assert_english_dir_path(ws.english_dir() if directory is None else Path(directory))
    if not target.exists():
        return 0

    removed = 0
    with os.scandir(target) as entries:
        for entry in entries:
            if not entry.name.startswith("tmp"):
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if (current - st.st_mtime) > min_age:
                try:
                    os.unlink(entry.path)
                    removed += 1
                except FileNotFoundError:
                    continue
    return removed


def _serialize_store(store: dict[str, Any]) -> str:
    payload = json.dumps(store, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if len(payload.encode("utf-8")) > MAX_STORE_BYTES:
        raise ValueError(_OVERSIZED)
    return payload


def load_store(path: Path | None = None) -> dict[str, Any]:
    """Return an empty store if missing; reject oversized, corrupt, or invalid-shape files without modifying disk."""
    resolved = _assert_in_english_dir(store_path() if path is None else Path(path))
    if not resolved.exists():
        return new_store()
    try:
        if resolved.stat(follow_symlinks=False).st_size > MAX_STORE_BYTES:
            raise ValueError(_OVERSIZED)
        with resolved.open("rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raise ValueError(_BAD_PATH)
            raw = fh.read(MAX_STORE_BYTES + 1)
    except OSError:
        raise ValueError(_CORRUPT) from None
    if len(raw) > MAX_STORE_BYTES:
        raise ValueError(_OVERSIZED)
    try:
        store = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, ValueError):
        raise ValueError(_CORRUPT) from None
    try:
        validate_store(store)
    except ValueError:
        raise ValueError(_CORRUPT) from None
    return store


def save_store(store: dict[str, Any], path: Path | None = None) -> Path:
    """Validate store shape and write atomically under the English lock."""
    resolved = _assert_in_english_dir(store_path() if path is None else Path(path))
    validate_store(store)
    payload = _serialize_store(store)
    with progress_files.locked():
        progress_files.atomic_write(resolved, payload)
    return resolved


# --- Folding, compaction, idempotency & summary -----------------------------------------------------------------------
def _fold_attempt(by_axis: dict[str, dict[str, int]], by_arch: dict[str, dict[str, Any]], rec: dict[str, Any]) -> None:
    axis_key = f"{rec['content']}:{rec['skillChannel']}"
    arch_key = f"{rec['archetypeKey']}:{rec['skillChannel']}"
    axis_bucket = by_axis.setdefault(axis_key, _new_axis_bucket())
    arch_bucket = by_arch.setdefault(arch_key, _new_archetype_bucket())

    outcome = rec["outcome"]
    if outcome == "correct":
        axis_bucket["gradedTotal"] += 1
        axis_bucket["gradedCorrect"] += 1
        arch_bucket["gradedTotal"] += 1
        arch_bucket["gradedCorrect"] += 1
    elif outcome == "incorrect":
        axis_bucket["gradedTotal"] += 1
        arch_bucket["gradedTotal"] += 1
        if "trapTag" in rec:
            tag = rec["trapTag"]
            traps = arch_bucket["trapCounts"]
            traps[tag] = traps.get(tag, 0) + 1
    elif outcome == "form_checked":
        passed = all(rec["checks"].values())
        axis_bucket["formChecked"] += 1
        arch_bucket["formChecked"] += 1
        if passed:
            axis_bucket["formPassed"] += 1
            arch_bucket["formPassed"] += 1
    elif outcome == "self_checked":
        axis_bucket["selfChecked"] += 1
        arch_bucket["selfChecked"] += 1


def compact_store(
    store: dict[str, Any],
    *,
    today: str,
    keep_days: int = COMPACT_AFTER_DAYS,
    max_recent: int = MAX_RECENT_ATTEMPTS,
) -> int:
    """Fold aged attempts and excess oldest attempts into ``compacted``; preserve recent attempts and IDs."""
    today_date = _parse_iso_date(today, "today")
    if not _is_nonneg_int(keep_days):
        raise ValueError("keep_days must be a non-negative integer")
    if not _is_nonneg_int(max_recent):
        raise ValueError("max_recent must be a non-negative integer")
    validate_store(store)

    cutoff = (today_date - timedelta(days=keep_days)).isoformat()
    to_compact: list[dict[str, Any]] = []
    in_window: list[dict[str, Any]] = []
    for rec in store["attempts"]:
        if rec["date"] < cutoff:
            to_compact.append(rec)
        else:
            in_window.append(rec)

    if len(in_window) > max_recent:
        excess = len(in_window) - max_recent
        oldest_indices = set(sorted(range(len(in_window)), key=lambda i: (in_window[i]["date"], i))[:excess])
        recent: list[dict[str, Any]] = []
        for idx, rec in enumerate(in_window):
            if idx in oldest_indices:
                to_compact.append(rec)
            else:
                recent.append(rec)
    else:
        recent = in_window

    if not to_compact:
        return 0

    by_axis = store["compacted"]["byAxis"]
    by_arch = store["compacted"]["byArchetypeChannel"]
    for rec in to_compact:
        _fold_attempt(by_axis, by_arch, rec)
    store["attempts"] = recent
    return len(to_compact)


def record_attempt(
    store: dict[str, Any],
    attempt: dict[str, Any],
    *,
    archetypes_by_key: dict[str, dict[str, Any]] | None = None,
    known_formats: dict[str, dict[str, str]] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Idempotently record one attempt keyed by deterministic ``attemptId`` from ``(sessionId, itemId)``."""
    if not isinstance(store, dict) or not isinstance(store.get("attempts"), list):
        raise ValueError("store must have an attempts list")
    if not isinstance(attempt, dict):
        raise ValueError("attempt must be an object")
    if (archetypes_by_key is None) != (known_formats is None):
        raise ValueError("archetypes_by_key and known_formats must be provided together")

    expected_id = make_attempt_id(attempt.get("sessionId"), attempt.get("itemId"))
    if "attemptId" in attempt:
        if not _is_id("attemptId", attempt["attemptId"]) or attempt["attemptId"] != expected_id:
            raise ValueError("attemptId does not match sessionId and itemId")

    for existing in store["attempts"]:
        if isinstance(existing, dict) and existing.get("attemptId") == expected_id:
            return copy.deepcopy(existing), False

    rec = copy.deepcopy(attempt)
    rec["attemptId"] = expected_id
    validate_attempt_shape(rec)
    if archetypes_by_key is not None and known_formats is not None:
        validate_attempt_against_vault(rec, archetypes_by_key=archetypes_by_key, known_formats=known_formats)
    store["attempts"].append(rec)
    return copy.deepcopy(rec), True


def save_attempt(
    attempt: dict[str, Any],
    *,
    path: Path | None = None,
    today: str | None = None,
    archetypes_by_key: dict[str, dict[str, Any]] | None = None,
    known_formats: dict[str, dict[str, str]] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Locked read-modify-write: sweep stale temps, load, record idempotently, compact, validate, atomic write."""
    resolved = _assert_in_english_dir(store_path() if path is None else Path(path))
    if today is not None:
        _parse_iso_date(today, "today")
    if (archetypes_by_key is None) != (known_formats is None):
        raise ValueError("archetypes_by_key and known_formats must be provided together")

    with progress_files.locked():
        sweep_stale_temps(resolved.parent)
        store = load_store(resolved)
        stored, created = record_attempt(
            store,
            attempt,
            archetypes_by_key=archetypes_by_key,
            known_formats=known_formats,
        )
        if not created:
            return stored, False
        compact_store(store, today=today or stored["date"])
        validate_store(store)
        payload = _serialize_store(store)
        progress_files.atomic_write(resolved, payload)
        return stored, True


def _bucket_attempt_total(bucket: dict[str, Any]) -> int:
    return bucket["gradedTotal"] + bucket["formChecked"] + bucket["selfChecked"]


def summarize(store: dict[str, Any]) -> dict[str, Any]:
    """Return counts-only summary combining compacted buckets and recent attempts (zero IDs, zero text)."""
    validate_store(store)
    by_axis: dict[str, dict[str, int]] = copy.deepcopy(store["compacted"]["byAxis"])
    by_arch: dict[str, dict[str, Any]] = copy.deepcopy(store["compacted"]["byArchetypeChannel"])

    axis_compacted = sum(_bucket_attempt_total(bucket) for bucket in by_axis.values())
    arch_compacted = sum(_bucket_attempt_total(bucket) for bucket in by_arch.values())
    compacted_attempts = axis_compacted if axis_compacted else arch_compacted

    for rec in store["attempts"]:
        _fold_attempt(by_axis, by_arch, rec)

    recent_attempts = len(store["attempts"])
    sorted_arch: dict[str, dict[str, Any]] = {}
    for key in sorted(by_arch):
        bucket = by_arch[key]
        sorted_arch[key] = {
            **{k: bucket[k] for k in sorted(AXIS_BUCKET_KEYS)},
            "trapCounts": {tag: bucket["trapCounts"][tag] for tag in sorted(bucket["trapCounts"])},
        }
    return {
        "totalAttempts": compacted_attempts + recent_attempts,
        "recentAttempts": recent_attempts,
        "compactedAttempts": compacted_attempts,
        "byAxis": {key: dict(sorted(by_axis[key].items())) for key in sorted(by_axis)},
        "byArchetypeChannel": sorted_arch,
    }


# --- CLI (counts only) ------------------------------------------------------------------------------------------------
def _format_summary_text(report: dict[str, Any]) -> str:
    lines = [
        f"Total attempts: {report['totalAttempts']} "
        f"(recent: {report['recentAttempts']}, compacted: {report['compactedAttempts']})"
    ]
    lines.append("By content x skillChannel:")
    if not report["byAxis"]:
        lines.append("  (none)")
    else:
        for key, b in report["byAxis"].items():
            lines.append(
                f"  {key}: graded {b['gradedCorrect']}/{b['gradedTotal']}, "
                f"form {b['formPassed']}/{b['formChecked']}, self {b['selfChecked']}"
            )
    lines.append("By archetypeKey x skillChannel:")
    if not report["byArchetypeChannel"]:
        lines.append("  (none)")
    else:
        for key, b in report["byArchetypeChannel"].items():
            traps = ", ".join(f"{t}={c}" for t, c in b["trapCounts"].items()) or "none"
            lines.append(
                f"  {key}: graded {b['gradedCorrect']}/{b['gradedTotal']}, "
                f"form {b['formPassed']}/{b['formChecked']}, self {b['selfChecked']}, traps: {traps}"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="english_engine.unified_results",
        description="Unified English practice results summary (counts only, no text).",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    summary_parser = sub.add_parser("summary", help="print counts-only unified practice results summary")
    summary_parser.add_argument("--json", action="store_true", help="output summary as JSON")
    args = parser.parse_args(argv)

    if args.cmd == "summary":
        try:
            store = load_store()
            report = summarize(store)
        except ValueError as err:
            print(f"error: {err}")
            return 2
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print(_format_summary_text(report))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
