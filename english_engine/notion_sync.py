"""Isolated, opt-in English practice projection sync for Notion.

This module is deliberately separate from the Math/PRG drill sync.  The only
local data it reads are the three text-free English projection stores and the
read-only curriculum entries in ``id_map.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from contextlib import nullcontext
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from english_engine.notion_projection import (
    evaluate_english_unit_mastery,
    load_projection_stores,
    project_drill_rows,
    project_unit_properties,
    validate_drill_db_schema,
    validate_projection_payload,
    validate_unit_properties_payload,
    validate_units_db_schema,
)
from english_engine.progress_files import atomic_write, contained_file
from notion_sync.client import (
    load_env,
    notion_request,
    reconciling,
    remaining_sync_seconds,
    require_token,
    sync_deadline,
)
from notion_sync.id_map import DRILLS_DB, UNITS_DB
from progress_store import pilot_mode, progress_root

CHECKPOINT_VERSION = 1
CHECKPOINT_LIMIT = 256 * 1024
_DRILL_ID = re.compile(r"^ENG-PRAC-(?:REVIEW-|ENG-T\d{2}-C\d{2}-U\d{2}-)[A-Z]+$")
_NOTION_UUID = re.compile(
    r"^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32})$",
    re.IGNORECASE,
)
_HASH = re.compile(r"^[0-9a-f]{64}$")
UNIT_SCHEDULE_VERSION = 1
UNIT_SCHEDULE_LIMIT = 256 * 1024
_UNIT_CODE = re.compile(r"^ENG-T\d{2}-C\d{2}-U\d{2}$")


def _is_valid_page_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_NOTION_UUID.fullmatch(value))


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CHECKPOINT_FIELDS = {"pageId", "payloadHash", "lastAttemptDate", "syncedAt", "schemaVersion"}


def _checkpoint_path() -> Path:
    return contained_file(Path(progress_root()) / "_english" / "notion_sync_checkpoint.json")


def _lock():
    """Use the English store lock name without sharing the vocabulary lock."""
    path = contained_file(Path(progress_root()) / "_english" / ".notion_sync.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    import fcntl

    class _Lock:
        def __enter__(self):
            self.handle = path.open("a")
            fcntl.flock(self.handle, fcntl.LOCK_EX)
            return self

        def __exit__(self, *_):
            self.handle.close()

    return _Lock()


def _reject_symlink(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("English sync checkpoint must not be a symlink")


def _validate_checkpoint(data: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(data, dict) or set(data) != {"version", "rows"} or data["version"] != CHECKPOINT_VERSION:
        raise ValueError("English sync checkpoint shape is invalid")
    rows = data["rows"]
    if not isinstance(rows, dict):
        raise ValueError("English sync checkpoint rows are invalid")
    for drill_id, entry in rows.items():
        if not isinstance(drill_id, str) or not _DRILL_ID.fullmatch(drill_id):
            raise ValueError("English sync checkpoint drill ID is invalid")
        if not isinstance(entry, dict) or set(entry) != _CHECKPOINT_FIELDS:
            raise ValueError("English sync checkpoint entry is invalid")
        if not _is_valid_page_id(entry["pageId"]):
            raise ValueError("English sync checkpoint page ID is invalid")
        if not isinstance(entry["payloadHash"], str) or not _HASH.fullmatch(entry["payloadHash"]):
            raise ValueError("English sync checkpoint payload hash is invalid")
        last = entry["lastAttemptDate"]
        if last is not None and (not isinstance(last, str) or not _ISO_DATE.fullmatch(last)):
            raise ValueError("English sync checkpoint attempt date is invalid")
        if last is not None:
            try:
                date.fromisoformat(last)
            except ValueError as exc:
                raise ValueError("English sync checkpoint attempt date is invalid") from exc
        if not isinstance(entry["syncedAt"], str) or not entry["syncedAt"]:
            raise ValueError("English sync checkpoint timestamp is invalid")
        try:
            datetime.fromisoformat(entry["syncedAt"].replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("English sync checkpoint timestamp is invalid") from exc
        if entry["schemaVersion"] != CHECKPOINT_VERSION:
            raise ValueError("English sync checkpoint version is invalid")
    return rows


def _load_checkpoint() -> dict[str, dict[str, Any]]:
    path = _checkpoint_path()
    _reject_symlink(path)
    if not path.exists():
        return {}
    if not path.is_file() or path.stat().st_size > CHECKPOINT_LIMIT:
        raise ValueError("English sync checkpoint is corrupt or oversized")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("English sync checkpoint is corrupt") from exc
    return _validate_checkpoint(data)


def _save_checkpoint(rows: dict[str, dict[str, Any]]) -> None:
    data = {"version": CHECKPOINT_VERSION, "rows": rows}
    _validate_checkpoint(data)
    text = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if len(text.encode("utf-8")) > CHECKPOINT_LIMIT:
        raise ValueError("English sync checkpoint is oversized")
    path = _checkpoint_path()
    _reject_symlink(path)
    atomic_write(path, text + "\n")


def _unit_schedule_path() -> Path:
    return contained_file(Path(progress_root()) / "_english" / "unit_review_schedule.json")


def _load_unit_schedule_raw() -> dict[str, dict[str, Any]]:
    path = _unit_schedule_path()
    if path.is_symlink():
        raise ValueError("English unit schedule must not be a symlink")
    if not path.exists():
        return {}
    if not path.is_file() or path.stat().st_size > UNIT_SCHEDULE_LIMIT:
        raise ValueError("English unit schedule is corrupt or oversized")
    try:
        data = _validate_unit_schedule(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("English unit schedule is corrupt") from exc
    return dict(data["units"])


def _validate_unit_schedule(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or set(data) != {"version", "units"} or data["version"] != UNIT_SCHEDULE_VERSION:
        raise ValueError("English unit schedule shape is invalid")
    units = data["units"]
    if not isinstance(units, dict):
        raise ValueError("English unit schedule units are invalid")
    fields = {"mastery", "lastReviewed", "nextReview", "gradedCount", "dueEntries", "updatedAt"}
    for code, entry in units.items():
        if (
            not isinstance(code, str)
            or not _UNIT_CODE.fullmatch(code)
            or not isinstance(entry, dict)
            or set(entry) != fields
        ):
            raise ValueError("English unit schedule entry is invalid")
        if (entry["mastery"] is not None and (type(entry["mastery"]) is not int or not 1 <= entry["mastery"] <= 4)) or (
            type(entry["gradedCount"]) is not int or entry["gradedCount"] < 0
        ):
            raise ValueError("English unit schedule count is invalid")
        if type(entry["dueEntries"]) is not int or entry["dueEntries"] < 0:
            raise ValueError("English unit schedule count is invalid")
        for name in ("lastReviewed", "nextReview"):
            if not isinstance(entry[name], str) or not _ISO_DATE.fullmatch(entry[name]):
                raise ValueError("English unit schedule date is invalid")
            date.fromisoformat(entry[name])
        if not isinstance(entry["updatedAt"], str) or not entry["updatedAt"]:
            raise ValueError("English unit schedule timestamp is invalid")
        datetime.fromisoformat(entry["updatedAt"].replace("Z", "+00:00"))
    return data


def load_english_due_units(today: str | None = None) -> dict[str, Any]:
    day = today or date.today().isoformat()
    date.fromisoformat(day)
    raw_units = _load_unit_schedule_raw()
    units = [{"unitCode": code, **entry} for code, entry in raw_units.items() if entry["nextReview"] <= day]
    units.sort(key=lambda item: (item["nextReview"], item["unitCode"]))
    return {"today": day, "units": units}


def _save_english_due_units(entries: dict[str, dict[str, Any]]) -> None:
    merged = _load_unit_schedule_raw()
    merged.update(entries)
    data = _validate_unit_schedule({"version": UNIT_SCHEDULE_VERSION, "units": merged})
    text = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if len(text.encode("utf-8")) > UNIT_SCHEDULE_LIMIT:
        raise ValueError("English unit schedule is oversized")
    path = _unit_schedule_path()
    if path.is_symlink():
        raise ValueError("English unit schedule must not be a symlink")
    atomic_write(path, text + "\n")


def _unit_props_match(props: dict[str, Any], payload: dict[str, Any]) -> bool:
    for name, expected in payload.items():
        current = props.get(name) if isinstance(props, dict) else None
        if name == "Mastery (0-4)":
            val = current.get("number") if isinstance(current, dict) else None
            if type(val) is not int or val != expected["number"]:
                return False
        else:
            start = (
                current.get("date", {}).get("start")
                if isinstance(current, dict) and isinstance(current.get("date"), dict)
                else None
            )
            if start != expected["date"]["start"]:
                return False
    return True


def _unit_from_drill_id(drill_id: str) -> str | None:
    if not drill_id.startswith("ENG-PRAC-"):
        return None
    candidate = drill_id.removeprefix("ENG-PRAC-").rsplit("-", 1)[0]
    return candidate if _UNIT_CODE.fullmatch(candidate) else None


def _drill_id(payload: dict[str, Any]) -> str:
    return payload["Drill ID"]["rich_text"][0]["text"]["content"]


def _payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _active_page(page: Any) -> bool:
    return (
        isinstance(page, dict)
        and _is_valid_page_id(page.get("id"))
        and not page.get("archived")
        and not page.get("in_trash")
    )


def _query_page(drill_id: str, token: str) -> dict[str, Any] | None:
    payload: dict[str, Any] = {"filter": {"property": "Drill ID", "rich_text": {"equals": drill_id}}}
    active: list[dict[str, Any]] = []
    while True:
        query = notion_request("POST", f"databases/{DRILLS_DB}/query", token, payload)
        results = query.get("results") if isinstance(query, dict) else None
        if not isinstance(results, list):
            raise RuntimeError("Notion Drill ID query returned no results list")
        active.extend(page for page in results if _active_page(page))
        if not query.get("has_more"):
            break
        cursor = query.get("next_cursor")
        if not isinstance(cursor, str) or not cursor or cursor == payload.get("start_cursor"):
            raise RuntimeError("Notion Drill ID query returned an invalid page cursor")
        payload["start_cursor"] = cursor
    return sorted(active, key=lambda page: page["id"])[0] if active else None


def _is_gone_page_error(exc: BaseException) -> bool:
    msg = str(exc)
    if "HTTP 404" in msg:
        return True
    lowered = msg.lower()
    return "HTTP 400" in msg and any(tok in lowered for tok in ("archived", "in_trash", "trash"))


def _page(page_id: str, token: str) -> dict[str, Any] | None:
    try:
        page = notion_request("GET", f"pages/{page_id}", token)
    except RuntimeError as exc:
        if _is_gone_page_error(exc):
            return None
        raise
    return page if _active_page(page) else None


def _create(payload: dict[str, Any], token: str) -> dict[str, Any]:
    drill_id = _drill_id(payload)

    def reconcile() -> tuple[dict | None, dict | None]:
        existing = _query_page(drill_id, token)
        return (existing, None) if existing else (None, {"parent": {"database_id": DRILLS_DB}, "properties": payload})

    with reconciling(reconcile):
        return notion_request("POST", "pages", token, {"parent": {"database_id": DRILLS_DB}, "properties": payload})


def _row_result(payload: dict[str, Any], checkpoint: dict[str, Any], token: str) -> tuple[str, str]:
    drill_id = _drill_id(payload)
    page_id = checkpoint.get("pageId")
    page = _page(page_id, token) if _is_valid_page_id(page_id) else None
    if page is None:
        page = _query_page(drill_id, token)
    if page is not None:
        current_id = page["id"]
        try:
            updated = notion_request("PATCH", f"pages/{current_id}", token, {"properties": payload})
            if _active_page(updated):
                return "updated", current_id
        except RuntimeError as exc:
            if not _is_gone_page_error(exc):
                raise
        fallback = _query_page(drill_id, token)
        if fallback is not None and fallback["id"] != current_id:
            try:
                updated2 = notion_request("PATCH", f"pages/{fallback['id']}", token, {"properties": payload})
                if _active_page(updated2):
                    return "updated", fallback["id"]
            except RuntimeError as exc:
                if not _is_gone_page_error(exc):
                    raise
    created = _create(payload, token)
    if not isinstance(created, dict) or not _is_valid_page_id(created.get("id")):
        raise RuntimeError("Notion page creation returned no page ID")
    return "created", created["id"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sync(
    *,
    dry_run: bool | None = None,
    force: bool = False,
    schema: dict[str, Any] | None = None,
    token: str | None = None,
    deadline_s: float | None = None,
    stores: tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None = None,
    id_map: dict[str, Any] | None = None,
    unit_code: str | None = None,
    skill_channel: str | None = None,
) -> dict[str, Any]:
    """Project and optionally sync English rows, returning only opaque counts."""
    guarded = dry_run is True or (dry_run is None and os.environ.get("NOTION_DRY_RUN") == "1") or pilot_mode()
    if stores is None:
        results, sessions, _review = load_projection_stores()
    else:
        results, sessions, _review = stores
    if id_map is None:
        root = Path(__file__).resolve().parents[1]
        id_map = json.loads((root / "id_map.json").read_text(encoding="utf-8"))
    rows = project_drill_rows(results, sessions, id_map)
    if (unit_code is None) != (skill_channel is None):
        raise ValueError("unit_code and skill_channel must be provided together")
    if unit_code is not None and skill_channel is not None:
        from english_engine.notion_projection import CHANNELS, _normalize_target_unit

        normalized_unit, is_review = _normalize_target_unit(unit_code)
        if skill_channel not in CHANNELS:
            raise ValueError("skill_channel is invalid")
        target_drill_id = (
            f"ENG-PRAC-REVIEW-{skill_channel.upper()}"
            if is_review
            else f"ENG-PRAC-{normalized_unit}-{skill_channel.upper()}"
        )
        rows = [payload for payload in rows if _drill_id(payload) == target_drill_id]
    for payload in rows:
        validate_projection_payload(payload)
    if schema is not None:
        validate_drill_db_schema(schema)
    summary: dict[str, Any] = {
        "totalCount": len(rows),
        "createdCount": 0,
        "updatedCount": 0,
        "skippedCount": 0,
        "failedCount": 0,
        "failedSteps": [],
        "dryRun": guarded,
        "unitUpdatedCount": 0,
        "unitSkippedCount": 0,
        "unitFailedCount": 0,
    }
    if guarded or len(rows) == 0:
        return summary
    env = load_env()
    live_token = require_token(token or os.environ.get("NOTION_TOKEN") or env.get("NOTION_TOKEN"))
    with sync_deadline(deadline_s) if deadline_s is not None else nullcontext():
        db_schema = notion_request("GET", f"databases/{DRILLS_DB}", live_token)
        validate_drill_db_schema(db_schema)
        with _lock():
            checkpoint = _load_checkpoint()
            confirmed_units: set[str] = set()
            for payload in rows:
                drill_id = _drill_id(payload)
                remaining = remaining_sync_seconds()
                if remaining is not None and remaining <= 0:
                    summary["failedCount"] += 1
                    summary["failedSteps"].append(drill_id)
                    continue
                digest = _payload_hash(payload)
                old = checkpoint.get(drill_id, {})
                if not force and old.get("payloadHash") == digest:
                    summary["skippedCount"] += 1
                    skipped_unit = _unit_from_drill_id(drill_id)
                    if skipped_unit:
                        confirmed_units.add(skipped_unit)
                    continue
                try:
                    action, page_id = _row_result(payload, old, live_token)
                    last = payload.get("Attempt Date", {}).get("date", {}).get("start")
                    checkpoint[drill_id] = {
                        "pageId": page_id,
                        "payloadHash": digest,
                        "lastAttemptDate": last if isinstance(last, str) else None,
                        "syncedAt": _now(),
                        "schemaVersion": CHECKPOINT_VERSION,
                    }
                    _save_checkpoint(checkpoint)
                    summary[f"{action}Count"] += 1
                    synced_unit = _unit_from_drill_id(drill_id)
                    if synced_unit:
                        confirmed_units.add(synced_unit)
                except Exception:
                    summary["failedCount"] += 1
                    summary["failedSteps"].append(drill_id)
            # Unit summaries are deliberately a second phase, after all drill rows.
            from english_engine.notion_projection import _normalize_target_unit

            candidates = sorted({unit for unit in (_unit_from_drill_id(_drill_id(row)) for row in rows) if unit})
            if unit_code is not None:
                normalized, is_review = _normalize_target_unit(unit_code)
                candidates = [] if is_review else ([normalized] if _UNIT_CODE.fullmatch(normalized) else [])
            failed_units = {unit for step in summary["failedSteps"] if (unit := _unit_from_drill_id(step)) is not None}
            eligible: list[tuple[str, str]] = []
            for candidate in candidates:
                unit_entry = id_map.get(candidate) if isinstance(id_map, dict) else None
                page_id = unit_entry.get("id") if isinstance(unit_entry, dict) else None
                if candidate in failed_units or candidate not in confirmed_units or not _is_valid_page_id(page_id):
                    summary["unitSkippedCount"] += 1
                    continue
                eligible.append((candidate, page_id))

            schedule: dict[str, dict[str, Any]] = {}
            if eligible:
                remaining = remaining_sync_seconds()
                if remaining is not None and remaining <= 0:
                    summary["unitFailedCount"] += len(eligible)
                else:
                    unit_schema = notion_request("GET", f"databases/{UNITS_DB}", live_token)
                    validate_units_db_schema(unit_schema)
                    for index, (candidate, page_id) in enumerate(eligible):
                        remaining = remaining_sync_seconds()
                        if remaining is not None and remaining <= 0:
                            summary["unitFailedCount"] += len(eligible) - index
                            break
                        try:
                            page = _page(page_id, live_token)
                            if page is None:
                                summary["unitSkippedCount"] += 1
                                continue
                            current = page.get("properties", {}).get("Mastery (0-4)", {}).get("number")
                            evaluated = evaluate_english_unit_mastery(results, sessions, _review, candidate, current)
                            payload = project_unit_properties(results, sessions, _review, candidate, current)
                            validate_unit_properties_payload(payload)
                            if not payload:
                                summary["unitSkippedCount"] += 1
                                continue
                            props = page.get("properties", {})
                            if _unit_props_match(props, payload):
                                summary["unitSkippedCount"] += 1
                            else:
                                updated = notion_request(
                                    "PATCH", f"pages/{page_id}", live_token, {"properties": payload}
                                )
                                if not _active_page(updated):
                                    raise RuntimeError("Unit page update returned an inactive page")
                                summary["unitUpdatedCount"] += 1
                            if evaluated["lastReviewed"] and evaluated["nextReview"]:
                                schedule[candidate] = {
                                    "mastery": evaluated["mastery"],
                                    "lastReviewed": evaluated["lastReviewed"],
                                    "nextReview": evaluated["nextReview"],
                                    "gradedCount": evaluated["gradedCount"],
                                    "dueEntries": evaluated["dueEntries"],
                                    "updatedAt": _now(),
                                }
                        except Exception:
                            summary["unitFailedCount"] += 1
            if schedule:
                _save_english_due_units(schedule)
    return summary


sync_notion = sync
run_sync = sync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync English practice projections to Notion")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--unit")
    parser.add_argument("--channel")
    parser.add_argument("--due-units", action="store_true")
    args = parser.parse_args(argv)
    if args.due_units:
        try:
            result = load_english_due_units()
        except ValueError:
            result = {"error": "corrupt_store"}
            if args.as_json:
                print(json.dumps(result, sort_keys=True))
            else:
                print("corrupt_store", file=sys.stderr)
            return 2
        print(json.dumps(result, sort_keys=True) if args.as_json else " ".join(f"{k}={v}" for k, v in result.items()))
        return 0
    if (args.unit is None) != (args.channel is None):
        if args.as_json:
            print(json.dumps({"error": "bad_request"}, sort_keys=True))
        else:
            print("bad_request", file=sys.stderr)
        return 2
    try:
        result = sync(
            dry_run=True if args.dry_run else None,
            unit_code=args.unit,
            skill_channel=args.channel,
        )
    except (ValueError, RuntimeError) as exc:
        message = str(exc).lower()
        if "notion_token" in message or "missing token" in message:
            code = "missing_token"
        elif any(term in message for term in ("schema", "property", "wrong type", "missing a fixed option")):
            code = "schema_mismatch"
        elif any(term in message for term in ("corrupt", "oversized", "symlink", "outside", "shape is invalid")):
            code = "corrupt_store"
        elif isinstance(exc, ValueError):
            code = "bad_request"
        else:
            code = "sync_failed"
        if args.as_json:
            print(json.dumps({"error": code}, sort_keys=True))
        else:
            print(code, file=sys.stderr)
        return 2
    print(
        json.dumps(result, sort_keys=True)
        if args.as_json
        else " ".join(f"{k}={v}" for k, v in result.items() if k != "failedSteps")
    )
    return 1 if (result["failedCount"] > 0 or result["unitFailedCount"] > 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
