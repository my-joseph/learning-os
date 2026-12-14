from __future__ import annotations

import copy
import json
import urllib.request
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


def test_scoped_sync_filters_to_one_unit_and_empty_scope_never_loads_live_dependencies(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    stores = _stores(writing=True)
    scoped = notion_sync.sync(
        dry_run=True, stores=stores, id_map=_id_map(), unit_code="ENG-T01-C01-U04", skill_channel="reading"
    )
    assert scoped["totalCount"] == 1
    assert (
        notion_sync.sync(dry_run=True, stores=stores, id_map=_id_map(), unit_code="review", skill_channel="writing")[
            "totalCount"
        ]
        == 0
    )

    def unexpected(*_args, **_kwargs):
        raise AssertionError("live sync dependency called for an empty scoped projection")

    monkeypatch.setattr(notion_sync, "load_env", unexpected)
    monkeypatch.setattr(notion_sync, "require_token", unexpected)
    monkeypatch.setattr(notion_sync, "notion_request", unexpected)
    empty = notion_sync.sync(
        dry_run=False, stores=stores, id_map=_id_map(), unit_code="ENG-T01-C01-U01", skill_channel="reading"
    )
    assert empty["totalCount"] == 0 and empty["failedCount"] == 0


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
            page = {"id": "11111111-1111-4111-8111-111111111111", "archived": False, "in_trash": False}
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
            pages["22222222-2222-4222-8222-222222222222"] = {
                "id": "22222222-2222-4222-8222-222222222222",
                "archived": False,
                "in_trash": False,
            }
            return pages["22222222-2222-4222-8222-222222222222"]
        return pages.get("22222222-2222-4222-8222-222222222222", {"archived": False, "in_trash": False})

    monkeypatch.setattr(notion_sync, "notion_request", request)
    canary_map = {
        "ENG-T01": {"id": "topic", "title": "CANARY_TOPIC_TITLE"},
        "ENG-T01-C01": {"id": "chapter", "title": "CANARY_CHAPTER_TITLE"},
        "ENG-T01-C01-U04": {"id": "unit", "title": "CANARY_UNIT_TITLE"},
    }
    result = notion_sync.sync(token="CANARY_SECRET_TOKEN", stores=_stores(), id_map=canary_map)
    raw = (tmp_path / "_english" / "notion_sync_checkpoint.json").read_text()
    assert "CANARY" not in json.dumps(result) + raw


class _FakeResp:
    def __init__(self, body: dict):
        self._raw = json.dumps(body).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_lost_response_reconciles_without_duplicate_create(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "token"})
    monkeypatch.setattr("notion_sync.client.time.sleep", lambda _s: None)
    server_pages: list[dict] = []
    post_pages_calls = 0

    def fake_urlopen(req, context=None, timeout=None):
        nonlocal post_pages_calls
        method = req.get_method()
        url = req.full_url
        if method == "GET" and f"/databases/{notion_sync.DRILLS_DB}" in url:
            return _FakeResp(_schema())
        if method == "POST" and f"/databases/{notion_sync.DRILLS_DB}/query" in url:
            return _FakeResp({"results": list(server_pages), "has_more": False})
        if method == "POST" and url.endswith("/v1/pages"):
            post_pages_calls += 1
            page = {
                "id": f"33333333-3333-4333-8333-00000000000{post_pages_calls}",
                "archived": False,
                "in_trash": False,
            }
            server_pages.append(page)
            # Simulate lost response after Notion created the page on attempt 1
            raise TimeoutError("simulated lost response")
        raise AssertionError((method, url))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    result = notion_sync.sync(token="token", stores=_stores(), id_map=_id_map())
    assert result["createdCount"] == 1
    assert result["failedCount"] == 0
    assert post_pages_calls == 1
    assert len(server_pages) == 1
    ckpt = json.loads((tmp_path / "_english" / "notion_sync_checkpoint.json").read_text(encoding="utf-8"))
    assert ckpt["rows"]["ENG-PRAC-ENG-T01-C01-U04-READING"]["pageId"] == "33333333-3333-4333-8333-000000000001"


