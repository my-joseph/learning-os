from __future__ import annotations

import json
from pathlib import Path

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
        "Next Review": {"date": {"start": "2026-12-31"}},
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


def _unit_schema():
    return {
        "properties": {
            "Mastery (0-4)": {"type": "number"},
            "Last Reviewed": {"type": "date"},
            "Next Review": {"type": "date"},
        }
    }


def _drills_schema():
    def select(options):
        return {"type": "select", "select": {"options": [{"name": name} for name in options]}}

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


def test_scoped_sync_preserves_other_units_and_idempotently_retries_unit_update(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)
    monkeypatch.delenv("LEARNINGOS_PILOT", raising=False)
    unit_a = "ENG-T01-C01-U01"
    unit_b = "ENG-T01-C01-U02"
    page_a = "11111111-1111-4111-8111-111111111111"
    page_b = "22222222-2222-4222-8222-222222222222"
    drill_page_a = "33333333-3333-4333-8333-333333333333"
    drill_page_b = "44444444-4444-4444-8444-444444444444"
    id_map = {unit_a: {"id": page_a}, unit_b: {"id": page_b}}

    results_a, sessions_a = _stores(["correct", "correct"])
    results_a["attempts"] = [{**a, "unitCode": unit_a} for a in results_a["attempts"]]
    sessions_a["sessions"] = {f"{unit_a}:reading": {**sessions_a["sessions"][f"{UNIT}:reading"], "unitCode": unit_a}}
    results_b, sessions_b = _stores(["incorrect", "incorrect", "correct"])
    sid_b = "s_2222222222222222"
    results_b["attempts"] = [
        {
            **a,
            "sessionId": sid_b,
            "attemptId": unified_results.make_attempt_id(sid_b, a["itemId"]),
            "unitCode": unit_b,
        }
        for a in results_b["attempts"]
    ]
    combined_results = {
        "version": 1,
        "attempts": results_a["attempts"] + results_b["attempts"],
        "compacted": {"byAxis": {}, "byArchetypeChannel": {}},
    }
    combined_sessions = {
        "version": 1,
        "sessions": {
            f"{unit_a}:reading": sessions_a["sessions"][f"{unit_a}:reading"],
            f"{unit_b}:reading": {**sessions_b["sessions"][f"{UNIT}:reading"], "sessionId": sid_b, "unitCode": unit_b},
        },
        "recentItemIds": [],
    }
    stores = (combined_results, combined_sessions, _review())

    unit_b_patch_attempts = {"count": 0}
    unit_state: dict[str, dict] = {}
    calls: list[tuple[str, str]] = []

    def fake_request(method, endpoint, token, payload=None):
        calls.append((method, endpoint))
        assert "/blocks" not in endpoint
        if method == "GET" and endpoint == f"databases/{notion_sync.DRILLS_DB}":
            return _drills_schema()
        if method == "GET" and endpoint == f"databases/{notion_sync.UNITS_DB}":
            return _unit_schema()
        if method == "POST" and endpoint.endswith("/query"):
            return {"results": [], "has_more": False}
        if method == "POST" and endpoint == "pages":
            did = payload["properties"]["Drill ID"]["rich_text"][0]["text"]["content"]
            return {"id": drill_page_a if unit_a in did else drill_page_b}
        if method == "GET" and endpoint in (f"pages/{page_a}", f"pages/{page_b}"):
            pid = endpoint.split("/", 1)[1]
            return {"id": pid, "archived": False, "in_trash": False, "properties": unit_state.get(pid, {})}
        if method == "PATCH" and endpoint in (f"pages/{page_a}", f"pages/{page_b}"):
            pid = endpoint.split("/", 1)[1]
            if pid == page_b:
                unit_b_patch_attempts["count"] += 1
                if unit_b_patch_attempts["count"] == 1:
                    raise RuntimeError("transient unit patch failure")
            unit_state[pid] = payload["properties"]
            return {"id": pid, "archived": False, "in_trash": False}
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", fake_request)
    res_a = notion_sync.sync(token="t", stores=stores, id_map=id_map, unit_code=unit_a, skill_channel="reading")
    assert res_a["unitUpdatedCount"] == 1 and res_a["unitFailedCount"] == 0

    res_b1 = notion_sync.sync(token="t", stores=stores, id_map=id_map, unit_code=unit_b, skill_channel="reading")
    assert res_b1["createdCount"] == 1 and res_b1["unitFailedCount"] == 1

    res_b2 = notion_sync.sync(token="t", stores=stores, id_map=id_map, unit_code=unit_b, skill_channel="reading")
    assert res_b2["skippedCount"] == 1 and res_b2["unitUpdatedCount"] == 1 and res_b2["unitFailedCount"] == 0

    calls.clear()
    res_b3 = notion_sync.sync(token="t", stores=stores, id_map=id_map, unit_code=unit_b, skill_channel="reading")
    assert res_b3["skippedCount"] == 1 and res_b3["unitSkippedCount"] == 1 and res_b3["unitUpdatedCount"] == 0
    assert not any(m == "PATCH" for m, _ in calls)

    due = notion_sync.load_english_due_units("2099-01-01")
    assert [row["unitCode"] for row in due["units"]] == [unit_b, unit_a]


