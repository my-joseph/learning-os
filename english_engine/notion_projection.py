"""Offline, text-free projections for the planned English Notion sync.

This module deliberately has no Notion client dependency.  It turns the three
opaque English stores into the exact property payload that a later sync layer
may write, while keeping the Reading and Writing channels independent.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from english_engine import unified_results, unified_review, unified_session

CHANNELS = ("reading", "writing")
SCOPE_LEVELS = ("Unit Drill", "Topic Synthesis")
PRACTICE_STATUSES = ("Ready", "In Progress", "Graded", "Needs Retry", "Done", "Mastered")
FORBIDDEN = {
    "vocab",
    "metIn",
    "originalLine",
    "useFor",
    "answer",
    "hint",
    "prompt",
    "checks",
    "sentence",
    "wordText",
    "learnerText",
    "solution",
    "steps",
    "accepted",
    "trapTag",
    "word_stages",
    "guided-writing",
    "difficulty mode",
    "mistake categories",
    "accuracy %",
    "local file path",
}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UNIT_CODE_RE = re.compile(r"^ENG-T\d{2}-C\d{2}-U\d{2}$")
_OPAQUE = re.compile(r"^(?:a|s|i|w)_[0-9a-f]{16}$")
UNIT_PROPERTY_KEYS = frozenset({"Mastery (0-4)", "Last Reviewed", "Next Review"})


def _normalize_target_unit(unit_code: str) -> tuple[str, bool]:
    if not isinstance(unit_code, str):
        raise ValueError("unitCode is invalid")
    if unit_code in ("review", "cross-unit"):
        return "review", True
    if _UNIT_CODE_RE.fullmatch(unit_code):
        return unit_code, False
    raise ValueError("unitCode is invalid")


def _entry_id(entry: Any) -> str | None:
    if isinstance(entry, dict):
        value = entry.get("id")
        if isinstance(value, str):
            return value
    return entry if isinstance(entry, str) else None


def _relation(id_map: dict[str, Any], key: str) -> dict[str, Any] | None:
    value = _entry_id(id_map.get(key))
    return {"relation": [{"id": value}]} if value else None


def _topic_for(unit_code: str, id_map: dict[str, Any]) -> str | None:
    if unit_code.startswith("ENG-T"):
        return unit_code.split("-C", 1)[0]
    candidates = sorted(k for k in id_map if re.fullmatch(r"ENG-T\d{2}", k))
    return candidates[0] if len(candidates) == 1 else None


def _unit_relations(unit_code: str, id_map: dict[str, Any], review: bool) -> dict[str, dict[str, Any]]:
    keys = {"Topics": _topic_for(unit_code, id_map)}
    if not review and re.fullmatch(r"ENG-T\d{2}-C\d{2}-U\d{2}", unit_code):
        keys.update({"Chapters": unit_code.rsplit("-U", 1)[0], "Units": unit_code})
    return {name: rel for name, key in keys.items() if key and (rel := _relation(id_map, key))}


def _bucket() -> dict[str, int]:
    return {"gradedCorrect": 0, "gradedTotal": 0, "formChecked": 0, "formPassed": 0, "selfChecked": 0}


def _add(bucket: dict[str, int], outcome: str, passed: bool = False) -> None:
    if outcome == "correct":
        bucket["gradedCorrect"] += 1
        bucket["gradedTotal"] += 1
    elif outcome == "incorrect":
        bucket["gradedTotal"] += 1
    elif outcome == "form_checked":
        bucket["formChecked"] += 1
        bucket["formPassed"] += int(passed)
    elif outcome == "self_checked":
        bucket["selfChecked"] += 1


def _safe_stores(results: dict[str, Any], sessions: dict[str, Any]) -> None:
    unified_results.validate_store(results)
    unified_session.validate_session_store(sessions)


def _aggregate(
    results: dict[str, Any],
    sessions: dict[str, Any],
    channel: str,
    unit_code: str | None,
) -> tuple[dict[str, int], dict[str, int], str | None, int, dict[str, int]]:
    if channel not in CHANNELS:
        raise ValueError("skillChannel must be reading or writing")
    normalized_unit: str | None = None
    target_review = False
    if unit_code is not None:
        normalized_unit, target_review = _normalize_target_unit(unit_code)
    _safe_stores(results, sessions)
    session_by_id = {s["sessionId"]: (s["unitCode"], s["skillChannel"]) for s in sessions["sessions"].values()}
    graded = _bucket()
    totals = _bucket()
    latest: str | None = None
    trap_total = 0
    content_counts = {"grammar": 0, "vocabulary": 0}
    seen: set[str] = set()
    for rec in results["attempts"]:
        if rec["attemptId"] in seen:
            raise ValueError("duplicate attemptId")
        seen.add(rec["attemptId"])
        session_unit, session_channel = session_by_id.get(rec["sessionId"], (rec["unitCode"], rec["skillChannel"]))
        is_review = session_unit in ("review", "cross-unit") or rec["unitCode"] == "cross-unit"
        if session_channel != channel:
            continue
        if normalized_unit is not None:
            if target_review:
                if not is_review:
                    continue
            elif is_review or session_unit != normalized_unit:
                continue
        _add(totals, rec["outcome"], bool(rec.get("checks") and all(rec["checks"].values())))
        content_counts[rec["content"]] += 1
        if rec["outcome"] in unified_results.GRADED_OUTCOMES:
            _add(graded, rec["outcome"])
        if rec["outcome"] == "incorrect" and "trapTag" in rec:
            trap_total += 1
        latest = max(latest, rec["date"]) if latest else rec["date"]

    # Compacted buckets are intentionally channel-wide: they carry no unit key.
    # A caller requesting one unit can use them only when that unit is the sole
    # requested projection; this preserves legacy stores without inventing unit mastery.
    if unit_code is None or target_review:
        for key, bucket in results["compacted"]["byAxis"].items():
            _content, stored_channel = key.split(":", 1)
            if stored_channel == channel:
                for name in totals:
                    totals[name] += bucket[name]
                for name in graded:
                    graded[name] += bucket[name] if name in ("gradedCorrect", "gradedTotal") else 0
                content_counts[_content] += bucket["gradedTotal"] + bucket["formChecked"] + bucket["selfChecked"]
        for key, bucket in results["compacted"]["byArchetypeChannel"].items():
            _archetype, stored_channel = key.split(":", 1)
            if stored_channel == channel:
                trap_total += sum(bucket.get("trapCounts", {}).values())
    return graded, totals, latest, trap_total, content_counts


def project_channel(
    results: dict[str, Any],
    sessions: dict[str, Any],
    *,
    unit_code: str,
    skill_channel: str,
    id_map: dict[str, Any],
) -> dict[str, Any]:
    """Build one channel's Notion property payload from pure dictionaries."""
    normalized_unit, actual_review = _normalize_target_unit(unit_code)
    graded, totals, latest, trap_total, content_counts = _aggregate(results, sessions, skill_channel, normalized_unit)
    if actual_review:
        drill_id = f"ENG-PRAC-REVIEW-{skill_channel.upper()}"
        scope = "Topic Synthesis"
        relation_unit = "review"
    else:
        drill_id = f"ENG-PRAC-{normalized_unit}-{skill_channel.upper()}"
        scope = "Unit Drill"
        relation_unit = normalized_unit
    question_count = totals["gradedTotal"] + totals["formChecked"] + totals["selfChecked"]
    summary = (
        f"grammar: {content_counts['grammar']}; vocabulary: {content_counts['vocabulary']}; "
        f"form_checked: {totals['formChecked']} (passed {totals['formPassed']}); "
        f"self_checked: {totals['selfChecked']}; opaque traps: "
        f"{trap_total}"
    )
    # Trap tags are deliberately represented only as a total, never as names.
    props: dict[str, Any] = {
        "Drill": {"title": [{"type": "text", "text": {"content": f"English Practice — {drill_id}"}}]},
        "Drill ID": {"rich_text": [{"type": "text", "text": {"content": drill_id}}]},
        "Scope Level": {"select": {"name": scope}},
        "Format": {"select": {"name": "Interactive HTML"}},
        "Practice Status": {"select": {"name": "Graded" if graded["gradedTotal"] else "Ready"}},
        "Score": {"number": graded["gradedCorrect"]},
        "Max Score": {"number": graded["gradedTotal"]},
        "Question Count": {"number": question_count},
        "Diverged Steps Summary": {"rich_text": [{"type": "text", "text": {"content": summary[:1900]}}]},
    }
    if latest:
        props["Attempt Date"] = {"date": {"start": latest}}
    props.update(_unit_relations(relation_unit, id_map, actual_review))
    validate_projection_payload(props)
    return props


