"""Ambiguous Notion writes are reconciled, never replayed blindly (fully mocked: no network, no Notion)."""

import pytest

from notion_sync import client, drill_sync, unit_page
from tests import _notion_fault_sim as sim

NEW = [f"new {i}" for i in range(3)]
OLD = ["old 0", "old 1"]


@pytest.mark.parametrize("mode", ["commit_504", "commit_reset"])
def test_committed_append_then_lost_response_or_504_writes_once(mode):
    out = sim.scenario_append(client, mode)
    assert out["child_writes"] == 1
    assert out["final"] == OLD + NEW


def test_uncommitted_append_then_lost_response_writes_the_blocks_once():
    out = sim.scenario_append(client, "drop_reset")
    assert out["child_writes"] == 2
    assert out["blocks_sent"] == 6  # the failed request, then the same three once
    assert out["final"] == OLD + NEW


def test_partly_landed_append_writes_only_the_missing_suffix():
    out = sim.scenario_append(client, "partial_reset", committed_first=2)
    assert out["blocks_sent"] == 3 + 1  # first request 3 (2 landed), replay only the third
    assert out["final"] == OLD + NEW


def test_identical_blocks_already_on_the_page_are_not_mistaken_for_the_batch(monkeypatch):
    fake = sim.FakeNotion([{"on": ("PATCH", "blocks/p/children"), "mode": "drop_reset", "times": 1}])
    fake.blocks["p"] = [dict(sim.para("same"), id="pre-1"), dict(sim.para("same"), id="pre-2")]
    fake.install(monkeypatch, client)
    client.append_blocks("p", [sim.para("same"), sim.para("same")], "tok", known_ids=["pre-1", "pre-2"])
    assert fake.texts("p") == ["same"] * 4


def test_unexpected_foreign_blocks_fail_closed_instead_of_replaying(monkeypatch):
    fake = sim.FakeNotion([{"on": ("PATCH", "blocks/p/children"), "mode": "drop_reset", "times": 1}])
    fake.blocks["p"] = []
    orig = fake._apply

    def foreign(method, endpoint, payload, limit=None):
        if method == "GET" and endpoint.startswith("blocks/p/children"):
            return {"results": [dict(sim.para("someone else"), id="x1")], "has_more": False}
        return orig(method, endpoint, payload, limit)

    fake._apply = foreign
    fake.install(monkeypatch, client)
    with pytest.raises(RuntimeError, match="could not be reconciled"):
        client.append_blocks("p", [sim.para("a")], "tok", known_ids=[])
    assert len(fake.child_patches("p")) == 1


def test_failed_reread_is_surfaced_and_nothing_is_replayed(monkeypatch):
    fake = sim.FakeNotion(
        [
            {"on": ("PATCH", "blocks/p/children"), "mode": "commit_reset", "times": 1},
            {"on": ("GET", "blocks/p/children"), "mode": "429", "times": 99},
        ]
    )
    fake.blocks["p"] = []
    fake.install(monkeypatch, client)
    with pytest.raises(RuntimeError, match="429"):
        client.append_blocks("p", [sim.para("a")], "tok", known_ids=[])
    assert len(fake.child_patches("p")) == 1


@pytest.mark.parametrize("mode", ["429", "409"])
def test_clear_failures_still_retry_without_a_reread(mode, monkeypatch):
    fake = sim.FakeNotion([{"on": ("PATCH", "blocks/page-A/children"), "mode": mode, "times": 2}])
    fake.blocks["page-A"] = []
    fake.install(monkeypatch, client)
    client.append_blocks("page-A", [sim.para("a")], "tok", known_ids=[])
    assert len(fake.child_patches("page-A")) == 3
    assert [r for r in fake.log if r[0] == "GET"] == []
    assert fake.texts("page-A") == ["a"]