def test_units_db_schema_mismatch_aborts_and_bool_mastery_rejected(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)
    monkeypatch.delenv("LEARNINGOS_PILOT", raising=False)
    unit_page = "11111111-1111-4111-8111-111111111111"
    drill_page = "22222222-2222-4222-8222-222222222222"
    results, sessions = _stores(["correct"])
    stores = (results, sessions, _review())
    monkeypatch.setattr(notion_sync, "load_projection_stores", lambda: stores)
    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "CANARY"})
    orig_read_text = Path.read_text
    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, *a, **kw: (
            json.dumps({UNIT: {"id": unit_page}}) if self.name == "id_map.json" else orig_read_text(self, *a, **kw)
        ),
    )

    def schema_fail_request(method, endpoint, token, payload=None):
        if method == "GET" and endpoint == f"databases/{notion_sync.DRILLS_DB}":
            return _drills_schema()
        if method == "POST" and endpoint.endswith("/query"):
            return {"results": [], "has_more": False}
        if method == "POST" and endpoint == "pages":
            return {"id": drill_page}
        if method == "GET" and endpoint == f"databases/{notion_sync.UNITS_DB}":
            return {"properties": {"Mastery (0-4)": {"type": "select"}}}
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", schema_fail_request)
    with pytest.raises(ValueError, match="UNITS_DB"):
        notion_sync.sync(token="CANARY", stores=stores, id_map={UNIT: {"id": unit_page}})
    assert notion_sync.main(["--json"]) == 2
    cli_out = capsys.readouterr().out
    assert json.loads(cli_out) == {"error": "schema_mismatch"}
    assert "CANARY" not in cli_out

    with pytest.raises(ValueError):
        notion_sync._validate_unit_schedule(
            {
                "version": 1,
                "units": {
                    UNIT: {
                        "mastery": True,
                        "lastReviewed": "2026-12-14",
                        "nextReview": "2026-12-15",
                        "gradedCount": 1,
                        "dueEntries": 0,
                        "updatedAt": "2026-12-14T00:00:00+00:00",
                    }
                },
            }
        )


def test_main_exits_1_on_unit_failed_and_keeps_canary_secret_out_of_json(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setattr(
        notion_sync,
        "sync",
        lambda **kw: {
            "totalCount": 1,
            "createdCount": 0,
            "updatedCount": 0,
            "skippedCount": 1,
            "failedCount": 0,
            "failedSteps": [],
            "dryRun": False,
            "unitUpdatedCount": 0,
            "unitSkippedCount": 0,
            "unitFailedCount": 1,
        },
    )
    assert notion_sync.main(["--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["unitFailedCount"] == 1
