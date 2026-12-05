"""Drill -> Notion sync must never report success for a half-built page, and AI ingests must
carry the hierarchy/level fields the sync needs (gap found when syncing DRL-MTH-T02-C01-U01-01)."""

import json

import pytest

from code_engine import fmt as code_fmt
from math_engine import fmt as math_fmt
from notion_sync import client, drill_sync, unit_page


def _doc(**overrides):
    doc = {
        "drillId": "DRL-MTH-T02-C01-U01-99",
        "unitCode": "MTH-T02-C01-U01",
        "chapterCode": "MTH-T02-C01",
        "topicCode": "MTH-T02",
        "problems": [
            {
                "id": "Q01",
                "levelLabel": "Level 1 - Foundation",
                "category": "Core Skill",
                "prompt": "Evaluate $3i^2 + 10$.",
                "steps": [{"latex": "i^2 = -1", "explain": "Use the definition of i."}],
            }
        ],
    }
    doc.update(overrides)
    return doc


@pytest.fixture
def no_disk(monkeypatch, tmp_path):
    monkeypatch.setenv("DRILLS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "progress"))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)


def test_unit_hierarchy_is_the_same_in_both_engines():
    for code in ("MTH-T02-C01-U01", "PRG-T00-C02", "MTH-SYNTHESIS", "PHY"):
        assert math_fmt.unit_hierarchy(code) == code_fmt.unit_hierarchy(code)
    assert math_fmt.unit_hierarchy("MTH-T02-C01-U01") == ("MTH-T02", "MTH-T02-C01")


def test_missing_fields_listed_before_any_notion_call(no_disk, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("must not reach Notion")

    monkeypatch.setattr(drill_sync, "_sync_drill_to_notion_inner", boom)
    doc = _doc()
    del doc["chapterCode"]
    del doc["problems"][0]["levelLabel"]
    res = drill_sync.sync_drill_to_notion(doc)
    assert res["ok"] is False
    assert "drill.chapterCode" in res["error"] and "Q01.levelLabel" in res["error"]


def test_complete_drill_passes_preflight():
    assert drill_sync.missing_sync_fields(_doc()) == []


def test_partial_sync_retries_only_failed_writes(no_disk, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    doc = _doc(sessionSummary={"attemptDate": "2026-11-24", "score": 1, "maxScore": 1})
    first_unit = doc["unitCode"]
    second_unit = "MTH-T02-C01-U02"
    doc["problems"][0]["unitCode"] = second_unit
    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db"}, first_unit: {"id": "unit-1"}, second_unit: {"id": "unit-2"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "fake"})
    monkeypatch.setattr(
        "scripts.weak_spots.review_update",
        lambda *args: {"mastery": 2, "lastReviewed": "2026-11-24", "nextReview": "2026-11-29"},
    )
    calls = []
    old_blocks = [{"id": "old-1"}, {"id": "old-2"}]
    log_blocks = []
    fail_writes = True

    def fake_request(method, endpoint, token, payload=None):
        calls.append((method, endpoint))
        if endpoint == "databases/db/query":
            return {"results": [{"id": "drill-page"}]}
        if method == "GET" and endpoint.startswith("pages/unit-"):
            return {"properties": {"Mastery (0-4)": {"number": 1}, "Last Reviewed": {}, "Next Review": {}}}
        if endpoint.startswith("blocks/drill-page/children"):
            if method == "GET":
                return {"results": old_blocks.copy()}
            old_blocks.extend({"id": f"new-{i}"} for i, _ in enumerate(payload["children"]))
        if method == "DELETE":
            block_id = endpoint.rsplit("/", 1)[-1]
            if fail_writes and block_id == "old-2":
                raise RuntimeError("cleanup failed")
            old_blocks[:] = [block for block in old_blocks if block["id"] != block_id]
        if endpoint == "pages/unit-1" and method == "PATCH" and fail_writes:
            raise RuntimeError("review failed")
        if endpoint.startswith("blocks/unit-1/children"):
            if method == "GET":
                return {"results": log_blocks.copy()}
            log_blocks.extend(payload["children"])
            if fail_writes:
                # The write happened, but the response was lost.
                raise OSError("append response lost")
        return {}

    for module in (client, drill_sync, unit_page):
        monkeypatch.setattr(module, "notion_request", fake_request)
    partial = drill_sync.sync_drill_to_notion(doc, save_local=False)
    failed_steps = ["blockCleanup", f"unitReview:{first_unit}", "mistakeLog"]
    assert partial["partial"] is True
    assert partial["failedSteps"] == failed_steps
    assert list(partial["unitReviews"]) == [second_unit]
    assert len(log_blocks) == 1

    calls.clear()
    fail_writes = False
    done = drill_sync.sync_drill_to_notion(doc, save_local=False, retry=partial["retry"])
    assert done["ok"] and not done.get("partial")
    assert ("DELETE", "blocks/old-2") in calls
    assert ("PATCH", "blocks/drill-page/children") not in calls
    assert ("PATCH", "pages/drill-page") not in calls
    assert ("PATCH", "pages/unit-1") in calls
    assert ("PATCH", "pages/unit-2") not in calls
    assert ("PATCH", "blocks/unit-1/children") not in calls
    assert len(log_blocks) == 1


def test_notion_outage_is_degraded_not_failed(no_disk, monkeypatch):
    def outage(*a, **k):
        raise RuntimeError("HTTP 503 on POST pages")

    monkeypatch.setattr(drill_sync, "_sync_drill_to_notion_inner", outage)
    res = drill_sync.sync_drill_to_notion(_doc())
    assert res["ok"] is True and res["degraded"] is True
    assert "Notion was not updated" in res["warning"]


def test_expired_sync_deadline_returns_degraded(no_disk, monkeypatch):
    monkeypatch.setenv("NOTION_SYNC_DEADLINE_S", "0.001")

    def exhaust_then_request(*args, **kwargs):
        import time

        time.sleep(0.01)
        drill_sync.notion_request("GET", "pages/x", "tok")

    monkeypatch.setattr(drill_sync, "_sync_drill_to_notion_with_deadline", exhaust_then_request)
    res = drill_sync.sync_drill_to_notion(_doc())
    assert res["ok"] is True and res["degraded"] is True
    assert "deadline exceeded" in res["warning"]


def test_mistake_log_dedup_accepts_mention_and_plain_text():
    drill_id = "DRL-MTH-T02-C01-U01-99"
    id_map = {drill_id: {"id": "page-1"}}
    mention_block = {
        "type": "paragraph",
        "paragraph": {
            "rich_text": [
                {"type": "text", "plain_text": "[2026-11-17] "},
                {"type": "mention", "mention": {"type": "page", "page": {"id": "page-1"}}},
            ]
        },
    }
    plain_block = {
        "type": "paragraph",
        "paragraph": {"rich_text": [{"type": "text", "plain_text": f"[2026-11-17] {drill_id}"}]},
    }
    assert drill_sync._has_mistake_log_entry([mention_block], "2026-11-17", drill_id, id_map)
    assert drill_sync._has_mistake_log_entry([plain_block], "2026-11-17", drill_id, id_map)


def test_bug_during_sync_is_reported_as_failure(no_disk, monkeypatch):
    def bug(*a, **k):
        raise KeyError("levelLabel")

    monkeypatch.setattr(drill_sync, "_sync_drill_to_notion_inner", bug)
    res = drill_sync.sync_drill_to_notion(_doc())
    assert res["ok"] is False and "KeyError" in res["error"]


def test_cli_dry_run_by_path_and_drill_id(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    unit_dir = data_dir / "MTH-T02-C01-U01"
    unit_dir.mkdir(parents=True)
    drill_file = unit_dir / "DRL-MTH-T02-C01-U01-99.json"
    drill_file.write_text(json.dumps(_doc()), encoding="utf-8")

    monkeypatch.setenv("DRILLS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(drill_sync, "save_progress", lambda doc: None)

    def boom(*a, **k):
        raise AssertionError("dry-run must not call Notion")

    monkeypatch.setattr(drill_sync, "_sync_drill_to_notion_inner", boom)

    assert drill_sync.main([str(drill_file), "--dry-run"]) == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["ok"] is True and out1["dryRun"] is True

    assert drill_sync.main(["DRL-MTH-T02-C01-U01-99", "--dry-run"]) == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["ok"] is True and out2["dryRun"] is True


def test_cli_sync_uses_client_and_returns_nonzero_on_missing(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    unit_dir = data_dir / "MTH-T02-C01-U01"
    unit_dir.mkdir(parents=True)
    drill_file = unit_dir / "DRL-MTH-T02-C01-U01-99.json"
    drill_file.write_text(json.dumps(_doc()), encoding="utf-8")

    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1"}}),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DRILLS_DATA_DIR", str(data_dir))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)
    monkeypatch.setattr(drill_sync, "save_progress", lambda doc: None)
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "fake-token"})

    calls = []

    def fake_notion_request(method, path, token, payload=None):
        calls.append((method, path))
        if method == "POST" and path.endswith("/query"):
            return {"results": []}
        if method == "POST" and path == "pages":
            return {"id": "page-123"}
        return {}

    monkeypatch.setattr(drill_sync, "notion_request", fake_notion_request)
    monkeypatch.setattr(drill_sync, "replace_page_blocks", lambda *a, **k: None)

    assert drill_sync.main(["DRL-MTH-T02-C01-U01-99"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["drillPageId"] == "page-123"
    assert ("POST", "pages") in calls

    assert drill_sync.main(["DRL-DOES-NOT-EXIST"]) == 1


def test_cli_sync_preserves_practised_progress_and_id_map_newline(tmp_path, monkeypatch, capsys):
    import progress_store

    data_dir = tmp_path / "data"
    unit_dir = data_dir / "MTH-T02-C01-U01"
    unit_dir.mkdir(parents=True)
    drill_file = unit_dir / "DRL-MTH-T02-C01-U01-99.json"
    drill_file.write_text(json.dumps(_doc()), encoding="utf-8")

    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1"}}, indent=2) + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PROGRESS_DIR", raising=False)
    monkeypatch.setenv("DRILLS_DATA_DIR", str(data_dir))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)

    practised = _doc()
    practised["problems"][0]["state"] = {
        "userInput": "7",
        "score": 1,
        "attempts": [{"input": "7", "verdict": "correct"}],
    }
    practised["sessionSummary"] = {"practiceStatus": "Graded", "score": 1, "maxScore": 1, "attemptDate": "2026-11-17"}
    progress_store.save_progress(practised)

    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "fake-token"})
    monkeypatch.setattr(
        drill_sync,
        "notion_request",
        lambda method, path, token, payload=None: (
            {"results": []} if method == "POST" and path.endswith("/query") else {"id": "page-123"}
        ),
    )
    monkeypatch.setattr(drill_sync, "replace_page_blocks", lambda *a, **k: None)
    monkeypatch.setattr(drill_sync, "update_unit_reviews", lambda *a, **k: {})
    monkeypatch.setattr(drill_sync, "get_all_blocks", lambda *a, **k: [])
    monkeypatch.setattr(unit_page, "notion_request", lambda *a, **k: {"results": []})

    assert drill_sync.main(["DRL-MTH-T02-C01-U01-99"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True

    reloaded = progress_store.load_progress("DRL-MTH-T02-C01-U01-99")
    assert reloaded is not None
    assert reloaded["sessionSummary"]["attemptDate"] == "2026-11-17"
    assert reloaded["sessionSummary"]["score"] == 1
    assert reloaded["problems"]["Q01"]["userInput"] == "7"

    id_map_raw = (tmp_path / "id_map.json").read_text(encoding="utf-8")
    assert id_map_raw.endswith("\n") and not id_map_raw.endswith("\n\n")
    assert id_map_raw == json.dumps(json.loads(id_map_raw), ensure_ascii=False, indent=2) + "\n"


def test_cli_content_only_skips_progress_and_unit_writes(tmp_path, monkeypatch, capsys):
    import progress_store
    from notion_sync import unit_page

    data_dir = tmp_path / "data"
    unit_dir = data_dir / "MTH-T02-C01-U01"
    unit_dir.mkdir(parents=True)
    drill_file = unit_dir / "DRL-MTH-T02-C01-U01-99.json"
    drill_file.write_text(json.dumps(_doc()), encoding="utf-8")

    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1"}}, indent=2) + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PROGRESS_DIR", raising=False)
    monkeypatch.setenv("DRILLS_DATA_DIR", str(data_dir))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)

    practised = _doc()
    practised["problems"][0]["state"] = {"userInput": "7", "score": 1}
    practised["sessionSummary"] = {
        "practiceStatus": "Graded",
        "score": 1,
        "maxScore": 1,
        "accuracyPct": 100,
        "attemptDate": "2026-11-17",
    }
    prog_file_path = progress_store.save_progress(practised)
    prog_before = open(prog_file_path, encoding="utf-8").read()

    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "fake-token"})

    notion_calls = []

    def fake_notion_request(method, path, token, payload=None):
        notion_calls.append((method, path, payload))
        if method == "POST" and path.endswith("/query"):
            return {"results": [{"id": "page-existing"}]}
        return {"id": "page-existing"}

    replaced = []
    monkeypatch.setattr(drill_sync, "notion_request", fake_notion_request)
    monkeypatch.setattr(drill_sync, "replace_page_blocks", lambda pid, blocks, did, tok: replaced.append((pid, blocks)))

    def fail(*a, **k):
        raise AssertionError("must not be called in --content-only mode")

    monkeypatch.setattr(drill_sync, "save_progress", fail)
    monkeypatch.setattr(drill_sync, "update_unit_reviews", fail)
    monkeypatch.setattr(drill_sync, "merge_review_schedule", fail)
    monkeypatch.setattr(drill_sync, "get_all_blocks", fail)
    monkeypatch.setattr(unit_page, "insert_after", fail)

    assert drill_sync.main(["DRL-MTH-T02-C01-U01-99", "--content-only"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["drillPageId"] == "page-existing"
    assert out["unitReviews"] == {}

    # Drill page updated with merged progress and question blocks
    patch_calls = [c for c in notion_calls if c[0] == "PATCH" and c[1] == "pages/page-existing"]
    assert len(patch_calls) == 1
    props = patch_calls[0][2]["properties"]
    assert props["Score"]["number"] == 1.0
    assert props["Practice Status"]["select"]["name"] == "Graded"
    assert len(replaced) == 1

    # Local progress and review cache untouched
    assert open(prog_file_path, encoding="utf-8").read() == prog_before
    assert not (tmp_path / "progress" / "_review_schedule.json").exists()
    id_map_raw = (tmp_path / "id_map.json").read_text(encoding="utf-8")
    assert id_map_raw.endswith("\n") and not id_map_raw.endswith("\n\n")


def test_cli_content_only_creates_no_progress_file_for_pristine_drill(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    unit_dir = data_dir / "MTH-T02-C01-U01"
    unit_dir.mkdir(parents=True)
    (unit_dir / "DRL-MTH-T02-C01-U01-99.json").write_text(json.dumps(_doc()), encoding="utf-8")
    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1"}}, indent=2) + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PROGRESS_DIR", raising=False)
    monkeypatch.setenv("DRILLS_DATA_DIR", str(data_dir))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "fake-token"})
    monkeypatch.setattr(
        drill_sync,
        "notion_request",
        lambda method, path, token, payload=None: (
            {"results": []} if method == "POST" and path.endswith("/query") else {"id": "page-123"}
        ),
    )
    monkeypatch.setattr(drill_sync, "replace_page_blocks", lambda *a, **k: None)

    assert drill_sync.main(["DRL-MTH-T02-C01-U01-99", "--content-only"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert not (tmp_path / "progress").exists()


def test_sync_drill_to_notion_never_loses_variant_id_or_concurrent_review(tmp_path, monkeypatch):
    """Syncing a redacted client doc directly through drill_sync must never wipe variantId,
    variantsSeen/Attempted, variant matchedTrap, or concurrent reviews/attempts."""
    import progress_store

    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "progress"))
    monkeypatch.setenv("DRILLS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)

    disk_doc = _doc()
    disk_doc["problems"][0]["state"] = {
        "userInput": "7",
        "score": 0.5,
        "attempts": [
            {"input": "13", "ts": "2026-11-20T09:00:00Z", "verdict": "incorrect", "matchedTrap": "i2-plus-1"},
            {"input": "7", "ts": "2026-11-20T09:02:00Z", "verdict": "correct"},
            {"input": "7", "ts": "2026-11-20T12:00:00Z", "verdict": "correct"},
        ],
        "reviews": [
            {
                "at": "2026-11-20T11:00:00Z",
                "attempt": 1,
                "verdict": "pass",
                "explain": "Concurrent disk review",
                "findings": [],
            }
        ],
        "variants": {
            "vabc123": {
                "variantId": "VAR-MTH-T02-C01-U01-powers-01",
                "role": "try",
                "attempts": [
                    {
                        "input": "11",
                        "ts": "2026-11-20T09:05:00Z",
                        "verdict": "incorrect",
                        "matchedTrap": "i2-plus-1",
                        "kind": "variant",
                    }
                ],
                "servedAt": "2026-11-20T09:04:00Z",
            }
        },
        "similarSlots": ["vabc123"],
        "variantsSeen": ["VAR-MTH-T02-C01-U01-powers-01"],
        "variantsAttempted": ["VAR-MTH-T02-C01-U01-powers-01"],
        "exampleViewedAt": "2026-11-20T09:03:00Z",
    }
    disk_doc["sessionSummary"] = {"practiceStatus": "In Progress", "score": 0.5, "maxScore": 1}
    progress_store.save_progress(disk_doc)

    # Redacted client doc (as produced by Studio redactProblemStateForClient) synced with dryRun=True
    redacted_sync = _doc()
    redacted_sync["dryRun"] = True
    redacted_sync["sessionSummary"] = {
        "practiceStatus": "Graded",
        "score": 0.5,
        "maxScore": 1,
        "attemptDate": "2026-11-20",
    }
    redacted_sync["problems"][0]["state"] = {
        "userInput": "7",
        "score": 0.5,
        "mistakeNote": "Remember i^2 = -1",
        "attempts": [
            {"input": "13", "ts": "2026-11-20T09:00:00Z", "verdict": "incorrect"},
            {"input": "7", "ts": "2026-11-20T09:02:00Z", "verdict": "correct"},
        ],
        "reviews": [],
        "variants": {
            "vabc123": {
                "role": "try",
                "attempts": [{"input": "11", "ts": "2026-11-20T09:05:00Z", "verdict": "incorrect", "kind": "variant"}],
                "servedAt": "2026-11-20T09:04:00Z",
            }
        },
        "similarSlots": ["vabc123"],
    }

    res = drill_sync.sync_drill_to_notion(redacted_sync)
    assert res["ok"] is True and res["dryRun"] is True

    after = progress_store.load_progress("DRL-MTH-T02-C01-U01-99")
    assert after is not None
    q1 = after["problems"]["Q01"]
    assert q1["variants"]["vabc123"]["variantId"] == "VAR-MTH-T02-C01-U01-powers-01"
    assert q1["variants"]["vabc123"]["attempts"][0]["matchedTrap"] == "i2-plus-1"
    assert q1["variantsSeen"] == ["VAR-MTH-T02-C01-U01-powers-01"]
    assert q1["variantsAttempted"] == ["VAR-MTH-T02-C01-U01-powers-01"]
    assert q1["exampleViewedAt"] == "2026-11-20T09:03:00Z"
    assert len(q1["reviews"]) == 1 and q1["reviews"][0]["explain"] == "Concurrent disk review"
    assert len(q1["attempts"]) == 3
    assert q1["mistakeNote"] == "Remember i^2 = -1"
    assert after["sessionSummary"]["practiceStatus"] == "Graded"


def test_sync_drill_to_notion_save_local_false_skips_second_save(tmp_path, monkeypatch):
    """When Studio already merged progress via TS writeProgress, save_local=False skips
    Python save_drill_doc while still running validation and Notion sync."""
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "progress"))
    monkeypatch.setenv("DRILLS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)

    def fail_save(*a, **k):
        raise AssertionError("save_drill_doc must not run when save_local=False")

    monkeypatch.setattr(drill_sync, "save_drill_doc", fail_save)
    doc = _doc()
    doc["dryRun"] = True
    res = drill_sync.sync_drill_to_notion(doc, save_local=False)
    assert res["ok"] is True and res["dryRun"] is True


@pytest.fixture
def export_capture(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "id_map.json").write_text(json.dumps({"DRILLS_DB": {"id": "db"}}), encoding="utf-8")
    calls, blocks = [], []

    def request(method, path, token, payload=None):
        calls.append((method, path, payload))
        return {"results": []} if path.endswith("/query") else {"id": "mock-page"}

    monkeypatch.setattr(drill_sync, "load_env", lambda: {})
    monkeypatch.setattr(drill_sync, "notion_request", request)
    monkeypatch.setattr(drill_sync, "replace_page_blocks", lambda page, body, *args: blocks.extend(body))
    return calls, blocks


@pytest.mark.parametrize("mode", ["pristine", "partial", "completed", "skip-only", "pilot", "dry-run", "authoring"])
def test_only_attempted_problem_content_leaves_the_result_writer(mode, export_capture, monkeypatch):
    doc = _doc()
    first = doc["problems"][0]
    first["prompt"] = "Synthetic first prompt"
    second = {
        **first,
        "id": "Q02",
        "prompt": "Synthetic second prompt",
        "steps": [{"latex": "synthetic-second-equation", "explain": "Synthetic second step"}],
        "answerDisplay": "synthetic-second-answer",
        "hiddenTests": [{"name": "synthetic-hidden-test"}],
    }
    doc["problems"].append(second)
    if mode in ("partial", "completed", "dry-run"):
        first["state"] = {"attempts": [{"verdict": "incorrect", "input": "synthetic"}]}
    if mode == "partial":
        second["state"] = {"attempts": [{"verdict": "parse_error"}], "userInput": "draft", "score": 0.5}
    if mode == "completed":
        second["state"] = {"lastCheck": {"verdict": "correct"}}
    if mode == "skip-only":
        second["state"] = {"skipped": True}
    if mode == "dry-run":
        monkeypatch.setenv("NOTION_DRY_RUN", "yes")
    if mode == "pilot":
        monkeypatch.setenv("LEARNINGOS_PILOT", "1")

    res = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=mode != "authoring")
    calls, blocks = export_capture
    if mode in ("pristine", "pilot", "dry-run"):
        assert not calls and not blocks
        assert res["ok"] is (mode != "pristine")
        assert bool(res.get("pilotSkipped")) is (mode == "pilot")
        assert bool(res.get("dryRun")) is (mode == "dry-run")
        return

    assert res["ok"] and calls
    published = json.dumps(blocks)
    assert ("Synthetic first prompt" in published) is (mode in ("partial", "completed"))
    assert ("Synthetic second prompt" in published) is (mode == "completed")
    assert ("Synthetic second step" in published) is (mode == "completed")
    assert ("synthetic-second-answer" in published) is (mode == "completed")
    assert "synthetic-hidden-test" not in published
    assert ("Review Priority (Concept Gaps)" in published) is (mode == "skip-only")
    props = next(payload["properties"] for _, path, payload in calls if path == "pages")
    assert props["Question Count"]["number"] == 2