def test_trashed_and_404_cached_pages_recover_cleanly(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "token"})

    # Case 1: cached page returns HTTP 400 archived on PATCH and query is empty -> recreates
    stores = _stores()
    calls_1: list[tuple[str, str]] = []

    def req_case1(method, endpoint, token, payload=None):
        calls_1.append((method, endpoint))
        if method == "GET" and endpoint.startswith("databases/"):
            return _schema()
        if method == "GET" and endpoint == "pages/44444444-4444-4444-8444-444444444444":
            return {"id": "44444444-4444-4444-8444-444444444444", "archived": False, "in_trash": False}
        if method == "PATCH" and endpoint == "pages/44444444-4444-4444-8444-444444444444":
            raise RuntimeError(
                "HTTP 400 on PATCH pages/44444444-4444-4444-8444-444444444444: Can't edit block that is archived"
            )
        if method == "POST" and endpoint.startswith("databases/"):
            return {"results": [], "has_more": False}
        if method == "POST" and endpoint == "pages":
            return {"id": "55555555-5555-4555-8555-555555555555", "archived": False, "in_trash": False}
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", req_case1)
    notion_sync._save_checkpoint(
        {
            "ENG-PRAC-ENG-T01-C01-U04-READING": {
                "pageId": "44444444-4444-4444-8444-444444444444",
                "payloadHash": "0" * 64,
                "lastAttemptDate": "2026-12-14",
                "syncedAt": "2026-12-14T00:00:00+00:00",
                "schemaVersion": 1,
            }
        }
    )
    res1 = notion_sync.sync(token="token", stores=stores, id_map=_id_map())
    assert res1["createdCount"] == 1 and res1["failedCount"] == 0
    ckpt1 = notion_sync._load_checkpoint()
    assert ckpt1["ENG-PRAC-ENG-T01-C01-U04-READING"]["pageId"] == "55555555-5555-4555-8555-555555555555"

    # Case 2: cached page raises HTTP 404 on PATCH, query finds active fallback page -> actually PATCHes fallback
    calls_2: list[tuple[str, str]] = []

    def req_case2(method, endpoint, token, payload=None):
        calls_2.append((method, endpoint))
        if method == "GET" and endpoint.startswith("databases/"):
            return _schema()
        if method == "GET" and endpoint == "pages/55555555-5555-4555-8555-555555555555":
            return {"id": "55555555-5555-4555-8555-555555555555", "archived": False, "in_trash": False}
        if method == "PATCH" and endpoint == "pages/55555555-5555-4555-8555-555555555555":
            raise RuntimeError("HTTP 404 on PATCH pages/55555555-5555-4555-8555-555555555555: not found")
        if method == "POST" and endpoint.startswith("databases/"):
            return {
                "results": [{"id": "66666666-6666-4666-8666-666666666666", "archived": False, "in_trash": False}],
                "has_more": False,
            }
        if method == "PATCH" and endpoint == "pages/66666666-6666-4666-8666-666666666666":
            return {"id": "66666666-6666-4666-8666-666666666666", "archived": False, "in_trash": False}
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", req_case2)
    res2 = notion_sync.sync(token="token", stores=stores, id_map=_id_map(), force=True)
    assert res2["updatedCount"] == 1 and res2["failedCount"] == 0
    assert ("PATCH", "pages/66666666-6666-4666-8666-666666666666") in calls_2
    assert (
        notion_sync._load_checkpoint()["ENG-PRAC-ENG-T01-C01-U04-READING"]["pageId"]
        == "66666666-6666-4666-8666-666666666666"
    )