def project_drill_rows(
    results: dict[str, Any], sessions: dict[str, Any], id_map: dict[str, Any]
) -> list[dict[str, Any]]:
    """Return independent Reading/Writing payloads discovered across sessions, attempts, and compacted stores."""
    _safe_stores(results, sessions)
    session_by_id = {s["sessionId"]: (s["unitCode"], s["skillChannel"]) for s in sessions["sessions"].values()}
    units: set[tuple[str, str]] = set()
    for sess in sessions["sessions"].values():
        if sess["skillChannel"] in CHANNELS:
            u = "review" if sess["unitCode"] in ("review", "cross-unit") else sess["unitCode"]
            units.add((u, sess["skillChannel"]))
    for rec in results["attempts"]:
        session_unit, session_channel = session_by_id.get(rec["sessionId"], (rec["unitCode"], rec["skillChannel"]))
        if session_channel in CHANNELS:
            u = (
                "review"
                if (session_unit in ("review", "cross-unit") or rec["unitCode"] == "cross-unit")
                else session_unit
            )
            units.add((u, session_channel))
    for key, bucket in results["compacted"]["byAxis"].items():
        _content, channel = key.split(":", 1)
        if channel in CHANNELS and (bucket["gradedTotal"] + bucket["formChecked"] + bucket["selfChecked"]) > 0:
            units.add(("review", channel))
    for key, bucket in results["compacted"]["byArchetypeChannel"].items():
        _archetype, channel = key.split(":", 1)
        if channel in CHANNELS and (
            bucket["gradedTotal"] + bucket["formChecked"] + bucket["selfChecked"] > 0 or bool(bucket.get("trapCounts"))
        ):
            units.add(("review", channel))
    return [project_channel(results, sessions, unit_code=u, skill_channel=c, id_map=id_map) for u, c in sorted(units)]


