"""Exercise drill migrations with disposable progress and a fake Notion client."""

import json
from pathlib import Path

import pytest

from progress_store import load_progress
from tools import renumber_drills as ops

FIRST, SECOND, THIRD, DELETED = (f"DRL-MTH-T99-C01-U01-{i:02d}" for i in range(1, 5))
PRG_OLD, PRG_NEW = (f"DRL-PRG-T99-C02-{i:02d}" for i in (1, 2))
PAGES = {SECOND: "second-page", THIRD: "third-page", DELETED: "deleted-page", PRG_OLD: "prg-page"}
ARGS = ["--rename", f"{THIRD}={SECOND}", "--rename", f"{SECOND}={FIRST}", "--delete", DELETED]


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    progress = tmp_path / "progress"
    progress.mkdir()
    registry = {did: {"id": page, "title": "Sample drill"} for did, page in PAGES.items()}
    registry[PRG_OLD]["title"] = f"Programming practice ({PRG_OLD})"
    write_json(tmp_path / "id_map.json", registry)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PROGRESS_DIR", str(progress))

    def unexpected_client_call(*args, **kwargs):
        pytest.fail("Notion access must be simulated in these tests")

    monkeypatch.setattr(ops.client, "notion_request", unexpected_client_call)
    monkeypatch.setattr(ops.client, "load_env", unexpected_client_call)
    return progress


def test_default_is_read_only_and_prints_notional_page_moves(workspace, capsys):
    source = workspace / f"{SECOND}.json"
    write_json(source, {"drillId": SECOND, "problems": {}})
    registry = workspace.parent / "id_map.json"
    before = {path: path.read_bytes() for path in (source, registry)}

    assert ops.main(ARGS) == 0

    assert {path: path.read_bytes() for path in before} == before
    assert list(workspace.iterdir()) == [source]
    out = capsys.readouterr().out
    assert "Dry run" in out
    assert f"move {SECOND}.json -> {FIRST}.json" in out
    assert f"update second-page Drill ID {SECOND} -> {FIRST}" in out
    assert f"update third-page Drill ID {THIRD} -> {SECOND}" in out
    assert f"trash deleted-page ({DELETED})" in out
    assert "regenerate id_map.json" in out


def test_apply_local_moves_legacy_attempts_and_review_cache(workspace, monkeypatch):
    monkeypatch.setenv("NOTION_DRY_RUN", "1")
    legacy = {
        "drillId": SECOND,
        "sessionSummary": {"score": 2},
        "problems": {"Q01": {"attempts": [{"ts": "2026-11-01T12:00:00Z", "outcome": "correct"}]}},
    }
    write_json(workspace / f"{SECOND}.json", legacy)
    write_json(workspace / f"{THIRD}.json", {"drillId": THIRD, "problems": {}})
    write_json(workspace / f"{DELETED}.json", {"drillId": DELETED})
    checkpoint_dir = workspace / "_notion_sync"
    checkpoint_dir.mkdir()
    write_json(checkpoint_dir / f"{SECOND}.json", {"fingerprint": "legacy"})
    write_json(checkpoint_dir / f"{DELETED}.json", {"fingerprint": "deleted"})
    review = {"drillId": SECOND, "qid": "Q01", "nextReview": "2026-12-01", "intervalDays": 3}
    write_json(
        workspace / "review_items.json",
        {"version": 1, "items": {f"{SECOND}/Q01": review, f"{DELETED}/Q01": {**review, "drillId": DELETED}}},
    )

    assert ops.main([*ARGS, "--apply"]) == 0

    assert load_progress(FIRST) == {**legacy, "drillId": FIRST}
    assert load_progress(SECOND) == {"drillId": SECOND, "problems": {}}
    assert load_progress(THIRD) is None
    assert load_progress(DELETED) is None
    assert list(checkpoint_dir.iterdir()) == [checkpoint_dir / f"{FIRST}.json"]
    assert json.loads((checkpoint_dir / f"{FIRST}.json").read_text()) == {"fingerprint": "legacy"}
    assert json.loads((workspace / "review_items.json").read_text()) == {
        "version": 1,
        "items": {f"{FIRST}/Q01": {**review, "drillId": FIRST}},
    }


