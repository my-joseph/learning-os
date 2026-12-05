"""Notion client behavior (fully mocked: no network, no Notion writes)."""

import io
import json
import urllib.error

import pytest

from notion_sync import client as notion_client
from notion_sync.client import load_env, notion_request


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_load_env_parses_comments_and_values(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# c\nNOTION_TOKEN=abc=def\n\nBAD LINE\nX = y \n", encoding="utf-8")
    assert load_env(str(f)) == {"NOTION_TOKEN": "abc=def", "X": "y"}


def test_load_env_missing_file_is_empty(tmp_path):
    assert load_env(str(tmp_path / "nope")) == {}


def test_request_sends_headers_and_json(monkeypatch):
    seen = {}

    def fake_urlopen(req, context=None, timeout=None):
        seen["url"], seen["method"] = req.full_url, req.get_method()
        seen["auth"] = req.get_header("Authorization")
        seen["body"] = json.loads(req.data)
        return FakeResp(b'{"ok": true}')

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", fake_urlopen)
    assert notion_request("POST", "pages", "tok", {"a": 1}) == {"ok": True}
    assert seen == {"url": "https://api.notion.com/v1/pages", "method": "POST", "auth": "Bearer tok", "body": {"a": 1}}


def test_request_retries_then_succeeds(monkeypatch):
    calls = {"n": 0}
    monkeypatch.setattr(notion_client.time, "sleep", lambda s: None)

    def flaky(req, context=None, timeout=None):
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionResetError()
        return FakeResp(b"{}")

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", flaky)
    assert notion_request("GET", "x", "t") == {}
    assert calls["n"] == 3


def test_deadline_clamps_request_timeout(monkeypatch):
    seen = []

    def fake_urlopen(req, context=None, timeout=None):
        seen.append(timeout)
        return FakeResp(b"{}")

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", fake_urlopen)
    with notion_client.sync_deadline(0.05):
        assert notion_request("GET", "x", "t") == {}
    assert 0 < seen[0] <= 0.05


def test_deadline_prevents_backoff_past_remaining_budget(monkeypatch):
    sleeps = []

    def failing(req, context=None, timeout=None):
        raise ConnectionResetError()

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", failing)
    monkeypatch.setattr(notion_client.time, "sleep", sleeps.append)
    with notion_client.sync_deadline(0.05), pytest.raises(TimeoutError, match="deadline exceeded"):
        notion_request("GET", "x", "t")
    assert sleeps == []


def test_deadline_caps_retries_and_rejects_long_retry_after(monkeypatch):
    calls = []
    sleeps = []

    def rate_limited(req, context=None, timeout=None):
        calls.append(timeout)
        raise urllib.error.HTTPError(
            req.full_url,
            429,
            "rate limited",
            {"Retry-After": "60"},
            io.BytesIO(b"busy"),
        )

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", rate_limited)
    monkeypatch.setattr(notion_client.time, "sleep", sleeps.append)
    with notion_client.sync_deadline(0.05), pytest.raises(TimeoutError, match="deadline exceeded"):
        notion_request("GET", "x", "t")
    assert len(calls) == 1
    assert sleeps == []


def test_deadline_limits_transient_retries_to_four(monkeypatch):
    calls = []

    def failing(req, context=None, timeout=None):
        calls.append(timeout)
        raise ConnectionResetError()

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", failing)
    monkeypatch.setattr(notion_client.time, "sleep", lambda _seconds: None)
    with notion_client.sync_deadline(10), pytest.raises(ConnectionResetError):
        notion_request("GET", "x", "t")
    assert len(calls) == 4


def test_request_http_error_after_retries_raises_runtime_error(monkeypatch):
    monkeypatch.setattr(notion_client.time, "sleep", lambda s: None)

    def boom(req, context=None, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(b"nope"))

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", boom)
    with pytest.raises(RuntimeError, match="HTTP 400"):
        notion_request("GET", "x", "t", max_retries=2)


def test_archived_scripts_keep_their_import_path(monkeypatch):
    # Archived scripts run as `python3 archive/<script>.py`, so archive/ is on sys.path and they
    # import `apply_rules_and_test_pages`; it must hand them the live client and block helpers.
    import os
    import sys

    from notion_sync import blocks

    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(os.path.dirname(__file__)), "archive"))
    sys.modules.pop("apply_rules_and_test_pages", None)
    import apply_rules_and_test_pages as a

    assert a.notion_request is notion_request and a.load_env is load_env
    assert a.parse_rt is blocks.parse_rt and a.callout_block is blocks.callout_block