@pytest.mark.parametrize(
    ("state", "is_prg", "evidence"),
    [
        ({"attempts": [{"kind": "variant", "verdict": "correct"}]}, False, (False, False)),
        ({"attempts": [{"verdict": "correct", "ts": "2026-11-21T10:00:00Z"}]}, False, (True, False)),
        ({"lastCheck": {"verdict": "invalid input"}, "score": 1}, False, (False, False)),
        ({"testRuns": [{"allPassed": True, "totalCount": 1}]}, False, (False, False)),
        ({"testRuns": [{"allPassed": False, "totalCount": 1}]}, True, (True, False)),
        ({"testRuns": [{"allPassed": False, "totalCount": 0}]}, True, (False, False)),
        ({"reviews": [{"verdict": "revise"}]}, True, (True, False)),
        (
            {
                "cycleStartedAt": "2026-11-21T10:00:00.900Z",
                "reviews": [{"verdict": "pass", "at": "2026-11-21T10:00:00Z"}],
                "lastTestReport": {"allPassed": True},
            },
            True,
            (False, False),
        ),
        (
            {
                "cycleStartedAt": "2026-11-21T10:00:00.900Z",
                "lastTestReport": {"allPassed": False, "totalCount": 1, "updatedAt": "2026-11-21T17:00:01+07:00"},
            },
            True,
            (True, False),
        ),
    ],
)
def test_notion_attempt_evidence(state, is_prg, evidence):
    assert drill_sync._notion_attempt_evidence(state, is_prg=is_prg) == evidence


