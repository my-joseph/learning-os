from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from english_engine import notion_projection as projection
from english_engine import notion_sync, unified_results


def _stores(writing: bool = False):
    sessions = {
        "version": 1,
        "sessions": {
            "ENG-T01-C01-U04:reading": {
                "sessionId": "s_1111111111111111",
                "unitCode": "ENG-T01-C01-U04",
                "skillChannel": "reading",
                "date": "2026-12-14",
                "seed": "seed",
                "itemIds": ["i_2222222222222222"],
                "cursor": 0,
                "answered": {},
            }
        },
        "recentItemIds": [],
    }
    attempts = [
        {
            "attemptId": unified_results.make_attempt_id("s_1111111111111111", "i_2222222222222222"),
            "sessionId": "s_1111111111111111",
            "itemId": "i_2222222222222222",
            "date": "2026-12-14",
            "unitCode": "ENG-T01-C01-U04",
            "archetypeKey": "a1",
            "formatId": "f1",
            "content": "grammar",
            "skillChannel": "reading",
            "role": "recognise",
            "outcome": "correct",
        }
    ]
    if writing:
        sessions["sessions"]["ENG-T01-C01-U04:writing"] = {
            **sessions["sessions"]["ENG-T01-C01-U04:reading"],
            "sessionId": "s_3333333333333333",
            "skillChannel": "writing",
            "itemIds": ["i_4444444444444444"],
        }
        attempts.append(
            {
                **attempts[0],
                "attemptId": unified_results.make_attempt_id("s_3333333333333333", "i_4444444444444444"),
                "sessionId": "s_3333333333333333",
                "itemId": "i_4444444444444444",
                "skillChannel": "writing",
                "outcome": "incorrect",
            }
        )
    return (
        {
            "version": 1,
            "attempts": attempts,
            "compacted": {"byAxis": {}, "byArchetypeChannel": {}},
        },
        sessions,
        {"version": 1, "byItem": {}},
    )


def _id_map():
    return {
        "ENG-T01": {"id": "topic"},
        "ENG-T01-C01": {"id": "chapter"},
        "ENG-T01-C01-U04": {"id": "unit"},
    }


def _schema():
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


def test_dry_run_and_pilot_validate_without_notion_writes(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    stores = _stores()
    calls = []
    monkeypatch.setattr(notion_sync, "notion_request", lambda *args, **kwargs: calls.append(args))
    result = notion_sync.sync(dry_run=True, schema=_schema(), stores=stores, id_map=_id_map())
    assert result["dryRun"] is True and result["totalCount"] == 1
    assert calls == []
    monkeypatch.setenv("LEARNINGOS_PILOT", "1")
    assert notion_sync.sync(stores=stores, id_map=_id_map())["dryRun"] is True
    assert calls == []


def test_schema_mismatch_aborts_before_writes(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "token"})
    monkeypatch.setattr(notion_sync, "notion_request", lambda *args, **kwargs: calls.append(args) or {"properties": {}})
    with pytest.raises(ValueError):
        notion_sync.sync(token="token", stores=_stores(), id_map=_id_map())
    assert not any(
        call[0] in {"POST", "PATCH"} and (call[1] == "pages" or call[1].startswith("pages/")) for call in calls
    )


def test_create_skip_update_and_force_are_idempotent(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "token"})
    pages = {}
    calls = []

    def request(method, endpoint, token, payload=None):
        calls.append((method, endpoint))
        if method == "GET" and endpoint.startswith("databases/"):
            return _schema()
        if method == "POST" and endpoint.startswith("databases/"):
            return {"results": []}
        if method == "POST" and endpoint == "pages":
            page = {"id": "page-reading", "archived": False, "in_trash": False}
            pages[page["id"]] = page
            return page
        if method == "GET" and endpoint.startswith("pages/"):
            return pages.get(endpoint.split("/", 1)[1], {"archived": True})
        if method == "PATCH":
            return {"id": endpoint.split("/", 1)[1], "archived": False, "in_trash": False}
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", request)
    stores = _stores()
    first = notion_sync.sync(token="token", stores=stores, id_map=_id_map())
    assert first["createdCount"] == 1
    second = notion_sync.sync(token="token", stores=stores, id_map=_id_map())
    assert second["skippedCount"] == 1
    changed = copy.deepcopy(stores)
    changed[0]["attempts"][0]["outcome"] = "incorrect"
    third = notion_sync.sync(token="token", stores=changed, id_map=_id_map())
    assert third["updatedCount"] == 1
    forced = notion_sync.sync(token="token", stores=changed, id_map=_id_map(), force=True)
    assert forced["updatedCount"] == 1
    assert not (tmp_path / "id_map.json").exists()


def test_checkpoint_rejects_corrupt_oversized_symlink_and_escape(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    path = tmp_path / "_english" / "notion_sync_checkpoint.json"
    path.parent.mkdir()
    path.write_text("CANARY", encoding="utf-8")
    with pytest.raises(ValueError):
        notion_sync._load_checkpoint()
    path.write_text("x" * (notion_sync.CHECKPOINT_LIMIT + 1), encoding="utf-8")
    with pytest.raises(ValueError):
        notion_sync._load_checkpoint()
    path.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    path.symlink_to(outside)
    with pytest.raises(ValueError):
        notion_sync._load_checkpoint()
    with pytest.raises(Exception):
        notion_sync.contained_file(Path(tmp_path) / "_english" / ".." / "outside.json")


def test_summary_and_checkpoint_never_contain_learner_text(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "token"})
    pages = {}

    def request(method, endpoint, token, payload=None):
        if method == "GET" and endpoint.startswith("databases/"):
            return _schema()
        if method == "POST" and endpoint.startswith("databases/"):
            return {"results": []}
        if method == "POST" and endpoint == "pages":
            pages["p"] = {"id": "p", "archived": False, "in_trash": False}
            return pages["p"]
        return pages.get("p", {"archived": False, "in_trash": False})

    monkeypatch.setattr(notion_sync, "notion_request", request)
    result = notion_sync.sync(token="token", stores=_stores(), id_map=_id_map())
    raw = (tmp_path / "_english" / "notion_sync_checkpoint.json").read_text()
    assert "CANARY" not in json.dumps(result) + raw
