from __future__ import annotations

import copy

import pytest

from english_engine import notion_projection as projection
from english_engine import unified_results


def _stores(*, review: bool = False, self_only: bool = False):
    session_id = "s_1111111111111111"
    item_id = "i_2222222222222222"
    unit = "review" if review else "ENG-T01-C01-U04"
    channel = "reading"
    sessions = {
        "version": 1,
        "sessions": {
            f"{unit}:{channel}": {
                "sessionId": session_id,
                "unitCode": unit,
                "skillChannel": channel,
                "date": "2026-12-14",
                "seed": "seed",
                "itemIds": [item_id],
                "cursor": 0,
                "answered": {},
            }
        },
        "recentItemIds": [],
    }
    outcome = "self_checked" if self_only else "correct"
    attempt = {
        "attemptId": unified_results.make_attempt_id(session_id, item_id),
        "sessionId": session_id,
        "itemId": item_id,
        "date": "2026-12-14",
        "unitCode": "ENG-T01-C01-U04",
        "archetypeKey": "a1",
        "formatId": "f1",
        "content": "grammar",
        "skillChannel": channel,
        "role": "recognise",
        "outcome": outcome,
    }
    return {"version": 1, "attempts": [attempt], "compacted": {"byAxis": {}, "byArchetypeChannel": {}}}, sessions


def _ids():
    return {
        "ENG-T01": {"id": "topic"},
        "ENG-T01-C01": {"id": "chapter"},
        "ENG-T01-C01-U04": {"id": "unit"},
    }


def test_legacy_compacted_and_recent_attempts_are_projected_without_text():
    results, sessions = _stores(review=True)
    results["attempts"][0]["outcome"] = "incorrect"
    results["attempts"][0]["trapTag"] = "tense"
    results["compacted"] = {
        "byAxis": {
            "vocabulary:reading": {
                "gradedCorrect": 1,
                "gradedTotal": 2,
                "formChecked": 1,
                "formPassed": 1,
                "selfChecked": 1,
            }
        },
        "byArchetypeChannel": {
            "a1:reading": {
                "gradedCorrect": 1,
                "gradedTotal": 2,
                "formChecked": 1,
                "formPassed": 1,
                "selfChecked": 1,
                "trapCounts": {"tense": 2},
            }
        },
    }
    payload = projection.project_channel(results, sessions, unit_code="review", skill_channel="reading", id_map=_ids())
    assert payload["Drill ID"]["rich_text"][0]["text"]["content"] == "ENG-PRAC-REVIEW-READING"
    assert payload["Score"]["number"] == 1
    assert payload["Max Score"]["number"] == 3
    assert payload["Question Count"]["number"] == 5
    assert "Topics" in payload and "Chapters" not in payload and "Units" not in payload
    assert "tense" not in str(payload)


def test_combined_reading_and_writing_are_independent():
    results, sessions = _stores()
    writing = copy.deepcopy(sessions["sessions"]["ENG-T01-C01-U04:reading"])
    writing["sessionId"] = "s_3333333333333333"
    writing["skillChannel"] = "writing"
    sessions["sessions"]["ENG-T01-C01-U04:writing"] = writing
    item = "i_4444444444444444"
    results["attempts"].append(
        {
            **results["attempts"][0],
            "attemptId": unified_results.make_attempt_id(writing["sessionId"], item),
            "sessionId": writing["sessionId"],
            "itemId": item,
            "skillChannel": "writing",
            "outcome": "incorrect",
        }
    )
    rows = projection.project_drill_rows(results, sessions, _ids())
    assert len(rows) == 2
    by_id = {row["Drill ID"]["rich_text"][0]["text"]["content"]: row for row in rows}
    assert by_id["ENG-PRAC-ENG-T01-C01-U04-READING"]["Score"]["number"] == 1
    assert by_id["ENG-PRAC-ENG-T01-C01-U04-WRITING"]["Score"]["number"] == 0


def test_self_checked_only_is_not_graded():
    results, sessions = _stores(self_only=True)
    payload = projection.project_channel(
        results, sessions, unit_code="ENG-T01-C01-U04", skill_channel="reading", id_map=_ids()
    )
    assert payload["Score"]["number"] == payload["Max Score"]["number"] == 0
    assert payload["Question Count"]["number"] == 1
    assert "self_checked: 1" in payload["Diverged Steps Summary"]["rich_text"][0]["text"]["content"]


def test_malformed_store_and_duplicate_attempts_are_rejected():
    results, sessions = _stores()
    results["attempts"].append(copy.deepcopy(results["attempts"][0]))
    with pytest.raises(ValueError):
        projection.project_channel(
            results, sessions, unit_code="ENG-T01-C01-U04", skill_channel="reading", id_map=_ids()
        )
    results, sessions = _stores()
    results["attempts"][0]["answer"] = "CANARY"
    with pytest.raises(ValueError):
        projection.project_channel(
            results, sessions, unit_code="ENG-T01-C01-U04", skill_channel="reading", id_map=_ids()
        )


def _schema():
    def select(options):
        return {"type": "select", "select": {"options": [{"name": x} for x in options]}}

    return {
        "properties": {
            "Drill": {"type": "title"},
            "Drill ID": {"type": "rich_text"},
            "Scope Level": select(projection.SCOPE_LEVELS),
            "Format": select(("Interactive HTML",)),
            "Practice Status": select(projection.PRACTICE_STATUSES),
            "Score": {"type": "number"},
            "Max Score": {"type": "number"},
            "Question Count": {"type": "number"},
            "Diverged Steps Summary": {"type": "rich_text"},
            "Attempt Date": {"type": "date"},
            "Topics": {"type": "relation"},
            "Chapters": {"type": "relation"},
            "Units": {"type": "relation"},
        }
    }


def test_schema_validator_passes_and_rejects_missing_type_or_option():
    schema = _schema()
    projection.validate_drill_db_schema(schema)
    bad_type = copy.deepcopy(schema)
    bad_type["properties"]["Score"]["type"] = "select"
    with pytest.raises(ValueError):
        projection.validate_drill_db_schema(bad_type)
    bad_option = copy.deepcopy(schema)
    bad_option["properties"]["Format"]["select"]["options"] = []
    with pytest.raises(ValueError):
        projection.validate_drill_db_schema(bad_option)


def test_zero_leak_validator_rejects_forbidden_keys_and_selects():
    results, sessions = _stores()
    payload = projection.project_channel(
        results, sessions, unit_code="ENG-T01-C01-U04", skill_channel="reading", id_map=_ids()
    )
    projection.validate_projection_payload(payload)
    leaked = copy.deepcopy(payload)
    leaked["answer"] = "CANARY_ANSWER"
    with pytest.raises(ValueError):
        projection.validate_projection_payload(leaked)
    leaked = copy.deepcopy(payload)
    leaked["Format"] = {"select": {"name": "CANARY"}}
    with pytest.raises(ValueError):
        projection.validate_projection_payload(leaked)
    leaked = copy.deepcopy(payload)
    leaked["Diverged Steps Summary"]["multi_select"] = [{"name": "trapTag:CANARY"}]
    with pytest.raises(ValueError):
        projection.validate_projection_payload(leaked)