def test_skipped_item_with_opened_solution_and_untried_item_omit_answer_blocks(export_capture):
    doc = _doc()
    first = doc["problems"][0]
    first["prompt"] = "Attempted prompt"
    first["steps"] = [{"latex": "x=1", "explain": "Attempted step"}]
    first["answerDisplay"] = "attempted-answer"
    first["state"] = {"attempts": [{"verdict": "correct", "input": "1", "ts": "2026-11-24T09:00:00Z"}]}

    skipped_opened = {
        **first,
        "id": "Q02",
        "prompt": "Skipped-but-opened prompt",
        "steps": [{"latex": "x=2", "explain": "SECRET_SKIPPED_STEP"}],
        "answerDisplay": "SECRET_SKIPPED_ANSWER",
        "state": {
            "skipped": True,
            "solutionRevealedBeforeAnswer": True,
            "setupRevealedBeforeAnswer": True,
            "reviewStepsRevealedAt": "2026-11-24T09:02:00Z",
            "attempts": [{"verdict": "skipped", "solutionRevealed": True, "ts": "2026-11-24T09:01:00Z"}],
        },
    }
    untried_with_flags = {
        **first,
        "id": "Q03",
        "prompt": "Untried prompt",
        "steps": [{"latex": "x=3", "explain": "SECRET_UNTRIED_STEP"}],
        "answerDisplay": "SECRET_UNTRIED_ANSWER",
        "state": {
            "userInput": "draft",
            "score": 0.5,
            "solutionRevealedBeforeAnswer": True,
            "setupRevealedBeforeAnswer": True,
            "attempts": [{"verdict": "parse_error", "input": "((", "ts": "2026-11-24T09:03:00Z"}],
        },
    }
    doc["problems"].extend([skipped_opened, untried_with_flags])

    res = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    calls, blocks = export_capture
    assert res["ok"] and calls
    published = json.dumps(blocks)
    assert "Attempted prompt" in published
    assert "Attempted step" in published
    assert "attempted-answer" in published
    assert "Q02 (Core Skill)" in published
    for secret in (
        "Skipped-but-opened prompt",
        "SECRET_SKIPPED_STEP",
        "SECRET_SKIPPED_ANSWER",
        "Untried prompt",
        "SECRET_UNTRIED_STEP",
        "SECRET_UNTRIED_ANSWER",
    ):
        assert secret not in published