@pytest.mark.parametrize(
    ("title", "expected_title", "title_is_printed"),
    [
        (f"Programming practice ({PRG_OLD})", f"Programming practice ({PRG_NEW})", True),
        ("Programming practice", "Programming practice", False),
    ],
)
def test_apply_updates_existing_notion_page_and_studio_link_for_prg(
    workspace, monkeypatch, capsys, title, expected_title, title_is_printed
):
    monkeypatch.setenv("NOTION_TOKEN", "fake")
    registry = workspace.parent / "id_map.json"
    id_map = json.loads(registry.read_text())
    id_map[PRG_OLD]["title"] = title
    write_json(registry, id_map)
    write_json(workspace / f"{PRG_OLD}.json", {"drillId": PRG_OLD, "problems": {}})

    def prop(kind, content):
        return {"type": kind, kind: [{"plain_text": content}]}

    requests = []

    def notion_request(method, endpoint, token, payload=None):
        assert token == "fake"
        requests.append((method, endpoint, payload))
        if endpoint.startswith("pages/"):
            if method == "GET":
                old = PRG_OLD if endpoint == "pages/prg-page" else DELETED
                return {
                    "properties": {
                        "Drill ID": prop("rich_text", old),
                        "Local File Path": prop("rich_text", f"drills/data/scope/{old}.json"),
                    }
                }
            return {}
        if method == "GET" and endpoint == "blocks/prg-page/children?page_size=100":
            url = f"http://localhost:3000/?drill={PRG_OLD}"
            content = f"Open in Practice Studio at {url}"
            part = {
                "type": "text",
                "plain_text": content,
                "text": {"content": content, "link": {"url": url}},
                "annotations": {"bold": True},
            }
            return {"results": [{"id": "studio-link", "type": "callout", "callout": {"rich_text": [part]}}]}
        assert method == "PATCH" and endpoint == "blocks/studio-link"
        return {}

    monkeypatch.setattr(ops.client, "notion_request", notion_request)
    assert ops.main(["--apply", "--rename", f"{PRG_OLD}={PRG_NEW}", "--delete", DELETED]) == 0

    patches = [(endpoint, payload) for method, endpoint, payload in requests if method == "PATCH"]
    assert [endpoint for endpoint, _ in patches] == ["pages/prg-page", "blocks/studio-link", "pages/deleted-page"]
    properties = patches[0][1]["properties"]
    assert properties["Drill ID"]["rich_text"][0]["text"]["content"] == PRG_NEW
    assert properties["Drill"]["title"][0]["text"]["content"] == expected_title
    assert properties["Local File Path"]["rich_text"][0]["text"]["content"].endswith(f"/{PRG_NEW}.json")
    link = patches[1][1]["callout"]["rich_text"][0]
    assert link["text"]["link"]["url"].endswith(f"?drill={PRG_NEW}")
    assert link["annotations"] == {"bold": True}
    assert patches[2][1] == {"archived": True}
    assert {method for method, _, _ in requests} == {"GET", "PATCH"}
    assert load_progress(PRG_NEW)["drillId"] == PRG_NEW
    output = capsys.readouterr().out
    assert (f"; title: {expected_title}" in output) is title_is_printed


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (["--rename", f"{SECOND}={FIRST}"], "Refusing to overwrite existing target"),
        (["--rename", f"{SECOND}={FIRST}", "--rename", f"{FIRST}={SECOND}"], "cycle"),
        (["--rename", f"{SECOND}={FIRST}", "--delete", FIRST], "deleted ID"),
    ],
)
def test_unsafe_mappings_are_refused_without_mutation(args, error, workspace, capsys):
    for drill in (FIRST, SECOND):
        write_json(workspace / f"{drill}.json", {"drillId": drill})
    before = {path: path.read_bytes() for path in workspace.iterdir()}
    assert ops.main([*args, "--apply"]) == 1
    assert error in capsys.readouterr().err
    assert {path: path.read_bytes() for path in workspace.iterdir()} == before


def test_local_failure_restores_sources(workspace, monkeypatch):
    monkeypatch.setenv("LEARNINGOS_PILOT", "1")
    write_json(workspace / f"{SECOND}.json", {"drillId": SECOND})
    write_json(workspace / f"{THIRD}.json", {"drillId": THIRD})
    write_json(workspace / f"{DELETED}.json", {"drillId": DELETED})
    before = {path: path.read_bytes() for path in workspace.iterdir()}
    link = ops.os.link

    def fail_second_install(source, target):
        if source.name == "new-1":
            raise OSError("simulated failure when installing a renamed file")
        link(source, target)

    monkeypatch.setattr(ops.os, "link", fail_second_install)

    assert ops.main([*ARGS, "--apply"]) == 1
    assert {path: path.read_bytes() for path in workspace.iterdir()} == before