def test_worktree_reads_main_checkout_env(tmp_path, monkeypatch):
    main = tmp_path / "main"
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    (main / ".env").write_text("NOTION_TOKEN=from-main\n", encoding="utf-8")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n", encoding="utf-8")
    monkeypatch.chdir(wt)
    assert load_env() == {"NOTION_TOKEN": "from-main"}
    (wt / ".env").write_text("NOTION_TOKEN=local\n", encoding="utf-8")
    assert load_env() == {"NOTION_TOKEN": "local"}, "a worktree's own .env still wins"


def test_plain_checkout_without_env_is_empty(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    assert load_env() == {}


def test_append_blocks_batches_up_to_100(monkeypatch):
    batches = []

    def fake_request(method, endpoint, token, payload=None):
        batches.append((method, endpoint, len(payload["children"])))
        return {"results": [{"id": f"b-{len(batches)}-{i}"} for i in range(len(payload["children"]))]}

    monkeypatch.setattr(notion_client, "notion_request", fake_request)
    blocks = [{"type": "divider", "divider": {}} for _ in range(250)]
    created = notion_client.append_blocks("page-1", blocks, "tok")
    assert batches == [
        ("PATCH", "blocks/page-1/children", 100),
        ("PATCH", "blocks/page-1/children", 100),
        ("PATCH", "blocks/page-1/children", 50),
    ]
    assert len(created) == 250


def test_delete_blocks_runs_concurrently_under_deadline(monkeypatch):
    import threading

    seen_threads = set()
    lock = threading.Lock()

    def slow_delete(method, endpoint, token, payload=None):
        import time

        with lock:
            seen_threads.add(threading.get_ident())
        time.sleep(0.05)
        return {}

    monkeypatch.setattr(notion_client, "notion_request", slow_delete)
    with notion_client.sync_deadline(5.0):
        failed = notion_client.delete_blocks([f"b-{i}" for i in range(10)], "tok", "test")
    assert failed == []
    assert len(seen_threads) > 1


def test_429_storm_with_long_retry_after_fails_fast_under_deadline(monkeypatch):
    sleeps = []
    calls = []

    def storm(req, context=None, timeout=None):
        calls.append(timeout)
        raise urllib.error.HTTPError(
            req.full_url,
            429,
            "rate limited",
            {"Retry-After": "30"},
            io.BytesIO(b"busy"),
        )

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", storm)
    monkeypatch.setattr(notion_client.time, "sleep", sleeps.append)
    with notion_client.sync_deadline(75.0), pytest.raises(TimeoutError, match="deadline exceeded"):
        notion_request("GET", "pages/p1", "tok")
    assert len(calls) == 1
    assert sleeps == []


def test_429_storm_stays_within_deadline(monkeypatch):
    import time

    def storm(req, context=None, timeout=None):
        raise urllib.error.HTTPError(
            req.full_url,
            429,
            "rate limited",
            {"Retry-After": "0.15"},
            io.BytesIO(b"busy"),
        )

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", storm)
    t0 = time.monotonic()
    with notion_client.sync_deadline(0.4), pytest.raises(TimeoutError, match="deadline exceeded"):
        notion_request("GET", "pages/p1", "tok")
    elapsed = time.monotonic() - t0
    assert elapsed < 0.8


def test_append_blocks_lost_response_after_apply_does_not_duplicate(monkeypatch):
    import copy

    server_blocks: list[dict] = [{"id": "anc-1", "type": "divider", "divider": {}, "has_children": False}]
    patch_calls = 0
    get_calls = 0
    next_id = 1

    def fake_urlopen(req, context=None, timeout=None):
        nonlocal patch_calls, get_calls, next_id
        method = req.get_method()
        if method == "PATCH" and "/children" in req.full_url:
            patch_calls += 1
            payload = json.loads(req.data)
            created = []
            for ch in payload["children"]:
                item = copy.deepcopy(ch)
                item["id"] = f"srv-{next_id}"
                item["last_edited_time"] = "2026-12-05T10:00:00.000Z"
                item["has_children"] = False
                next_id += 1
                created.append(item)
            after = payload.get("after")
            if after:
                idx = next(i for i, b in enumerate(server_blocks) if b["id"] == after)
                for off, item in enumerate(created, 1):
                    server_blocks.insert(idx + off, item)
            else:
                server_blocks.extend(created)
            # Server applied the batch, then the response was lost!
            raise ConnectionResetError("connection reset after server applied")
        if method == "GET" and "/children" in req.full_url:
            get_calls += 1
            return FakeResp(json.dumps({"results": copy.deepcopy(server_blocks), "has_more": False}).encode("utf-8"))
        raise AssertionError(f"Unexpected call: {method} {req.full_url}")

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(notion_client.time, "sleep", lambda _s: None)
    new_blocks = [
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": "First"}}]},
        },
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": "Second"}}]},
        },
    ]
    created = notion_client.append_blocks("page-1", new_blocks, "tok", after_id="anc-1")
    assert patch_calls == 1, "lost response after apply must not replay PATCH"
    assert get_calls == 1
    assert [b["id"] for b in created] == ["srv-1", "srv-2"]
    assert [b["id"] for b in server_blocks] == ["anc-1", "srv-1", "srv-2"]