class _StatefulMockNotion:
    def __init__(self, *, fail_429_until: int = 0):
        self.pages = {
            "u-1": {
                "id": "u-1",
                "properties": {
                    "Mastery (0-4)": {"number": 1},
                    "Last Reviewed": {"date": None},
                    "Next Review": {"date": None},
                },
            }
        }
        self.blocks = {
            "u-1": [
                {"id": "u-h2", "type": "heading_2", "heading_2": {"rich_text": [{"plain_text": "6. Mistake Log"}]}},
            ]
        }
        self.calls = []
        self._next = 1
        self._fail_429_until = fail_429_until

    def request(self, method, endpoint, token, payload=None):
        self.calls.append((method, endpoint.split("?")[0]))
        if len(self.calls) <= self._fail_429_until:
            raise RuntimeError("HTTP 429 on mock")
        if method == "POST" and endpoint.endswith("/query"):
            return {"results": [p for p in self.pages.values() if p.get("_drill")]}
        if method == "POST" and endpoint == "pages":
            pid = f"drill-{self._next}"
            self._next += 1
            self.pages[pid] = {"id": pid, "_drill": True, "properties": payload["properties"]}
            self.blocks[pid] = []
            return {"id": pid}
        if method == "GET" and endpoint.startswith("pages/"):
            return self.pages[endpoint.split("/", 1)[1]]
        if method == "PATCH" and endpoint.startswith("pages/"):
            pid = endpoint.split("/", 1)[1]
            self.pages[pid]["properties"].update(payload.get("properties", {}))
            return {"id": pid}
        if method == "GET" and "/children" in endpoint:
            pid = endpoint.split("/")[1]
            return {"results": list(self.blocks.get(pid, [])), "has_more": False}
        if method == "PATCH" and "/children" in endpoint:
            import copy

            pid = endpoint.split("/")[1]
            created = []
            for ch in payload["children"]:
                bid = f"blk-{self._next}"
                self._next += 1
                item = copy.deepcopy(ch)
                item["id"] = bid
                created.append(item)
            lst = self.blocks.setdefault(pid, [])
            after = payload.get("after")
            if after:
                idx = next((i for i, b in enumerate(lst) if b["id"] == after), len(lst) - 1)
                for off, item in enumerate(created, 1):
                    lst.insert(idx + off, item)
            else:
                lst.extend(created)
            return {"results": created}
        if method == "PATCH" and endpoint.startswith("blocks/") and "/children" not in endpoint:
            import copy

            bid = endpoint.split("/", 1)[1]
            for lst in self.blocks.values():
                for b in lst:
                    if b["id"] == bid:
                        b.update(copy.deepcopy(payload))
                        return b
            raise RuntimeError("HTTP 404 block not found")
        if method == "DELETE" and endpoint.startswith("blocks/"):
            bid = endpoint.rsplit("/", 1)[-1]
            for pid, lst in self.blocks.items():
                self.blocks[pid] = [b for b in lst if b["id"] != bid]
            return {"id": bid, "archived": True}
        return {}


