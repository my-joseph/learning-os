"""Notion client behavior (fully mocked: no network, no Notion writes)."""

import http.client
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


@pytest.mark.parametrize(("budget", "retry_after"), [(0.05, 60), (12.05, 12), (55, 90)])
def test_deadline_rejects_retry_after_without_room_for_request(monkeypatch, budget, retry_after):
    calls = []
    sleeps = []

    def rate_limited(req, context=None, timeout=None):
        calls.append(timeout)
        raise urllib.error.HTTPError(
            req.full_url,
            429,
            "rate limited",
            {"Retry-After": str(retry_after)},
            io.BytesIO(b"busy"),
        )

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", rate_limited)
    monkeypatch.setattr(notion_client.time, "sleep", sleeps.append)
    with notion_client.sync_deadline(budget), pytest.raises(TimeoutError, match="deadline exceeded"):
        notion_client.append_blocks("p1", [{"type": "divider", "divider": {}}], "tok", known_ids=[])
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
    notion_client.append_blocks("page-1", blocks, "tok", known_ids=[])
    assert batches == [
        ("PATCH", "blocks/page-1/children", 100),
        ("PATCH", "blocks/page-1/children", 100),
        ("PATCH", "blocks/page-1/children", 50),
    ]


def test_delete_blocks_runs_concurrently_under_deadline(monkeypatch):
    import threading
    import time

    seen_threads = set()
    seen_deadlines = []
    lock = threading.Lock()

    def slow_delete(method, endpoint, token, payload=None):
        with lock:
            seen_threads.add(threading.get_ident())
            seen_deadlines.append(notion_client.remaining_sync_seconds())
        time.sleep(0.05)
        return {}

    monkeypatch.setattr(notion_client, "notion_request", slow_delete)
    with notion_client.sync_deadline(5.0):
        failed = notion_client.delete_blocks([f"b-{i}" for i in range(10)], "tok", "test")
    assert failed == []
    assert len(seen_threads) > 1
    assert all(rem is not None and 0 < rem <= 5.0 for rem in seen_deadlines)


def test_slow_committed_append_is_sent_once_as_on_main(monkeypatch):
    now = 0.0
    timeouts = []
    committed = []
    blocks = [{"type": "divider", "divider": {}}]

    def sleep(seconds):
        nonlocal now
        now += seconds

    def slow_first_write(req, context=None, timeout=None):
        assert req.get_method() == "PATCH" and req.full_url.endswith("/blocks/p1/children")
        timeouts.append(timeout)
        committed.extend(json.loads(req.data)["children"])
        if len(timeouts) == 1:
            sleep(min(20, timeout))
            if timeout < 20:
                raise TimeoutError("socket timed out after the write committed")
        return FakeResp(b"{}")

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", slow_first_write)
    monkeypatch.setattr(notion_client.time, "monotonic", lambda: now)
    monkeypatch.setattr(notion_client.time, "sleep", sleep)
    with notion_client.sync_deadline(75):
        notion_client.append_blocks("p1", blocks, "tok", known_ids=[])
    assert timeouts == [30.0]
    assert committed == blocks
    assert now == 20


def test_incomplete_read_after_commit_is_surfaced_without_retry_as_on_main(monkeypatch):
    committed = []
    blocks = [{"type": "divider", "divider": {}}]
    error = http.client.IncompleteRead(b"{", 1)

    class IncompleteResponse(FakeResp):
        def read(self):
            raise error

    def write(req, context=None, timeout=None):
        assert req.get_method() == "PATCH" and req.full_url.endswith("/blocks/p1/children")
        committed.extend(json.loads(req.data)["children"])
        return IncompleteResponse() if len(committed) == 1 else FakeResp(b"{}")

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", write)
    monkeypatch.setattr(notion_client.time, "sleep", lambda _seconds: None)
    with notion_client.sync_deadline(75), pytest.raises(http.client.IncompleteRead) as exc:
        notion_client.append_blocks("p1", blocks, "tok", known_ids=[])
    assert exc.value is error
    assert committed == blocks


@pytest.mark.parametrize("retry_after", [12, 65])
def test_retry_after_fits_budget_and_preserves_main_call_count(monkeypatch, retry_after):
    sleeps = []
    calls = []

    def once_rate_limited(req, context=None, timeout=None):
        calls.append(req.get_method())
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                req.full_url, 429, "rate limited", {"Retry-After": str(retry_after)}, io.BytesIO(b"busy")
            )
        return FakeResp(b"{}")

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", once_rate_limited)
    monkeypatch.setattr(notion_client.time, "monotonic", lambda: sum(sleeps))
    monkeypatch.setattr(notion_client.time, "sleep", sleeps.append)
    with notion_client.sync_deadline(75):
        notion_client.append_blocks("p1", [{"type": "divider", "divider": {}}], "tok", known_ids=[])
    assert calls == ["PATCH", "PATCH"]
    assert sleeps == [retry_after]


def test_invalid_negative_retry_after_does_not_retry_as_on_main(monkeypatch):
    sleeps = []
    calls = []

    def rate_limited(req, context=None, timeout=None):
        calls.append(timeout)
        raise urllib.error.HTTPError(req.full_url, 429, "rate limited", {"Retry-After": "-1"}, io.BytesIO(b"busy"))

    def fake_sleep(seconds):
        sleeps.append(seconds)
        if seconds < 0:
            raise ValueError("sleep length must be non-negative")

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", rate_limited)
    monkeypatch.setattr(notion_client.time, "sleep", fake_sleep)
    with notion_client.sync_deadline(75), pytest.raises(ValueError, match="non-negative"):
        notion_client.append_blocks("p1", [{"type": "divider", "divider": {}}], "tok", known_ids=[])
    assert len(calls) == 1
    assert sleeps == [-1]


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


def test_upload_svg_clamps_timeout_to_sync_deadline(monkeypatch):
    from notion_sync import figures as nf

    seen_timeouts = []

    def fake_urlopen(req, context=None, timeout=None):
        seen_timeouts.append(timeout)
        if req.full_url.endswith("/file_uploads"):
            return FakeResp(b'{"id": "f1", "upload_url": "https://api.notion.com/v1/file_uploads/f1/send"}')
        return FakeResp(b'{"status": "uploaded"}')

    monkeypatch.setattr(notion_client.urllib.request, "urlopen", fake_urlopen)

    with notion_client.sync_deadline(75):
        assert nf.upload_svg("<svg/>", "a.svg", "tok") == "f1"
    assert seen_timeouts == [30.0, 60.0]
    seen_timeouts.clear()

    with notion_client.sync_deadline(0.5):
        assert nf.upload_svg("<svg/>", "a.svg", "tok") == "f1"
    assert len(seen_timeouts) == 2
    assert all(0 < t <= 0.5 for t in seen_timeouts)

    with notion_client.sync_deadline(0.0), pytest.raises(TimeoutError, match="deadline exceeded"):
        nf.upload_svg("<svg/>", "a.svg", "tok")