def test_dns_failure_before_send_retries_without_a_reread(monkeypatch):
    import socket
    import urllib.error

    fake = sim.FakeNotion()
    fake.blocks["p"] = []
    calls = {"n": 0}
    real = fake.urlopen

    def flaky(req, context=None, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.URLError(socket.gaierror("no dns"))
        return real(req, context, timeout)

    fake.install(monkeypatch, client)
    monkeypatch.setattr(client.urllib.request, "urlopen", flaky)
    client.append_blocks("p", [sim.para("a")], "tok", known_ids=[])
    assert [r for r in fake.log if r[0] == "GET"] == []
    assert fake.texts("p") == ["a"]


def test_replace_page_content_after_committed_504_has_one_copy_and_no_old_blocks(monkeypatch):
    fake = sim.FakeNotion([{"on": ("PATCH", "blocks/page-A/children"), "mode": "commit_504", "times": 1}])
    sim._seed(fake, "page-A")
    fake.install(monkeypatch, client)
    assert client.replace_page_content("page-A", [sim.para("n1"), sim.para("n2")], "tok") == []
    assert fake.texts("page-A") == ["n1", "n2"]
    assert len(fake.child_patches("page-A")) == 1


def test_ambiguous_failure_without_a_reconcile_hook_is_unchanged(monkeypatch):
    fake = sim.FakeNotion([{"on": ("POST", "pages"), "mode": "commit_reset", "times": 1}])
    fake.install(monkeypatch, client)
    client.notion_request("POST", "pages", "tok", {"properties": {}})
    assert len([r for r in fake.log if r[:2] == ("POST", "pages")]) == 2  # other writes keep the old retry


@pytest.mark.parametrize("mode", ["commit_504", "commit_reset"])
def test_mistake_log_insert_committed_then_lost_response_inserts_one_entry(mode):
    out = sim.scenario_mistake_log(client, unit_page, mode)
    assert out == {"child_writes": 1, "entries": 1}


def test_mistake_log_insert_not_committed_is_written_once():
    out = sim.scenario_mistake_log(client, unit_page, "drop_reset")
    assert out == {"child_writes": 2, "entries": 1}


def test_mistake_log_insert_without_a_fault_is_one_request():
    assert sim.scenario_mistake_log(client, unit_page, None) == {"child_writes": 1, "entries": 1}


@pytest.mark.parametrize("trash", ["archived", "in_trash", "gone"])
def test_retry_with_trashed_drill_page_writes_a_replacement_and_never_stamps_the_old_id(trash, tmp_path):
    out = sim.scenario_trashed_retry(client, drill_sync, unit_page, tmp_path, trash)
    assert out["ok"] and not out["partial"]
    assert out["page_id"] not in (None, "old-page")
    assert out["writes_to_old_page"] == 0
    assert out["blocks_on_page"] > 0
    assert out["pages_created"] == 1


def test_retry_with_live_drill_page_still_reuses_it(tmp_path):
    fake_out = sim.scenario_trashed_retry(client, drill_sync, unit_page, tmp_path, "live")
    assert fake_out["page_id"] == "old-page"
    assert fake_out["pages_created"] == 0 and fake_out["blocks_on_page"] > 0


DRILL_ID = "DRL-MTH-AUDIT-01"
ATTEMPT_DATE = "2030-01-01"
DRILL_QUERY = ("POST", "databases/db/query")
CREATE_PAGE = ("POST", "pages")


@pytest.fixture
def sync_mock_drill(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)
    monkeypatch.setenv("DRILLS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "progress"))
    (tmp_path / "id_map.json").write_text('{"DRILLS_DB": {"id": "db"}, "MTH-AUDIT": {"id": "unit"}}')
    monkeypatch.setattr(drill_sync, "load_env", lambda: {"NOTION_TOKEN": "synthetic"})
    monkeypatch.setattr(drill_sync, "missing_sync_fields", lambda _: [])
    monkeypatch.setattr(drill_sync, "validate_and_sanitize_drill_doc", lambda _: None)

    def sync(fake, *, retry=None, content_only=True):
        fake.install(monkeypatch, client)
        doc = {
            "drillId": DRILL_ID,
            "unitCode": "MTH-AUDIT",
            "topicCode": "MTH",
            "chapterCode": "MTH-AUDIT",
            "sessionSummary": {"attemptDate": ATTEMPT_DATE, "maxScore": 1},
            "problems": [],
        }
        return drill_sync.sync_drill_to_notion(doc, content_only=content_only, save_local=False, retry=retry)

    return sync


def _page_ops(fake):
    return [row[:2] for row in fake.log if row[:2] in (DRILL_QUERY, CREATE_PAGE)]


@pytest.mark.parametrize("mode", ["commit_reset", "commit_504"])
def test_committed_drill_create_reconciles_to_one_page(sync_mock_drill, mode):
    fake = sim.FakeNotion([{"on": CREATE_PAGE, "mode": mode, "times": 1}])
    result = sync_mock_drill(fake)
    assert _page_ops(fake) == [DRILL_QUERY, CREATE_PAGE, DRILL_QUERY]
    assert result["ok"] and not result.get("degraded")
    assert list(fake.pages) == [result["drillPageId"]]
    assert fake.blocks[result["drillPageId"]]


@pytest.mark.parametrize("mode", ["refused", "429"])
def test_definitely_uncommitted_drill_create_retries_once(sync_mock_drill, mode):
    fake = sim.FakeNotion([{"on": CREATE_PAGE, "mode": mode, "times": 1}])
    result = sync_mock_drill(fake)
    assert _page_ops(fake) == [DRILL_QUERY, CREATE_PAGE, CREATE_PAGE]
    assert result["ok"] and list(fake.pages) == [result["drillPageId"]]


@pytest.mark.parametrize("query_fails", [False, True])
def test_unverified_drill_create_stops_and_can_be_retried(sync_mock_drill, query_fails):
    fake = sim.FakeNotion([{"on": CREATE_PAGE, "mode": "commit_reset" if query_fails else "drop_reset", "times": 1}])
    if query_fails:
        fake.faults.append({"on": DRILL_QUERY, "mode": "timeout", "times": 4, "skip": 1})
    result = sync_mock_drill(fake)
    assert _page_ops(fake).count(CREATE_PAGE) == 1
    assert _page_ops(fake)[:3] == [DRILL_QUERY, CREATE_PAGE, DRILL_QUERY]
    assert result["degraded"] and result["failedSteps"] == ["drillPage"]
    assert result["drillPageId"] is None
    assert bool(result.get("timedOut")) == query_fails
    recovered = sync_mock_drill(fake)
    assert recovered["ok"] and not recovered.get("degraded")
    assert list(fake.pages) == [recovered["drillPageId"]]
    assert _page_ops(fake).count(CREATE_PAGE) == (1 if query_fails else 2)


def _seed_drill_page(fake, page_id, **flags):
    fake.pages[page_id] = {
        "id": page_id,
        "drill": True,
        "properties": {"Drill ID": {"rich_text": [{"text": {"content": DRILL_ID}}]}},
        **flags,
    }


def test_duplicate_active_drill_rows_pick_same_page_and_warn_across_query_pages(sync_mock_drill):
    fake = sim.FakeNotion()
    _seed_drill_page(fake, "z-active")
    _seed_drill_page(fake, "0-trashed", in_trash=True)
    _seed_drill_page(fake, "a-active")
    _seed_drill_page(fake, "0-archived", archived=True)
    result = sync_mock_drill(fake)
    assert result["ok"] and result["drillPageId"] == "a-active"
    assert "2 active" in result["warning"]
    assert _page_ops(fake) == [DRILL_QUERY, DRILL_QUERY]
    assert [endpoint for _, endpoint, _ in fake.writes("pages/")] == ["pages/a-active"]


@pytest.mark.parametrize("repair_fault", [None, "drop_reset", "commit_reset"])
def test_replacement_repoints_completed_mistake_log_in_place(sync_mock_drill, repair_fault):
    faults = [{"on": ("PATCH", "blocks/existing"), "mode": repair_fault, "times": 4}] if repair_fault else []
    fake = sim.FakeNotion(faults)
    _seed_drill_page(fake, "old-page", archived=True)
    original_text = {
        "type": "text",
        "text": {"content": f"[{ATTEMPT_DATE}] "},
        "annotations": {"bold": True},
    }
    original_mention = {"type": "mention", "mention": {"type": "page", "page": {"id": "old-page"}}}
    learner_note = {"type": "text", "text": {"content": " Personal note", "link": {"url": "https://example.com"}}}
    fake.blocks["unit"] = [
        {
            "id": "existing",
            "type": "paragraph",
            "paragraph": {"rich_text": [original_text, original_mention, learner_note]},
        },
        {"id": "other-date", **sim.para("[2029-12-31] ")},
    ]
    fake.blocks["unit"][1]["paragraph"]["rich_text"].append(original_mention)
    retry = {"drillPageId": "old-page", "failedSteps": ["blockCleanup"], "cleanupBlockIds": ["obsolete"]}
    result = sync_mock_drill(fake, retry=retry, content_only=False)
    new_page_id = result["drillPageId"]
    assert new_page_id != "old-page"
    if repair_fault:
        assert result["partial"] and result["failedSteps"] == ["mistakeLogLink"]
        result = sync_mock_drill(fake, retry=result["retry"], content_only=False)
    assert result["ok"] and result["drillPageId"] == new_page_id
    assert [block["id"] for block in fake.blocks["unit"]] == ["existing", "other-date"]
    rich = fake.blocks["unit"][0]["paragraph"]["rich_text"]
    assert rich == [
        original_text,
        {"type": "mention", "mention": {"type": "page", "page": {"id": new_page_id}}},
        learner_note,
    ]
    assert fake.blocks["unit"][1]["paragraph"]["rich_text"][1] == original_mention
    assert not fake.child_patches("unit")
    assert _page_ops(fake).count(CREATE_PAGE) == 1