def test_resync_skips_unchanged_and_diffs_one_new_attempt(no_disk, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1", "title": "Complex Numbers"}}),
        encoding="utf-8",
    )
    mock = _StatefulMockNotion()
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "tok"})
    monkeypatch.setattr(
        "scripts.weak_spots.review_update",
        lambda u, m, d: {"mastery": 2, "lastReviewed": d, "nextReview": "2026-12-05"},
    )
    for mod in (client, drill_sync, unit_page):
        monkeypatch.setattr(mod, "notion_request", mock.request)

    base_prob = _doc()["problems"][0]
    doc = _doc(
        sessionSummary={"attemptDate": "2026-12-01", "score": 1, "maxScore": 3, "accuracyPct": 33.3},
        problems=[
            {**base_prob, "id": "Q01", "state": {"attempts": [{"verdict": "correct"}]}},
            {**base_prob, "id": "Q02", "prompt": "Second prompt", "state": {"attempts": [{"verdict": "incorrect"}]}},
            {**base_prob, "id": "Q03", "prompt": "Third prompt", "state": {}},
        ],
    )

    # 1. First sync
    res1 = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res1["ok"] is True
    page_id = res1["drillPageId"]
    assert any(m == "POST" and ep == "pages" for m, ep in mock.calls)

    # 2. Re-sync with no change -> validates remote drill page, drill blocks, and unit page without writes
    mock.calls.clear()
    res2 = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res2["ok"] is True
    assert mock.calls == [
        ("GET", f"pages/{page_id}"),
        ("GET", f"blocks/{page_id}/children"),
        ("GET", "pages/u-1"),
    ]

    # 3. Re-sync after one new attempt (Q03 attempted) -> incremental block update, no duplicate Q01/Q02 toggles
    mock.calls.clear()
    doc["problems"][2]["state"] = {"attempts": [{"verdict": "correct"}]}
    doc["sessionSummary"] = {"attemptDate": "2026-12-01", "score": 2, "maxScore": 3, "accuracyPct": 66.7}
    res3 = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res3["ok"] is True
    assert not any(ep.endswith("/query") for _, ep in mock.calls)
    assert not any(m == "DELETE" for m, _ in mock.calls)
    # Only the newly attempted Q03 toggle should be appended, not Q01/Q02.
    block_appends = [ep for m, ep in mock.calls if m == "PATCH" and ep == f"blocks/{page_id}/children"]
    assert len(block_appends) == 1
    live_toggles = [b for b in mock.blocks[page_id] if b["type"] == "toggle"]
    assert len(live_toggles) == 3

    # Verify incremental result matches a fresh full sync block-for-block (ignoring server-assigned IDs).
    def strip_ids(blocks):
        return [{k: v for k, v in b.items() if k != "id"} for b in blocks]

    fresh_mock = _StatefulMockNotion()
    for mod in (client, drill_sync, unit_page):
        monkeypatch.setattr(mod, "notion_request", fresh_mock.request)
    res_fresh = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True, content_only=True)
    assert strip_ids(mock.blocks[page_id]) == strip_ids(fresh_mock.blocks[res_fresh["drillPageId"]])