def test_append_blocks_lost_before_apply_retries_missing_only(monkeypatch):
    import copy

    server_blocks: list[dict] = [{"id": "anc-1", "type": "divider", "divider": {}, "has_children": False}]
    patch_calls = 0
    get_calls = 0
    next_id = 1

    def fake_urlopen(req, context=None, timeout=None):
        nonlocal patch_calls, get_calls, next_id
        method = req.get_method()
        if method == "PATCH" and "/children" in req.full_url:
            patch_calls += 1
            if patch_calls == 1:
                raise TimeoutError("timed out before server applied")
            payload = json.loads(req.data)
            created = []
            for ch in payload["children"]:
                item = copy.deepcopy(ch)
                item["id"] = f"srv-{next_id}"
                next_id += 1
                created.append(item)
            after = payload.get("after")
            if after:
                idx = next(i for i, b in enumerate(server_blocks) if b["id"] == after)
                for off, item in enumerate(created, 1):
                    server_blocks.insert(idx + off, item)
            else:
                server_blocks.extend(created)
            return FakeResp(json.dumps({"results": created}).encode("utf-8"))
        if method == "GET" and "/children" in req.full_url:
            get_calls += 1
            return FakeResp(json.dumps({"results": copy.deepcopy(server_blocks), "has_more": False}).encode("utf-8"))
        raise AssertionError(f"Unexpected call: {method} {req.full_url}")

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(notion_client.time, "sleep", lambda _s: None)
    new_blocks = [
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": "Only once"}}]},
        },
    ]
    created = notion_client.append_blocks("page-1", new_blocks, "tok", after_id="anc-1")
    assert patch_calls == 2
    assert get_calls == 1
    assert [b["id"] for b in created] == ["srv-1"]
    assert len(server_blocks) == 2


def test_append_blocks_identical_full_replace_lost_before_apply(monkeypatch):
    import copy

    old_block = {
        "id": "old-1",
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": [{"type": "text", "text": {"content": "Same content"}}]},
    }
    server_blocks: list[dict] = [copy.deepcopy(old_block)]
    patch_calls = 0

    def fake_urlopen(req, context=None, timeout=None):
        nonlocal patch_calls
        method = req.get_method()
        if method == "GET" and "/children" in req.full_url:
            return FakeResp(json.dumps({"results": copy.deepcopy(server_blocks), "has_more": False}).encode("utf-8"))
        if method == "PATCH" and "/children" in req.full_url:
            patch_calls += 1
            if patch_calls == 1:
                raise ConnectionResetError("lost before apply")
            payload = json.loads(req.data)
            created = [{**copy.deepcopy(ch), "id": "new-1"} for ch in payload["children"]]
            server_blocks.extend(created)
            return FakeResp(json.dumps({"results": created}).encode("utf-8"))
        if method == "DELETE" and req.full_url.endswith("/blocks/old-1"):
            server_blocks[:] = [b for b in server_blocks if b["id"] != "old-1"]
            return FakeResp(b'{"id":"old-1","archived":true}')
        raise AssertionError(f"Unexpected call: {method} {req.full_url}")

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(notion_client.time, "sleep", lambda _s: None)
    new_blocks = [
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": "Same content"}}]},
        }
    ]
    failed = notion_client.replace_page_content("page-1", new_blocks, "tok")
    assert failed == []
    assert patch_calls == 2, "must not confuse existing old-1 with newly appended block"
    assert [b["id"] for b in server_blocks] == ["new-1"]


def test_append_blocks_429_retries_without_get_and_400_fails_fast(monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_urlopen(req, context=None, timeout=None):
        method = req.get_method()
        calls.append((method, req.full_url))
        if "page-400" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 400, "bad request", {}, io.BytesIO(b"bad"))
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                req.full_url, 429, "rate limited", {"Retry-After": "0.01"}, io.BytesIO(b"busy")
            )
        return FakeResp(json.dumps({"results": [{"id": "b-1"}]}).encode("utf-8"))

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(notion_client.time, "sleep", lambda _s: None)
    blk = [{"object": "block", "type": "divider", "divider": {}}]
    created = notion_client.append_blocks("page-429", blk, "tok")
    assert [b["id"] for b in created] == ["b-1"]
    assert len(calls) == 2 and all(m == "PATCH" for m, _ in calls)

    calls.clear()
    with pytest.raises(RuntimeError, match="HTTP 400"):
        notion_client.append_blocks("page-400", blk, "tok")
    assert len(calls) == 1