def test_combined_reading_writing_partial_failure_and_selective_retry(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "token"})
    fail_writing = True
    created_ids: list[str] = []

    def request(method, endpoint, token, payload=None):
        if method == "GET" and endpoint.startswith("databases/"):
            return _schema()
        if method == "POST" and endpoint.startswith("databases/"):
            return {"results": [], "has_more": False}
        if method == "POST" and endpoint == "pages":
            did = payload["properties"]["Drill ID"]["rich_text"][0]["text"]["content"]
            if did.endswith("-WRITING") and fail_writing:
                raise RuntimeError("HTTP 500 on POST pages")
            created_ids.append(did)
            return {
                "id": (
                    "77777777-7777-4777-8777-777777777771"
                    if did.endswith("-READING")
                    else "77777777-7777-4777-8777-777777777772"
                ),
                "archived": False,
                "in_trash": False,
            }
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", request)
    stores = _stores(writing=True)
    first = notion_sync.sync(token="token", stores=stores, id_map=_id_map())
    assert first["totalCount"] == 2
    assert first["createdCount"] == 1
    assert first["failedCount"] == 1
    assert first["failedSteps"] == ["ENG-PRAC-ENG-T01-C01-U04-WRITING"]

    fail_writing = False
    created_ids.clear()
    second = notion_sync.sync(token="token", stores=stores, id_map=_id_map())
    assert second["skippedCount"] == 1
    assert second["createdCount"] == 1
    assert second["failedCount"] == 0
    assert created_ids == ["ENG-PRAC-ENG-T01-C01-U04-WRITING"]


def test_deadline_short_circuits_remaining_rows(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "token"})
    calls: list[tuple[str, str]] = []
    remaining_values = iter([10.0, 0.0])

    monkeypatch.setattr(notion_sync, "remaining_sync_seconds", lambda: next(remaining_values, 0.0))

    def request(method, endpoint, token, payload=None):
        calls.append((method, endpoint))
        if method == "GET" and endpoint.startswith("databases/"):
            return _schema()
        if method == "POST" and endpoint.startswith("databases/"):
            raise TimeoutError("Notion sync deadline exceeded")
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", request)
    res = notion_sync.sync(token="token", deadline_s=10.0, stores=_stores(writing=True), id_map=_id_map())
    assert res["failedCount"] == 2
    # Row 1 ran query once; Row 2 was short-circuited before issuing any Notion call
    query_calls = [c for c in calls if c[0] == "POST" and "query" in c[1]]
    assert len(query_calls) == 1


def test_cli_dry_run_json_is_counts_only_and_exit_code_reflects_failures(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setenv("NOTION_TOKEN", "CANARY_SECRET_TOKEN")
    monkeypatch.setattr(notion_sync, "load_projection_stores", lambda: _stores())
    monkeypatch.setattr(
        notion_sync, "notion_request", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("no writes"))
    )
    assert notion_sync.main(["--dry-run", "--json"]) == 0
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert parsed["dryRun"] is True and parsed["totalCount"] == 1
    assert "CANARY" not in out

    monkeypatch.setattr(
        notion_sync,
        "sync",
        lambda **kw: {
            "totalCount": 1,
            "createdCount": 0,
            "updatedCount": 0,
            "skippedCount": 0,
            "failedCount": 1,
            "failedSteps": ["ENG-PRAC-ENG-T01-C01-U04-READING"],
            "dryRun": False,
        },
    )
    assert notion_sync.main(["--json"]) == 1


