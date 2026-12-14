from __future__ import annotations

import json

import pytest

from english_engine import notion_projection as projection
from english_engine import notion_sync, unified_results

UNIT = "ENG-T01-C01-U04"


def _stores(outcomes: list[str], *, session_unit: str = UNIT):
    session_id = "s_1111111111111111"
    item_ids = [f"i_{n:016x}" for n in range(1, max(2, len(outcomes) + 1))]
    sessions = {
        "version": 1,
        "sessions": {
            f"{session_unit}:reading": {
                "sessionId": session_id,
                "unitCode": session_unit,
                "skillChannel": "reading",
                "date": "2026-12-14",
                "seed": "seed",
                "itemIds": item_ids,
                "cursor": 0,
                "answered": {},
            }
        },
        "recentItemIds": [],
    }
    attempts = []
    for index, outcome in enumerate(outcomes):
        attempts.append(
            {
                "attemptId": unified_results.make_attempt_id(session_id, item_ids[index]),
                "sessionId": session_id,
                "itemId": item_ids[index],
                "date": f"2026-12-{14 + index:02d}",
                "unitCode": UNIT,
                "archetypeKey": "a1",
                "formatId": "f1",
                "content": "grammar",
                "skillChannel": "reading",
                "role": "recognise",
                "outcome": outcome,
                **(
                    {
                        "checks": {
                            "containsWord": True,
                            "wordCount": True,
                            "english": True,
                            "ownSentence": True,
                        }
                    }
                    if outcome == "form_checked"
                    else {}
                ),
            }
        )
    return (
        {"version": 1, "attempts": attempts, "compacted": {"byAxis": {}, "byArchetypeChannel": {}}},
        sessions,
    )


def _review(entries=None):
    return {"version": 1, "entries": entries or [], "applied": []}


@pytest.mark.parametrize(
    ("outcomes", "expected"),
    [([], None), (["incorrect", "incorrect", "correct"], 1), (["correct", "incorrect"], 2), (["correct"] * 5, 2)],
)
def test_mastery_is_conservative_and_graded_only(outcomes, expected):
    results, sessions = _stores(outcomes)
    result = projection.evaluate_english_unit_mastery(results, sessions, _review(), UNIT)
    assert result["mastery"] == expected
    assert result["gradedCount"] == len(outcomes)


def test_high_accuracy_needs_six_and_no_open_low_stage():
    results, sessions = _stores(["correct"] * 6)
    assert projection.evaluate_english_unit_mastery(results, sessions, _review(), UNIT)["mastery"] == 3
    review = _review(
        [
            {
                "unitCode": UNIT,
                "archetypeKey": "a1",
                "skillChannel": "reading",
                "trapTag": "tense",
                "stage": 2,
                "dueDate": "2026-12-20",
                "lastDate": "2026-12-10",
                "lastMissDate": "2026-12-10",
                "misses": 1,
            }
        ]
    )
    assert projection.evaluate_english_unit_mastery(results, sessions, review, UNIT)["mastery"] == 2


def test_guided_attempts_do_not_raise_mastery_and_four_is_preserved():
    results, sessions = _stores(["self_checked", "form_checked"])
    assert projection.evaluate_english_unit_mastery(results, sessions, _review(), UNIT)["mastery"] is None
    assert projection.project_unit_properties(results, sessions, _review(), UNIT, 4) == {
        "Last Reviewed": {"date": {"start": "2026-12-15"}},
        "Next Review": {"date": {"start": "2026-12-22"}},
    }


def test_next_review_prefers_earliest_entry_else_eng_interval():
    results, sessions = _stores(["incorrect"])
    review = _review(
        [
            {
                "unitCode": UNIT,
                "archetypeKey": "a1",
                "skillChannel": "reading",
                "trapTag": "tense",
                "stage": 3,
                "dueDate": "2026-12-20",
                "lastDate": "2026-12-14",
                "lastMissDate": "2026-12-14",
                "misses": 1,
            },
            {
                "unitCode": UNIT,
                "archetypeKey": "a2",
                "skillChannel": "reading",
                "trapTag": "order",
                "stage": 1,
                "dueDate": "2026-12-16",
                "lastDate": "2026-12-14",
                "lastMissDate": "2026-12-14",
                "misses": 1,
            },
        ]
    )
    assert projection.evaluate_english_unit_mastery(results, sessions, review, UNIT)["nextReview"] == "2026-12-16"
    assert projection.evaluate_english_unit_mastery(results, sessions, _review(), UNIT)["nextReview"] == "2026-12-15"


def test_review_and_invalid_practice_codes_never_project_unit_mastery():
    results, sessions = _stores(["incorrect"], session_unit="review")
    assert projection.evaluate_english_unit_mastery(results, sessions, _review(), UNIT)["gradedCount"] == 0
    with pytest.raises(ValueError):
        projection.evaluate_english_unit_mastery(results, sessions, _review(), "ENG-PRAC-REVIEW-READING")


def test_unit_payload_is_properties_only_and_schema_is_strict():
    projection.validate_unit_properties_payload({"Mastery (0-4)": {"number": 2}})
    with pytest.raises(ValueError):
        projection.validate_unit_properties_payload({"title": {"title": []}})
    with pytest.raises(ValueError):
        projection.validate_units_db_schema({"properties": {"Mastery (0-4)": {"type": "select"}}})


def test_due_schedule_is_text_free_atomic_and_never_math_schedule(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    entry = {
        UNIT: {
            "mastery": 2,
            "lastReviewed": "2026-12-14",
            "nextReview": "2026-12-17",
            "gradedCount": 2,
            "dueEntries": 0,
            "updatedAt": "2026-12-14T00:00:00+00:00",
        }
    }
    notion_sync._save_english_due_units(entry)
    report = notion_sync.load_english_due_units("2026-12-17")
    assert report["units"][0]["unitCode"] == UNIT
    assert "title" not in json.dumps(report)
    assert not (tmp_path / "_review_schedule.json").exists()
    schedule = tmp_path / "_english" / "unit_review_schedule.json"
    schedule.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        notion_sync.load_english_due_units()
    schedule.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    schedule.symlink_to(outside)
    with pytest.raises(ValueError):
        notion_sync.load_english_due_units()


def test_dry_run_has_unit_counts_and_no_http_or_disk(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    results, sessions = _stores(["correct"])
    stores = (results, sessions, _review())
    monkeypatch.setattr(notion_sync, "notion_request", lambda *args, **kwargs: pytest.fail("HTTP in dry run"))
    result = notion_sync.sync(dry_run=True, stores=stores, id_map={UNIT: {"id": "unit"}})
    assert result["dryRun"] is True
    assert result["unitUpdatedCount"] == result["unitFailedCount"] == 0
    assert not (tmp_path / "_english" / "unit_review_schedule.json").exists()