def test_retry_after_partial_sync_has_no_duplicate_blocks_and_reports_progress(no_disk, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1"}}),
        encoding="utf-8",
    )
    mock = _StatefulMockNotion()
    mock.pages["existing-drill"] = {"id": "existing-drill", "_drill": True, "properties": {}}
    mock.blocks["existing-drill"] = [{"id": "stale-1", "type": "paragraph", "paragraph": {"rich_text": []}}]

    fail_cleanup_and_log = True

    def flaky_request(method, endpoint, token, payload=None):
        if fail_cleanup_and_log and method == "DELETE" and endpoint == "blocks/stale-1":
            raise RuntimeError("transient delete error")
        res = mock.request(method, endpoint, token, payload)
        if fail_cleanup_and_log and method == "PATCH" and endpoint == "blocks/u-1/children":
            raise OSError("lost append response")
        return res

    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "tok"})
    monkeypatch.setattr(
        "scripts.weak_spots.review_update",
        lambda u, m, d: {"mastery": 2, "lastReviewed": d, "nextReview": "2026-12-05"},
    )
    for mod in (client, drill_sync, unit_page):
        monkeypatch.setattr(mod, "notion_request", flaky_request)

    doc = _doc(
        sessionSummary={"attemptDate": "2026-12-01", "score": 1, "maxScore": 1},
        problems=[{**_doc()["problems"][0], "state": {"attempts": [{"verdict": "correct"}]}}],
    )
    events = []
    partial = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True, progress_cb=events.append)
    assert partial["partial"] is True
    assert partial["failedSteps"] == ["blockCleanup", "mistakeLog"]
    assert [e["stage"] for e in events] == ["drillPage", "pageContent", "unitReview", "mistakeLog"]
    assert all(e["total"] == 4 for e in events)

    fail_cleanup_and_log = False
    done = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True, retry=partial["retry"])
    assert done["ok"] is True and not done.get("partial")
    assert all(b["id"] != "stale-1" for b in mock.blocks["existing-drill"])
    # No duplicate toggles or duplicate mistake log entries.
    assert len([b for b in mock.blocks["existing-drill"] if b["type"] == "toggle"]) == 1
    assert len([b for b in mock.blocks["u-1"] if b["type"] == "bulleted_list_item"]) == 1