@pytest.mark.parametrize(
    "bad_page_id",
    [
        "CANARY secret learner text",
        "../escape",
        "page-123",
        "11111111-1111-4111-8111-11111111111",
        "11111111-1111-4111-8111-11111111111g",
    ],
)
def test_checkpoint_rejects_non_uuid_and_text_bearing_page_id(monkeypatch, tmp_path, bad_page_id):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "token"})
    path = tmp_path / "_english" / "notion_sync_checkpoint.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "rows": {
                    "ENG-PRAC-ENG-T01-C01-U04-READING": {
                        "pageId": bad_page_id,
                        "payloadHash": "a" * 64,
                        "lastAttemptDate": "2026-12-14",
                        "syncedAt": "2026-12-14T00:00:00+00:00",
                        "schemaVersion": 1,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        notion_sync._load_checkpoint()

    calls = []

    def request(method, endpoint, token, payload=None):
        calls.append((method, endpoint))
        if method == "GET" and endpoint.startswith("databases/"):
            return _schema()
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", request)
    with pytest.raises(ValueError):
        notion_sync.sync(token="token", stores=_stores(), id_map=_id_map())
    assert not any(ep.startswith("pages") for _m, ep in calls)


def test_cli_paired_scope_and_sanitized_json_errors(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)
    monkeypatch.delenv("LEARNINGOS_PILOT", raising=False)

    assert notion_sync.main(["--unit", "ENG-T01-C01-U01", "--json"]) == 2
    assert json.loads(capsys.readouterr().out) == {"error": "bad_request"}

    assert notion_sync.main(["--channel", "reading", "--json"]) == 2
    assert json.loads(capsys.readouterr().out) == {"error": "bad_request"}

    monkeypatch.setattr(notion_sync, "load_projection_stores", lambda: _stores())
    for argv, leak in (
        (["--unit", "bad_canary", "--channel", "reading", "--json"], "bad_canary"),
        (["--unit", "ENG-T01-C01-U04", "--channel", "speaking_canary", "--json"], "speaking_canary"),
    ):
        assert notion_sync.main(argv) == 2
        raw_out = capsys.readouterr().out
        assert json.loads(raw_out) == {"error": "bad_request"}
        assert leak not in raw_out

    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    monkeypatch.setattr(notion_sync, "load_env", lambda: {})
    assert notion_sync.main(["--unit", "ENG-T01-C01-U04", "--channel", "reading", "--json"]) == 2
    assert json.loads(capsys.readouterr().out) == {"error": "missing_token"}

    monkeypatch.setattr(notion_sync, "load_env", lambda: {"NOTION_TOKEN": "CANARY_SECRET_TOKEN"})
    monkeypatch.setattr(notion_sync, "notion_request", lambda *a, **kw: {"properties": {}})
    assert notion_sync.main(["--unit", "ENG-T01-C01-U04", "--channel", "reading", "--json"]) == 2
    err_out = capsys.readouterr().out
    assert json.loads(err_out) == {"error": "schema_mismatch"}
    assert "CANARY_SECRET_TOKEN" not in err_out

    def _corrupt():
        raise ValueError("unified results store is corrupt")

    monkeypatch.setattr(notion_sync, "load_projection_stores", _corrupt)
    assert notion_sync.main(["--unit", "ENG-T01-C01-U04", "--channel", "reading", "--json"]) == 2
    assert json.loads(capsys.readouterr().out) == {"error": "corrupt_store"}


def test_self_checked_only_checks_validation_and_projection_sync(monkeypatch, tmp_path):
    from english_engine import unified_items, unified_review, unified_session

    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    monkeypatch.setattr(
        unified_items,
        "SERVED_RESPONSE_FORMS",
        unified_items.SERVED_RESPONSE_FORMS | {unified_items.GUIDED_FORM},
    )
    _archetypes, _known, bank_items = unified_session._load_bank_context()
    guided = next(it for it in bank_items if unified_items.is_guided(it))
    unit_code = guided["unitCode"]
    iid = guided["itemId"]
    sid = "s_5555555555555555"
    unified_session.save_session_store(
        {
            "version": 1,
            "sessions": {
                f"{unit_code}:writing": {
                    "sessionId": sid,
                    "unitCode": unit_code,
                    "skillChannel": "writing",
                    "date": "2026-12-14",
                    "seed": "seed",
                    "itemIds": [iid],
                    "cursor": 0,
                    "answered": {},
                }
            },
            "recentItemIds": [],
        }
    )
    unified_results.save_store({"version": 1, "attempts": [], "compacted": {"byAxis": {}, "byArchetypeChannel": {}}})
    unified_review.save_store({"version": 1, "entries": [], "applied": []})

    rubric_len = len(guided["rubric"])
    for kwargs in (
        {"checks": [1] * rubric_len},
        {"checks": ["yes"] * rubric_len},
        {"checks": [True]},
        {"checks": [True] * rubric_len, "answer_val": "no text allowed"},
    ):
        with pytest.raises(unified_session.BridgeError) as exc_info:
            unified_session.answer(sid, iid, today="2026-12-14", **kwargs)
        assert exc_info.value.code == "bad_request"

    valid_checks = [True] + [False] * (rubric_len - 1)
    first = unified_session.answer(sid, iid, today="2026-12-14", checks=valid_checks)
    assert first["outcome"] == "self_checked"
    assert first["sessionSummary"]["selfCheckedCount"] == 1
    assert first["sessionSummary"]["correctCount"] == 0
    assert first["sessionSummary"]["incorrectCount"] == 0
    replay = unified_session.answer(sid, iid, today="2026-12-14", checks=valid_checks)
    assert replay["idempotentReplay"] is True
    assert len(unified_results.load_store()["attempts"]) == 1

    created = []

    def request(method, endpoint, token, payload=None):
        if method == "GET" and endpoint.startswith("databases/"):
            return _schema()
        if method == "POST" and endpoint.endswith("/query"):
            return {"results": [], "has_more": False}
        if method == "POST" and endpoint == "pages":
            created.append(payload)
            return {"id": "11111111-1111-4111-8111-111111111111"}
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", request)
    summary = notion_sync.sync(token="token", id_map=_id_map(), unit_code=unit_code, skill_channel="writing")
    assert summary["createdCount"] == 1 and summary["failedCount"] == 0
    props = created[0]["properties"]
    assert props["Score"]["number"] == 0
    assert props["Max Score"]["number"] == 0
    assert props["Practice Status"]["select"]["name"] == "Ready"
    summary_text = props["Diverged Steps Summary"]["rich_text"][0]["text"]["content"]
    assert "self_checked: 1" in summary_text


def test_combined_sync_partial_failure_records_checkpoint_and_retries_only_failed(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    stores = _stores(writing=True)
    writing_attempts = {"count": 0}
    seen_creates = []

    def request(method, endpoint, token, payload=None):
        if method == "GET" and endpoint.startswith("databases/"):
            return _schema()
        if method == "POST" and endpoint.endswith("/query"):
            return {"results": [], "has_more": False}
        if method == "POST" and endpoint == "pages":
            drill_id = payload["properties"]["Drill ID"]["rich_text"][0]["text"]["content"]
            seen_creates.append(drill_id)
            if drill_id.endswith("-WRITING"):
                writing_attempts["count"] += 1
                if writing_attempts["count"] == 1:
                    raise RuntimeError("HTTP 502 Bad Gateway")
                return {"id": "22222222-2222-4222-8222-222222222222"}
            return {"id": "11111111-1111-4111-8111-111111111111"}
        raise AssertionError((method, endpoint))

    monkeypatch.setattr(notion_sync, "notion_request", request)
    first = notion_sync.sync(token="token", stores=stores, id_map=_id_map())
    assert first["createdCount"] == 1
    assert first["failedCount"] == 1
    assert first["failedSteps"] == ["ENG-PRAC-ENG-T01-C01-U04-WRITING"]

    second = notion_sync.sync(token="token", stores=stores, id_map=_id_map())
    assert second["skippedCount"] == 1
    assert second["createdCount"] == 1
    assert second["failedCount"] == 0
    assert seen_creates == [
        "ENG-PRAC-ENG-T01-C01-U04-READING",
        "ENG-PRAC-ENG-T01-C01-U04-WRITING",
        "ENG-PRAC-ENG-T01-C01-U04-WRITING",
    ]