def validate_drill_db_schema(schema: dict[str, Any]) -> None:
    """Validate a Notion database/data-source property schema without network access."""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(properties, dict):
        raise ValueError("schema must contain properties")
    expected = {
        "Drill": "title",
        "Drill ID": "rich_text",
        "Scope Level": "select",
        "Format": "select",
        "Practice Status": "select",
        "Score": "number",
        "Max Score": "number",
        "Question Count": "number",
        "Diverged Steps Summary": "rich_text",
        "Attempt Date": "date",
        "Topics": "relation",
        "Chapters": "relation",
        "Units": "relation",
    }
    options = {
        "Scope Level": set(SCOPE_LEVELS),
        "Format": {"Interactive HTML"},
        "Practice Status": set(PRACTICE_STATUSES),
    }
    for name, typ in expected.items():
        prop = properties.get(name)
        if not isinstance(prop, dict) or prop.get("type") != typ:
            raise ValueError(f"property {name} has wrong type")
        if typ == "select":
            existing = {o.get("name") for o in prop.get("select", {}).get("options", []) if isinstance(o, dict)}
            if not options[name] <= existing:
                raise ValueError(f"property {name} is missing a fixed option")


def validate_projection_payload(payload: dict[str, Any]) -> None:
    """Reject any property or nested value that could carry private drill content."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    allowed = {
        "Drill",
        "Drill ID",
        "Scope Level",
        "Format",
        "Practice Status",
        "Score",
        "Max Score",
        "Question Count",
        "Diverged Steps Summary",
        "Attempt Date",
        "Topics",
        "Chapters",
        "Units",
    }
    if set(payload) - allowed or any(
        k in payload for k in ("Accuracy %", "Difficulty Mode", "Mistake Categories", "Local File Path")
    ):
        raise ValueError("payload contains a forbidden property")
    property_shapes = {
        "Drill": "title",
        "Drill ID": "rich_text",
        "Diverged Steps Summary": "rich_text",
        "Scope Level": "select",
        "Format": "select",
        "Practice Status": "select",
        "Score": "number",
        "Max Score": "number",
        "Question Count": "number",
        "Attempt Date": "date",
        "Topics": "relation",
        "Chapters": "relation",
        "Units": "relation",
    }
    for name, kind in property_shapes.items():
        if name not in payload:
            continue
        prop = payload[name]
        if not isinstance(prop, dict) or set(prop) != {kind}:
            raise ValueError("payload property shape is invalid")
        value = prop[kind]
        if kind == "relation" and (
            not isinstance(value, list)
            or any(not isinstance(row, dict) or set(row) != {"id"} or not isinstance(row["id"], str) for row in value)
        ):
            raise ValueError("payload relation is invalid")
        if kind in {"title", "rich_text"} and (
            not isinstance(value, list)
            or any(
                not isinstance(row, dict)
                or set(row) != {"type", "text"}
                or row["type"] != "text"
                or not isinstance(row["text"], dict)
                or set(row["text"]) != {"content"}
                or not isinstance(row["text"]["content"], str)
                for row in value
            )
        ):
            raise ValueError("payload text property is invalid")

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                lowered = str(key).lower()
                if (
                    lowered in {f.lower() for f in FORBIDDEN}
                    or lowered.startswith("traptag")
                    or lowered == "multi_select"
                ):
                    raise ValueError("payload contains forbidden content")
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(payload)
    for name, allowed_options in (
        ("Scope Level", SCOPE_LEVELS),
        ("Format", ("Interactive HTML",)),
        ("Practice Status", PRACTICE_STATUSES),
    ):
        if name in payload:
            selected = payload[name].get("select", {}).get("name") if isinstance(payload[name], dict) else None
            if selected not in allowed_options:
                raise ValueError("payload contains a disallowed select option")
    if "Attempt Date" in payload:
        start = payload["Attempt Date"].get("date", {}).get("start")
        if not isinstance(start, str) or not _DATE.fullmatch(start):
            raise ValueError("payload date is invalid")
        try:
            date.fromisoformat(start)
        except ValueError:
            raise ValueError("payload date is invalid") from None


def _unit_attempts(results: dict[str, Any], sessions: dict[str, Any], unit_code: str) -> list[dict[str, Any]]:
    """Return only attempts unambiguously belonging to one normal ENG unit."""
    if not _UNIT_CODE_RE.fullmatch(unit_code):
        raise ValueError("unitCode is invalid")
    _safe_stores(results, sessions)
    session_by_id = {
        session["sessionId"]: (session["unitCode"], session["skillChannel"])
        for session in sessions["sessions"].values()
    }
    out: list[dict[str, Any]] = []
    for attempt in results["attempts"]:
        session_unit, _channel = session_by_id.get(attempt["sessionId"], (attempt["unitCode"], attempt["skillChannel"]))
        if (
            session_unit == unit_code
            and attempt["unitCode"] == unit_code
            and attempt["outcome"] in unified_results.OUTCOMES
        ):
            out.append(attempt)
    return out


def validate_units_db_schema(schema: dict[str, Any]) -> None:
    """Require the three existing, typed Unit summary properties."""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(properties, dict):
        raise ValueError("UNITS_DB schema must contain properties")
    expected = {"Mastery (0-4)": "number", "Last Reviewed": "date", "Next Review": "date"}
    for name, kind in expected.items():
        prop = properties.get(name)
        if not isinstance(prop, dict) or prop.get("type") != kind:
            raise ValueError(f"UNITS_DB property {name} has wrong type")


def validate_unit_properties_payload(payload: dict[str, Any]) -> None:
    """Reject every Unit payload field except the three summary properties."""
    if not isinstance(payload, dict) or set(payload) - UNIT_PROPERTY_KEYS:
        raise ValueError("Unit payload contains a forbidden property")
    shapes = {"Mastery (0-4)": "number", "Last Reviewed": "date", "Next Review": "date"}
    for name, kind in shapes.items():
        if name not in payload:
            continue
        prop = payload[name]
        if not isinstance(prop, dict) or set(prop) != {kind}:
            raise ValueError("Unit payload property shape is invalid")
        value = prop[kind]
        if kind == "number" and (type(value) is not int or not 0 <= value <= 4):
            raise ValueError("Unit mastery is invalid")
        if kind == "date":
            start = value.get("start") if isinstance(value, dict) else None
            if not isinstance(start, str) or not _DATE.fullmatch(start):
                raise ValueError("Unit date is invalid")
            try:
                date.fromisoformat(start)
            except ValueError:
                raise ValueError("Unit date is invalid") from None


def evaluate_english_unit_mastery(
    results: dict[str, Any],
    sessions: dict[str, Any],
    review: dict[str, Any],
    unit_code: str,
    current_mastery: int | None = None,
) -> dict[str, Any]:
    """Calculate conservative, text-free Unit properties for a normal ENG unit."""
    attempts = _unit_attempts(results, sessions, unit_code)
    unified_review.validate_store(review)
    graded = [attempt for attempt in attempts if attempt["outcome"] in unified_results.GRADED_OUTCOMES]
    graded_count = len(graded)
    accuracy = sum(attempt["outcome"] == "correct" for attempt in graded) / graded_count if graded_count else None
    entries = [entry for entry in review.get("entries", []) if entry.get("unitCode") == unit_code]
    mastery: int | None
    if current_mastery == 4:
        mastery = 4
    elif not graded_count:
        mastery = None
    elif accuracy is not None and accuracy < 0.50:
        mastery = 1
    elif (
        accuracy is not None
        and accuracy >= 0.80
        and graded_count >= 6
        and not any(entry.get("stage", 99) <= 2 for entry in entries)
    ):
        mastery = 3
    else:
        mastery = 2
    last_reviewed = max((attempt["date"] for attempt in attempts), default=None)
    next_review = None
    if last_reviewed:
        due_dates = [entry.get("dueDate") for entry in entries if _DATE.fullmatch(str(entry.get("dueDate", "")))]
        if due_dates:
            next_review = min(due_dates)
        else:
            stage = 1 if mastery is None or mastery <= 1 else 2 if mastery == 2 else 3
            next_review = (
                date.fromisoformat(last_reviewed) + timedelta(days=unified_review.REVIEW_INTERVALS[stage])
            ).isoformat()
    return {
        "mastery": mastery,
        "lastReviewed": last_reviewed,
        "nextReview": next_review,
        "gradedCount": graded_count,
        "dueEntries": len(entries),
    }


def project_unit_properties(
    results: dict[str, Any],
    sessions: dict[str, Any],
    review: dict[str, Any],
    unit_code: str,
    current_mastery: int | None = None,
) -> dict[str, Any]:
    """Build the properties-only PATCH payload, omitting unproven mastery."""
    evaluated = evaluate_english_unit_mastery(results, sessions, review, unit_code, current_mastery)
    payload: dict[str, Any] = {}
    if evaluated["mastery"] is not None and evaluated["mastery"] != 4:
        payload["Mastery (0-4)"] = {"number": evaluated["mastery"]}
    if evaluated["lastReviewed"]:
        payload["Last Reviewed"] = {"date": {"start": evaluated["lastReviewed"]}}
    if evaluated["nextReview"]:
        payload["Next Review"] = {"date": {"start": evaluated["nextReview"]}}
    validate_unit_properties_payload(payload)
    return payload


def load_projection_stores() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Load only the three text-free stores through their existing safe loaders."""
    return unified_results.load_store(), unified_session.load_session_store(), unified_review.load_store()


project = project_channel
build_projection = project_channel