def test_sync_drill_429_storm_stays_bounded_under_deadline(no_disk, tmp_path, monkeypatch):
    import io
    import time
    import urllib.error

    monkeypatch.chdir(tmp_path)
    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "tok"})
    monkeypatch.setenv("NOTION_SYNC_DEADLINE_S", "0.5")

    def storm_urlopen(req, context=None, timeout=None):
        raise urllib.error.HTTPError(
            req.full_url,
            429,
            "rate limited",
            {"Retry-After": "0.15"},
            io.BytesIO(b"rate limited"),
        )

    monkeypatch.setattr(client.urllib.request, "urlopen", storm_urlopen)
    doc = _doc(
        sessionSummary={"attemptDate": "2026-12-01", "score": 1, "maxScore": 1},
        problems=[{**_doc()["problems"][0], "state": {"attempts": [{"verdict": "correct"}]}}],
    )
    t0 = time.monotonic()
    res = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    elapsed = time.monotonic() - t0
    assert elapsed < 1.2
    assert res["ok"] is True and res.get("degraded") is True
    assert "deadline exceeded" in res["warning"] or "HTTP 429" in res["warning"]


def test_python_deadline_expiry_on_step1_sets_timed_out_on_degraded(no_disk, tmp_path, monkeypatch):
    import io
    import urllib.error

    monkeypatch.chdir(tmp_path)
    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "tok"})
    monkeypatch.setenv("NOTION_SYNC_DEADLINE_S", "0.1")

    def slow_rate_limit(req, context=None, timeout=None):
        raise urllib.error.HTTPError(
            req.full_url,
            429,
            "rate limited",
            {"Retry-After": "0.5"},
            io.BytesIO(b"rate limited"),
        )

    monkeypatch.setattr(client.urllib.request, "urlopen", slow_rate_limit)
    doc = _doc(
        sessionSummary={"attemptDate": "2026-12-01", "score": 1, "maxScore": 1},
        problems=[{**_doc()["problems"][0], "state": {"attempts": [{"verdict": "correct"}]}}],
    )
    res = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res["ok"] is True and res.get("degraded") is True
    assert res.get("timedOut") is True
    assert "deadline exceeded" in res["warning"]


def test_python_deadline_expiry_mid_sync_sets_timed_out_on_partial(no_disk, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1"}}),
        encoding="utf-8",
    )
    mock = _StatefulMockNotion()
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "tok"})
    monkeypatch.setenv("NOTION_SYNC_DEADLINE_S", "0.2")

    def slow_request(method, endpoint, token, payload=None):
        if method == "PATCH" and "/children" in endpoint:
            raise TimeoutError("Notion sync deadline exceeded")
        return mock.request(method, endpoint, token, payload)

    for mod in (client, drill_sync, unit_page):
        monkeypatch.setattr(mod, "notion_request", slow_request)

    doc = _doc(
        sessionSummary={"attemptDate": "2026-12-01", "score": 1, "maxScore": 1},
        problems=[{**_doc()["problems"][0], "state": {"attempts": [{"verdict": "correct"}]}}],
    )
    res = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res["partial"] is True
    assert res.get("timedOut") is True
    assert "pageContent" in res["failedSteps"]


def test_dirty_cache_after_in_place_edit_and_failed_append_forces_reconcile_on_revert(no_disk, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1", "title": "Complex Numbers"}}),
        encoding="utf-8",
    )
    mock = _StatefulMockNotion()
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "tok"})
    monkeypatch.setattr(
        "scripts.weak_spots.review_update",
        lambda u, m, d: {"mastery": 2, "lastReviewed": d, "nextReview": "2026-12-05"},
    )

    fail_append = False

    def flaky_request(method, endpoint, token, payload=None):
        if fail_append and method == "PATCH" and endpoint.endswith("/children") and payload and "after" in payload:
            raise RuntimeError("HTTP 400 on append after in-place callout edit")
        return mock.request(method, endpoint, token, payload)

    for mod in (client, drill_sync, unit_page):
        monkeypatch.setattr(mod, "notion_request", flaky_request)

    base_prob = _doc()["problems"][0]
    snap1 = _doc(
        sessionSummary={"attemptDate": "2026-12-01", "score": 1, "maxScore": 2, "accuracyPct": 50.0},
        problems=[
            {**base_prob, "id": "Q01", "state": {"attempts": [{"verdict": "correct"}]}},
            {**base_prob, "id": "Q02", "prompt": "Second prompt", "state": {}},
        ],
    )
    res1 = drill_sync.sync_drill_to_notion(snap1, save_local=False, studio_results=True)
    assert res1["ok"] is True
    page_id = res1["drillPageId"]
    callout_snap1_text = json.dumps(mock.blocks[page_id][0])
    assert "1.0/2.0" in callout_snap1_text

    # Sync 2 updates Q02 -> callout in-place edit succeeds (2.0/2.0), then append of Q02 fails.
    fail_append = True
    snap2 = _doc(
        sessionSummary={"attemptDate": "2026-12-01", "score": 2, "maxScore": 2, "accuracyPct": 100.0},
        problems=[
            {**base_prob, "id": "Q01", "state": {"attempts": [{"verdict": "correct"}]}},
            {**base_prob, "id": "Q02", "prompt": "Second prompt", "state": {"attempts": [{"verdict": "correct"}]}},
        ],
    )
    res2 = drill_sync.sync_drill_to_notion(snap2, save_local=False, studio_results=True)
    assert res2["partial"] is True
    assert "pageContent" in res2["failedSteps"]
    assert "2.0/2.0" in json.dumps(mock.blocks[page_id][0])

    cache_path = tmp_path / "progress" / "_notion_sync_cache" / f"{snap1['drillId']}.json"
    cache_on_disk = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cache_on_disk.get("dirty") is True

    # Revert to snap1: must NOT skip pageContent on old blocksHash; must reconcile callout back to 1.0/2.0 and clear dirty.
    fail_append = False
    res3 = drill_sync.sync_drill_to_notion(snap1, save_local=False, studio_results=True)
    assert res3["ok"] is True and not res3.get("partial")
    assert "1.0/2.0" in json.dumps(mock.blocks[page_id][0])
    cache_after = json.loads(cache_path.read_text(encoding="utf-8"))
    assert not cache_after.get("dirty")


def test_resync_detects_deleted_and_edited_blocks_in_notion(no_disk, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-1"}, "MTH-T02-C01-U01": {"id": "u-1", "title": "Complex Numbers"}}),
        encoding="utf-8",
    )
    mock = _StatefulMockNotion()
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "tok"})
    monkeypatch.setattr(
        "scripts.weak_spots.review_update",
        lambda u, m, d: {"mastery": 2, "lastReviewed": d, "nextReview": "2026-12-05"},
    )
    for mod in (client, drill_sync, unit_page):
        monkeypatch.setattr(mod, "notion_request", mock.request)

    doc = _doc(
        sessionSummary={"attemptDate": "2026-12-01", "score": 1, "maxScore": 1, "accuracyPct": 100.0},
        problems=[{**_doc()["problems"][0], "state": {"attempts": [{"verdict": "correct"}]}}],
    )
    res1 = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res1["ok"] is True
    page_id = res1["drillPageId"]
    expected_count = len(mock.blocks[page_id])

    # 1. Delete the toggle block directly in Notion, then re-sync unchanged doc -> must restore it.
    mock.blocks[page_id] = [b for b in mock.blocks[page_id] if b["type"] != "toggle"]
    assert len(mock.blocks[page_id]) == expected_count - 1
    res_deleted = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res_deleted["ok"] is True
    assert len(mock.blocks[page_id]) == expected_count
    assert any(b["type"] == "toggle" for b in mock.blocks[page_id])

    # 2. Edit an existing block's content in Notion while keeping its ID, then re-sync -> must restore it.
    mock.blocks[page_id][0]["callout"]["rich_text"] = [{"type": "text", "text": {"content": "TAMPERED IN NOTION"}}]
    res_edited = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res_edited["ok"] is True
    assert "TAMPERED IN NOTION" not in json.dumps(mock.blocks[page_id][0])
    assert "1.0/1.0" in json.dumps(mock.blocks[page_id][0])

    # 3. Edit a drill page property in Notion -> re-sync detects drift and PATCHes it back.
    mock.pages[page_id]["properties"]["Score"] = {"number": 0}
    res_prop = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res_prop["ok"] is True
    assert mock.pages[page_id]["properties"]["Score"]["number"] == 1.0

    # 4. Archive the drill page in Notion -> re-sync falls back to query/create rather than trusting cache.
    mock.pages[page_id]["archived"] = True
    mock.pages[page_id]["_drill"] = False
    res_archived = drill_sync.sync_drill_to_notion(doc, save_local=False, studio_results=True)
    assert res_archived["ok"] is True
    assert res_archived["drillPageId"] != page_id
    assert len(mock.blocks[res_archived["drillPageId"]]) == expected_count
