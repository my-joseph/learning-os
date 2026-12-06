"""Hermetic tests for unified PRG submit paths (submit_lab.py and code_engine/submit.py)."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from code_engine import submit as drill_submit
from labs.common import submit_lab
from notion_sync import client as notion_client
from progress_store import save_progress, score_problem


def _sample_lab_setup(tmp_path: Path) -> tuple[Path, Path, dict, dict]:
    repo_root = tmp_path / "repo"
    lab_dir = repo_root / "labs" / "LAB-PRG-TEST-01"
    lab_dir.mkdir(parents=True)
    (repo_root / "id_map.json").write_text(
        json.dumps({"DRILLS_DB": {"id": "db-123"}, "LAB-PRG-TEST-01": {"id": "page-123"}}),
        encoding="utf-8",
    )
    config = {
        "labId": "LAB-PRG-TEST-01",
        "title": "Test Lab",
        "unitCode": "PRG-T01-C04-U01",
        "chapterCode": "PRG-T01-C04",
        "topicCode": "PRG-T01",
    }
    eval_result = {
        "milestones": [
            {
                "id": "M1",
                "title": "Milestone 1",
                "points": 50,
                "earned": 50,
                "passed": True,
                "pass_count": 1,
                "test_count": 1,
                "testcases": [{"name": "ok", "time": 0.01, "passed": True}],
                "failures": [],
                "category": "Logic",
            }
        ],
        "total_score": 50,
        "max_score": 50,
        "accuracy_pct": 100.0,
        "failing_categories": [],
        "divergence_summary": "All milestones passed 100% verified.",
        "all_passed": True,
    }
    return repo_root, lab_dir, config, eval_result


def test_submit_lab_appends_before_deleting_and_preserves_content_on_append_failure(tmp_path, monkeypatch):
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)
    repo_root, lab_dir, config, eval_result = _sample_lab_setup(tmp_path)

    existing_blocks = [{"id": "old-block-1"}, {"id": "old-block-2"}]
    calls: list[tuple[str, str]] = []

    def fake_notion_request(method, endpoint, token, payload=None, **_):
        calls.append((method, endpoint))
        if method == "POST" and endpoint.startswith("databases/"):
            return {"results": [{"id": "page-123"}]}
        if method == "PATCH" and endpoint == "pages/page-123":
            return {"id": "page-123"}
        if method == "GET" and endpoint.startswith("blocks/page-123/children"):
            return {"results": existing_blocks, "has_more": False}
        if method == "PATCH" and endpoint == "blocks/page-123/children":
            raise RuntimeError("simulated append failure")
        if method == "DELETE":
            raise AssertionError("must not delete old blocks if append failed")
        return {}

    monkeypatch.setattr(submit_lab, "notion_request", fake_notion_request)
    monkeypatch.setattr(notion_client, "notion_request", fake_notion_request)

    result = submit_lab.sync_to_notion(repo_root, lab_dir, config, eval_result, {"NOTION_TOKEN": "tok-test"})
    assert result == {"pageUrl": "https://notion.so/page123", "partial": True, "failedSteps": ["pageContent"]}

    assert not any(m == "DELETE" for m, _ in calls)


def test_submit_lab_append_precedes_delete_on_success(tmp_path, monkeypatch):
    monkeypatch.delenv("NOTION_DRY_RUN", raising=False)
    repo_root, lab_dir, config, eval_result = _sample_lab_setup(tmp_path)
    calls: list[tuple[str, str]] = []

    def fake_notion_request(method, endpoint, token, payload=None, **_):
        calls.append((method, endpoint))
        if method == "POST" and endpoint.startswith("databases/"):
            return {"results": [{"id": "page-123"}]}
        if method == "GET" and endpoint.startswith("blocks/page-123/children"):
            return {"results": [{"id": "old-1"}], "has_more": False}
        return {"id": "page-123"}

    monkeypatch.setattr(submit_lab, "notion_request", fake_notion_request)
    monkeypatch.setattr(notion_client, "notion_request", fake_notion_request)

    url = submit_lab.sync_to_notion(repo_root, lab_dir, config, eval_result, {"NOTION_TOKEN": "tok-test"})
    assert url == "https://notion.so/page123"
    patch_idx = calls.index(("PATCH", "blocks/page-123/children"))
    delete_idx = calls.index(("DELETE", "blocks/old-1"))
    assert patch_idx < delete_idx


def test_submit_lab_dry_run_skips_notion_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTION_DRY_RUN", "1")
    repo_root, lab_dir, config, eval_result = _sample_lab_setup(tmp_path)

    with mock.patch.object(submit_lab, "notion_request", side_effect=AssertionError("must not call Notion")):
        url = submit_lab.sync_to_notion(repo_root, lab_dir, config, eval_result, {"NOTION_TOKEN": "tok-test"})

    assert url == "https://notion.so/mock-LAB-PRG-TEST-01"


def test_drill_submit_does_not_mark_correct_without_passing_review():
    drill_doc = {
        "drillId": "DRL-PRG-TEST-01",
        "problems": [
            {"id": "Q01", "state": {}},
            {"id": "Q02", "state": {"reviews": [{"attempt": 1, "verdict": "revise"}]}},
        ],
    }
    cases = [
        {"name": "[Q01-T01] works", "file": "Q01_fn.test.ts", "passed": True, "failure_msg": "", "is_hidden": False},
        {"name": "[Q02-T01] works", "file": "Q02_fn.test.ts", "passed": True, "failure_msg": "", "is_hidden": False},
    ]

    res = drill_submit.evaluate_and_record_submission(drill_doc, cases, now_iso="2026-11-16T00:00:00Z")

    assert res["total_tests_passed"] == 2
    assert res["total_reviewed_passed"] == 0
    assert res["all_green"] is False
    assert drill_doc["sessionSummary"]["score"] == 0
    assert drill_doc["sessionSummary"]["practiceStatus"] == "Needs Retry"
    assert drill_doc["problems"][0]["state"]["lastTestReport"]["allPassed"] is True
    assert drill_doc["problems"][0]["state"]["score"] is None

    # Now mark both problems with passing review records -> Graded
    drill_doc["problems"][0]["state"]["reviews"] = [{"attempt": 1, "verdict": "pass"}]
    drill_doc["problems"][1]["state"]["reviews"].append({"attempt": 2, "verdict": "pass"})
    res2 = drill_submit.evaluate_and_record_submission(drill_doc, cases, now_iso="2026-11-16T00:01:00Z")
    assert res2["total_reviewed_passed"] == 2
    assert res2["all_green"] is True
    assert drill_doc["sessionSummary"]["score"] == 1.5
    assert drill_doc["sessionSummary"]["practiceStatus"] == "Graded"


@pytest.mark.parametrize(
    ("review_at", "tests_passed", "hint", "expected_score", "expected_status"),
    [
        ("09:00", False, False, 0, "Needs Retry"),
        ("11:00", False, False, 0, "Needs Retry"),
        ("09:00", True, False, None, "Needs Retry"),
        ("11:00", True, True, 0.5, "Graded"),
    ],
    ids=["failed-after-reset", "failed-after-pass", "awaiting-review-after-reset", "assisted-pass"],
)
def test_drill_submit_uses_current_cycle_score(review_at, tests_passed, hint, expected_score, expected_status):
    state = {
        "cycleStartedAt": "2026-11-24T10:00:00.000Z",
        "reviews": [{"at": f"2026-11-24T{review_at}:00.000Z", "verdict": "pass"}],
        "score": 1,
    }
    if hint:
        state["reviewHintRevealedAt"] = "2026-11-24T10:30:00.000Z"
    doc = {"problems": [{"id": "Q01", "state": state}]}
    cases = [{"name": "[Q01-T01] check", "passed": tests_passed, "failure_msg": "Assertion failed"}]
    run_at = "2026-11-24T12:00:00.000Z"

    result = drill_submit.evaluate_and_record_submission(doc, cases, now_iso=run_at)

    assert doc["sessionSummary"]["practiceStatus"] == result["practice_status"] == expected_status
    assert doc["sessionSummary"]["score"] == (expected_score or 0)
    assert doc["sessionSummary"]["accuracyPct"] == (expected_score or 0) * 100
    assert state["score"] == expected_score
    assert score_problem(state, is_prg=True)["score"] == expected_score
    assert state["lastTestReport"]["ts"] == run_at
    assert state["testRuns"][-1]["ts"] == run_at
    if expected_score is None:
        assert result["evaluated_questions"][0]["review_verdict"] is None
        assert "awaiting" in doc["sessionSummary"]["divergedStepsSummary"].lower()


def test_drill_submit_cli_syncs_failure_after_same_second_review(tmp_path, monkeypatch, capsys):
    drill_id = "DRL-PRG-TEST-01"
    doc = {"drillId": drill_id, "problems": [{"id": "Q01"}]}
    (tmp_path / "id_map.json").write_text("{}", encoding="utf-8")
    data_dir = tmp_path / "drills" / "data"
    data_dir.mkdir(parents=True)
    (data_dir / f"{drill_id}.json").write_text(json.dumps(doc), encoding="utf-8")
    workspace = tmp_path / drill_id
    workspace.mkdir()
    (workspace / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.chdir(workspace)
    saved_doc = {
        "drillId": drill_id,
        "problems": [
            {
                "id": "Q01",
                "state": {
                    "reviews": [{"at": "2026-11-24T12:00:00Z", "verdict": "pass", "tests": {"passed": 1, "total": 1}}]
                },
            }
        ],
    }
    save_progress(saved_doc)
    run_at = datetime.datetime(2026, 11, 24, 12, 0, 0, 500000, tzinfo=datetime.timezone.utc)
    monkeypatch.setattr(
        drill_submit,
        "datetime",
        SimpleNamespace(datetime=SimpleNamespace(now=lambda _: run_at), timezone=datetime.timezone),
    )
    monkeypatch.setattr(
        drill_submit,
        "run_tests_junit",
        lambda *_: [{"name": "[Q01-T01] check", "passed": False, "failure_msg": "Assertion failed"}],
    )
    synced = []

    def fake_sync(payload):
        synced.append(payload)
        return {"dryRun": True}

    monkeypatch.setattr(drill_submit, "sync_drill_to_notion", fake_sync)

    with pytest.raises(SystemExit) as exit_info:
        drill_submit.main([])

    assert exit_info.value.code == 1
    assert "NEEDS RETRY" in capsys.readouterr().out
    assert synced[0]["sessionSummary"]["practiceStatus"] == "Needs Retry"
    assert synced[0]["sessionSummary"]["score"] == 0
    assert synced[0]["problems"][0]["state"]["lastTestReport"]["ts"] == "2026-11-24T12:00:00.500Z"


def test_junit_qid_grouping_handles_brackets_underscores_and_files():
    cases = [
        {"name": "[Q01-T01] basic", "file": "", "passed": True, "is_hidden": False},
        {"name": "[Q02-HIDDEN-T01] trap", "file": "", "passed": True, "is_hidden": True},
        {"name": "[edge case] handles empty array", "file": "Q02_parse.test.ts", "passed": True, "is_hidden": False},
        {"name": "parse_json handles null", "file": "Q03_parseJson.test.ts", "passed": True, "is_hidden": False},
        {"name": "Q04_check: handles undefined", "file": "", "passed": True, "is_hidden": False},
    ]
    grouped = drill_submit.group_cases_by_qid(cases)
    assert sorted(grouped.keys()) == ["Q01", "Q02", "Q03", "Q04"]
    assert len(grouped["Q02"]) == 2
    assert [c["name"] for c in grouped["Q03"]] == ["parse_json handles null"]


# --- terminal submit must not grade an incomplete test run (health check N1) -------------------------------

_NODE_PASS_XML = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="s" tests="1" failures="0">'
    '<testcase name="{name}" time="0.001" /></testsuite></testsuites>'
)
_EMPTY_XML = '<?xml version="1.0" encoding="utf-8"?><testsuites></testsuites>'
_HIDDEN_FILE_MARKER = "Q01_secretHiddenName"


def _submit_drill(tmp_path, monkeypatch, *, react: bool = False) -> tuple[dict, Path]:
    from code_engine.workspace import materialize_drill_workspace

    monkeypatch.chdir(tmp_path)
    doc = {
        "drillId": "DRL-PRG-SUBMIT-01",
        "subject": "PRG",
        "unitCode": "PRG-T00-C02-U01",
        "chapterCode": "PRG-T00-C02",
        "topicCode": "PRG-T00",
        "unitTitle": "Submit completeness",
        "environment": "react-dom" if react else "node-vanilla",
        "problems": [
            {
                "id": "Q01",
                "levelLabel": "L1",
                "category": "Problem Solving",
                "prompt": "Implement `addNums(a, b)`.",
                "entryPoint": "addNums",
                "codeType": "problem-solving",
                "starterCode": "function addNums(a, b) {\n  return a + b;\n}\nmodule.exports = { addNums };\n",
                "solutionCode": "function addNums(a, b) {\n  return a + b;\n}\nmodule.exports = { addNums };\n",
                "visibleTests": [{"name": "adds", "testCode": "assert.strictEqual(addNums(1, 2), 3);"}],
                "hiddenTests": [{"name": "negatives", "testCode": "assert.strictEqual(addNums(-4, 1), -3);"}],
                "steps": [{"explain": "Return the sum."}],
            }
        ],
    }
    materialize_drill_workspace(doc, root_dir=str(tmp_path))
    return doc, tmp_path / "drills" / "workspace" / doc["drillId"]


def _fake_node(visible_xml: str, hidden_xml: str, rc: int = 0):
    from code_engine.runners import parse_junit_xml
    from code_engine.sandbox import SandboxResult

    def run(args, *, cwd, sandbox_root, env_extra=None, **_):
        is_hidden = any(".hidden.test." in str(a) for a in args)
        raw_xml = hidden_xml if is_hidden else visible_xml
        target = str(args[-1])
        rendered = raw_xml.replace("{SCHEDULED}", target)
        nonce = (env_extra or {}).get("_PRG_REPORT_NONCE", "")
        if not nonce:
            return SandboxResult(returncode=rc, stdout=rendered, stderr="")
        frames: list[dict] = [{"nonce": nonce, "kind": "loaded", "ok": True, "target": target}]
        cases = parse_junit_xml(rendered)
        # `_EMPTY_XML` and `_FILE_LEVEL_PASS_XML` represent files that registered zero real tests.
        if raw_xml == _EMPTY_XML or raw_xml == _FILE_LEVEL_PASS_XML or not cases:
            report_out = "\n".join(json.dumps(f) for f in frames) + "\n"
            return SandboxResult(returncode=0, stdout=rendered, stderr="", report_output=report_out)
        failed_cnt = sum(1 for c in cases if not c["passed"])
        passed_cnt = len(cases) - failed_cnt
        eff_rc = rc if failed_cnt > 0 else 0
        for idx, c in enumerate(cases, start=1):
            frames.append(
                {
                    "nonce": nonce,
                    "kind": "event",
                    "eventType": "test:pass" if c["passed"] else "test:fail",
                    "name": c["name"],
                    "file": c.get("file", ""),
                    "classname": c.get("classname", ""),
                    "passed": bool(c["passed"]),
                    "failureMsg": "" if c["passed"] else (c.get("failure_msg") or "Assertion failed"),
                    "detailsType": "test",
                    "nesting": 0,
                    "testId": idx,
                    "parentId": 0,
                    "skip": False,
                    "todo": False,
                }
            )
        frames.append(
            {
                "nonce": nonce,
                "kind": "summary",
                "success": failed_cnt == 0,
                "tests": len(cases),
                "passed": passed_cnt,
                "failed": failed_cnt,
                "skipped": 0,
                "todo": 0,
                "cancelled": 0,
                "suites": 0,
            }
        )
        report_out = "\n".join(json.dumps(f) for f in frames) + "\n"
        return SandboxResult(returncode=eff_rc, stdout=rendered, stderr="", report_output=report_out)

    return run


def _graded_with_passing_review(doc: dict, cases: list[dict]) -> tuple[dict, dict]:
    doc["problems"][0]["state"] = {"reviews": [{"at": "2999-01-01T00:00:00.000Z", "verdict": "pass"}]}
    res = drill_submit.evaluate_and_record_submission(doc, cases, now_iso="2999-01-02T00:00:00.000Z")
    return res, doc["sessionSummary"]


@pytest.mark.parametrize("which", ["hidden", "visible"])
def test_empty_node_report_with_exit_zero_is_not_graded(tmp_path, monkeypatch, which):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")
    hid = _NODE_PASS_XML.format(name="[Q01-HIDDEN-T01] negatives")
    vis_xml, hid_xml = (ok, _EMPTY_XML) if which == "hidden" else (_EMPTY_XML, hid)
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(vis_xml, hid_xml)):
        cases = drill_submit.run_tests_junit(ws, doc)
    failed = [c for c in cases if not c["passed"]]
    assert failed and all("did not produce a complete report" in c["name"] for c in failed)
    assert all(c["is_hidden"] is (which == "hidden") for c in failed)
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is False
    assert res["evaluated_questions"][0]["passed"] is False
    assert summary["practiceStatus"] == "Needs Retry"
    assert summary["score"] != 1.0


def test_missing_report_text_never_reaches_the_learner_summary(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(ok, _EMPTY_XML)):
        cases = drill_submit.run_tests_junit(ws, doc)
    _, summary = _graded_with_passing_review(doc, cases)
    shown = json.dumps(summary) + json.dumps([c for c in cases if not c["is_hidden"]])
    assert "hidden.test" not in shown and "negatives" not in shown and "HIDDEN" not in shown
    assert "Hidden checks failed" in summary["divergedStepsSummary"]
    assert not any(c["file"] or c["failure_msg"] for c in cases if c["is_hidden"] and not c["passed"])


def test_complete_node_run_still_grades(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")
    hid = _NODE_PASS_XML.format(name="[Q01-HIDDEN-T01] negatives")
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(ok, hid)):
        cases = drill_submit.run_tests_junit(ws, doc)
    assert [c["passed"] for c in cases] == [True, True]
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is True and summary["practiceStatus"] == "Graded"


def test_fewer_cases_than_the_drill_declares_is_incomplete(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    doc["problems"][0]["visibleTests"].append({"name": "second", "testCode": "assert.ok(true);"})
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")  # the report has 1 visible case, the drill declares 2
    hid = _NODE_PASS_XML.format(name="[Q01-HIDDEN-T01] negatives")
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(ok, hid)):
        cases = drill_submit.run_tests_junit(ws, doc)
    assert any(not c["passed"] and not c["is_hidden"] for c in cases)
    res, _ = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is False


def test_empty_vitest_report_with_exit_zero_is_not_graded(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch, react=True)
    seen = []

    def fake_vitest(files, cwd, **kwargs):
        seen.append(kwargs.get("require_complete"))
        # what the real runner returns for an empty report under require_complete
        return (
            []
            if kwargs.get("force_hidden")
            else [
                {
                    "name": "[Q01-T01] adds",
                    "file": "Q01.test.tsx",
                    "classname": "",
                    "passed": True,
                    "failure_msg": "",
                    "is_hidden": False,
                }
            ]
        )

    monkeypatch.setattr(drill_submit, "_run_vitest_junit", fake_vitest)
    cases = drill_submit.run_tests_junit(ws, doc)
    assert seen and all(seen)
    hidden = [c for c in cases if c["is_hidden"]]
    assert len(hidden) == 1 and not hidden[0]["passed"] and "complete report" in hidden[0]["name"]
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is False and summary["practiceStatus"] == "Needs Retry"


def test_vitest_exit_zero_with_empty_junit_file_yields_no_cases_under_require_complete(tmp_path):
    from code_engine.runners import run_vitest_junit
    from code_engine.sandbox import SandboxResult

    tools = tmp_path / "tools"
    (tools / "node_modules" / ".bin").mkdir(parents=True)
    (tools / "node_modules" / ".bin" / "vitest").write_text("", encoding="utf-8")
    test_file = tmp_path / "Q01_x.test.tsx"
    test_file.write_text("", encoding="utf-8")

    def fake_vitest(files, *, report_path, **_):
        report_path.write_text(_EMPTY_XML, encoding="utf-8")
        return SandboxResult(returncode=0, stdout="", stderr="")

    out = run_vitest_junit(
        [test_file], tmp_path, require_complete=True, tools_lint_dir=tools, run_vitest_fn=fake_vitest
    )
    assert out == []


def test_vitest_config_disables_the_results_cache_the_sandbox_cannot_write(tmp_path):
    """A passing run must not exit 1 because Vitest could not write its cache into the read-only shared modules."""
    from code_engine.runners import run_vitest_junit
    from code_engine.sandbox import SandboxResult

    tools = tmp_path / "tools"
    (tools / "node_modules" / ".bin").mkdir(parents=True)
    (tools / "node_modules" / ".bin" / "vitest").write_text("", encoding="utf-8")
    test_file = tmp_path / "Q01_x.test.tsx"
    test_file.write_text("", encoding="utf-8")
    configs = []

    def fake_vitest(files, *, config_path, report_path, **_):
        configs.append(Path(config_path).read_text(encoding="utf-8"))
        report_path.write_text(_NODE_PASS_XML.format(name="[Q01-T01] a"), encoding="utf-8")
        return SandboxResult(returncode=0, stdout="", stderr="")

    run_vitest_junit([test_file], tmp_path, require_complete=True, tools_lint_dir=tools, run_vitest_fn=fake_vitest)
    assert "cache: false" in configs[0]


# --- review round 1 on #461 --------------------------------------------------------------------------------

_FILE_LEVEL_PASS_XML = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites>'
    '<testcase name="{SCHEDULED}" time="0.02" classname="test" file="{SCHEDULED}"/>'
    "</testsuites>"
)


def _visible_file(ws: Path) -> Path:
    return next(ws.glob("Q01_*.test.js"))


def test_node_file_with_zero_registered_tests_is_not_a_real_case(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    hid = _NODE_PASS_XML.format(name="[Q01-HIDDEN-T01] negatives")
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(_FILE_LEVEL_PASS_XML, hid)):
        cases = drill_submit.run_tests_junit(ws, doc)
    visible = [c for c in cases if not c["is_hidden"]]
    assert len(visible) == 1 and not visible[0]["passed"] and "complete report" in visible[0]["name"]
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is False and summary["practiceStatus"] == "Needs Retry" and summary["score"] != 1.0


def test_real_node_comment_only_visible_file_is_needs_retry(tmp_path, monkeypatch):
    import shutil

    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    _visible_file(ws).write_text("// no tests registered\n", encoding="utf-8")
    cases = drill_submit.run_tests_junit(ws, doc)
    visible = [c for c in cases if not c["is_hidden"]]
    assert visible and not any(c["passed"] for c in visible)
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is False and summary["practiceStatus"] == "Needs Retry"


def test_file_level_node_failure_is_kept(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    crash = (
        '<?xml version="1.0" encoding="utf-8"?><testsuites>'
        '<testcase name="Q01_addNums.test.js" classname="test" file="/tmp/x/Q01_addNums.test.js" failure="test failed">'
        '<failure type="testCodeFailure" message="test failed">boom</failure></testcase></testsuites>'
    )
    hid = _NODE_PASS_XML.format(name="[Q01-HIDDEN-T01] negatives")
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(crash, hid, rc=1)):
        cases = drill_submit.run_tests_junit(ws, doc)
    assert any(not c["passed"] and not c["is_hidden"] and "test failed" in c["failure_msg"] for c in cases)


def test_undecodable_vitest_report_is_an_empty_result_not_a_crash(tmp_path):
    from code_engine.runners import run_vitest_junit
    from code_engine.sandbox import SandboxResult

    tools = tmp_path / "tools"
    (tools / "node_modules" / ".bin").mkdir(parents=True)
    (tools / "node_modules" / ".bin" / "vitest").write_text("", encoding="utf-8")
    test_file = tmp_path / "Q01_x.test.tsx"
    test_file.write_text("", encoding="utf-8")

    def fake_vitest(files, *, report_path, **_):
        report_path.write_bytes(b"\xff\xfe\x00\x80 not utf-8")
        return SandboxResult(returncode=0, stdout="", stderr="")

    out = run_vitest_junit(
        [test_file], tmp_path, require_complete=True, tools_lint_dir=tools, run_vitest_fn=fake_vitest
    )
    assert out == []


def test_undecodable_hidden_vitest_report_still_records_the_generic_hidden_failure(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch, react=True)

    def fake_vitest(files, cwd, **kwargs):
        return (
            []
            if kwargs.get("force_hidden")
            else [
                {
                    "name": "[Q01-T01] adds",
                    "file": "",
                    "classname": "",
                    "passed": True,
                    "failure_msg": "",
                    "is_hidden": False,
                }
            ]
        )

    monkeypatch.setattr(drill_submit, "_run_vitest_junit", fake_vitest)
    cases = drill_submit.run_tests_junit(ws, doc)
    assert [c["is_hidden"] for c in cases if not c["passed"]] == [True]


def test_short_report_with_an_already_failed_case_still_gets_the_generic_case(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    doc["problems"][0]["hiddenTests"].append({"name": "second", "testCode": "assert.ok(true);"})
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")
    failing = (
        '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="s" tests="1" failures="1">'
        '<testcase name="[Q01-HIDDEN-T01] negatives"><failure message="nope"/></testcase></testsuite></testsuites>'
    )
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(ok, failing, rc=1)):
        cases = drill_submit.run_tests_junit(ws, doc)
    assert any(c["is_hidden"] and "complete report" in c["name"] for c in cases)


def test_timeout_case_is_not_doubled_by_the_declared_count_case(tmp_path, monkeypatch):
    from code_engine.sandbox import SandboxResult

    doc, ws = _submit_drill(tmp_path, monkeypatch)
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")

    def run(args, *, cwd, sandbox_root, **_):
        if any(".hidden.test." in str(a) for a in args):
            return SandboxResult(returncode=-9, stdout="", stderr="", timed_out=True)
        return SandboxResult(returncode=0, stdout=ok, stderr="")

    with mock.patch("code_engine.submit.run_node_isolated", run):
        cases = drill_submit.run_tests_junit(ws, doc)
    hidden = [c for c in cases if c["is_hidden"]]
    assert len(hidden) == 1 and "Timeout" in hidden[0]["name"]


def test_report_rejected_by_the_strict_parser_gets_the_generic_case_not_raw_output(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")
    short = (  # the header says 5 tests, the report has 1: the strict parser rejects it
        '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="s" tests="5" failures="0">'
        '<testcase name="[Q01-HIDDEN-T01] negatives"/></testsuite></testsuites>'
    )
    from code_engine.sandbox import SandboxResult

    def run(args, *, cwd, sandbox_root, **_):
        if any(".hidden.test." in str(a) for a in args):
            return SandboxResult(returncode=1, stdout=short, stderr="SECRET raw process output")
        return SandboxResult(returncode=0, stdout=ok, stderr="")

    with mock.patch("code_engine.submit.run_node_isolated", run):
        cases = drill_submit.run_tests_junit(ws, doc)
    hidden = [c for c in cases if c["is_hidden"]]
    assert [("complete report" in c["name"]) for c in hidden] == [True]
    assert "SECRET" not in json.dumps(cases)


def test_hidden_only_run_is_explicit_and_skips_the_visible_file(tmp_path, monkeypatch):
    """The ingest trap gate asks for run_visible=False; the empty visible file is then not a scheduled suite."""
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    hid = _NODE_PASS_XML.format(name="[Q01-HIDDEN-T01] negatives")
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(_FILE_LEVEL_PASS_XML, hid)):
        cases = drill_submit.run_tests_junit(ws, doc, problem_id="Q01", run_visible=False)
    assert [(c["passed"], c["is_hidden"]) for c in cases] == [(True, True)]


@pytest.mark.parametrize("declaration", ["omitted", "empty"])
def test_missing_visible_declaration_does_not_skip_a_failing_visible_file(tmp_path, monkeypatch, declaration):
    import shutil

    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    vis = _visible_file(ws)
    vis.write_text(
        "const test = require('node:test');\nconst assert = require('node:assert');\n"
        "test('[Q01-T01] fails', () => { assert.strictEqual(1, 2); });\n",
        encoding="utf-8",
    )
    if declaration == "omitted":
        del doc["problems"][0]["visibleTests"]
    else:
        doc["problems"][0]["visibleTests"] = []
    cases = drill_submit.run_tests_junit(ws, doc)
    assert any(not c["passed"] and not c["is_hidden"] for c in cases)
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is False and summary["practiceStatus"] == "Needs Retry"


def test_undeclared_visible_only_question_still_runs_its_file(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    del doc["problems"][0]["visibleTests"]
    del doc["problems"][0]["hiddenTests"]
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(ok, ok)):
        cases = drill_submit.run_tests_junit(ws, doc)
    assert [c["passed"] for c in cases] == [True]


def test_assertion_title_with_a_runner_phrase_does_not_hide_the_short_report(tmp_path, monkeypatch):
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    doc["problems"][0]["hiddenTests"].append({"name": "second", "testCode": "assert.ok(true);"})
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")
    failing = (
        '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="s" tests="1" failures="1">'
        '<testcase name="[Q01-HIDDEN-T01] Timeout fallback"><failure message="nope"/></testcase>'
        "</testsuite></testsuites>"
    )
    with mock.patch("code_engine.submit.run_node_isolated", _fake_node(ok, failing, rc=1)):
        cases = drill_submit.run_tests_junit(ws, doc)
    assert any(c["is_hidden"] and "complete report" in c["name"] for c in cases)


@pytest.mark.parametrize(
    "stdout", ['<?xml version="1.0" encoding="utf-8"?>', '<?xml version="1.0"?><testsuites><testc']
)
def test_report_truncated_after_the_xml_declaration_gets_the_generic_case(tmp_path, monkeypatch, stdout):
    from code_engine.sandbox import SandboxResult

    doc, ws = _submit_drill(tmp_path, monkeypatch)
    ok = _NODE_PASS_XML.format(name="[Q01-T01] adds")

    def run(args, *, cwd, sandbox_root, **_):
        if any(".hidden.test." in str(a) for a in args):
            return SandboxResult(returncode=1, stdout=stdout, stderr="SECRET raw output")
        return SandboxResult(returncode=0, stdout=ok, stderr="")

    with mock.patch("code_engine.submit.run_node_isolated", run):
        cases = drill_submit.run_tests_junit(ws, doc)
    hidden = [c for c in cases if c["is_hidden"]]
    assert [("complete report" in c["name"]) for c in hidden] == [True]
    assert "SECRET" not in json.dumps(cases)


def test_real_node_test_titled_like_its_file_is_a_real_case_and_an_empty_file_is_not(tmp_path, monkeypatch):
    import shutil

    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    doc["problems"][0]["hiddenTests"] = []
    vis = _visible_file(ws)
    vis.write_text(f"const test = require('node:test');\ntest({json.dumps(vis.name)}, () => {{}});\n", encoding="utf-8")
    cases = drill_submit.run_tests_junit(ws, doc)
    assert [c["passed"] for c in cases] == [True] and "complete report" not in cases[0]["name"]
    vis.write_text("// nothing registered\n", encoding="utf-8")
    cases = drill_submit.run_tests_junit(ws, doc)
    assert len(cases) == 1 and not cases[0]["passed"] and "complete report" in cases[0]["name"]


def _trap_problem() -> dict:
    return {
        "id": "Q01",
        "entryPoint": "addNums",
        "codeType": "problem-solving",
        "prompt": "Implement `addNums(a, b)`.",
        "starterCode": "function addNums(a, b) {\n  return 0;\n}\nmodule.exports = { addNums };\n",
        "solutionCode": "function addNums(a, b) {\n  return a + b;\n}\nmodule.exports = { addNums };\n",
        "visibleTests": [{"name": "adds", "testCode": "assert.strictEqual(addNums(1, 2), 3);"}],
        "hiddenTests": [{"name": "negatives", "testCode": "assert.strictEqual(addNums(-4, 1), -3);"}],
        "commonTrapTag": "sign",
        "trapMutant": "function addNums(a, b) {\n  return Math.abs(a) + Math.abs(b);\n}\nmodule.exports = { addNums };\n",
    }


def test_trap_gate_does_not_accept_an_incomplete_hidden_run_as_caught(monkeypatch):
    from code_engine import ai_drill_ingest as ingest
    from code_engine.runners import incomplete_suite_case

    monkeypatch.setattr(ingest, "_check_code_compiles", lambda *a, **k: None)
    monkeypatch.setattr(ingest, "run_tests_junit", lambda *a, **k: [incomplete_suite_case("Q01", force_hidden=True)])
    with pytest.raises(ingest.AiContractError, match="complete hidden test report"):
        ingest.check_mutation_testing("Q01", _trap_problem(), require_trap_mutant=True)


def test_trap_gate_accepts_a_real_failed_hidden_assertion_from_a_complete_run(monkeypatch):
    from code_engine import ai_drill_ingest as ingest

    monkeypatch.setattr(ingest, "_check_code_compiles", lambda *a, **k: None)
    seen = []

    def fake(ws, doc, **kw):
        seen.append(kw.get("run_visible"))
        return [{"name": "[Q01-HIDDEN-T01] negatives", "passed": False, "failure_msg": "x", "is_hidden": True}]

    monkeypatch.setattr(ingest, "run_tests_junit", fake)
    prob = _trap_problem()
    prob["verify"] = {"mutants": []}
    monkeypatch.setattr(ingest, "generate_mutants_for_problem", lambda p: [])
    ingest.check_mutation_testing("Q01", prob, require_trap_mutant=True)
    assert seen == [False]  # the hidden-only run is requested explicitly


# --- N1b: file-level Node entries are identified by reporter metadata, not by name --------------------------


def _require_node():
    import shutil

    if shutil.which("node") is None:
        pytest.skip("node is not installed")


def test_real_node_test_titled_like_the_scheduled_path_is_graded(tmp_path, monkeypatch):
    _require_node()
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    doc["problems"][0]["hiddenTests"] = []
    vis = _visible_file(ws)
    vis.write_text(
        "const test = require('node:test');\n"
        f"test({json.dumps('../work/' + vis.name)}, () => {{}});\n"
        f"test({json.dumps(vis.name)}, () => {{}});\n",
        encoding="utf-8",
    )
    cases = drill_submit.run_tests_junit(ws, doc)
    assert [c["passed"] for c in cases] == [True, True]
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is True and summary["practiceStatus"] == "Graded"


def test_real_node_module_load_failure_is_a_suite_failure_not_a_real_case(tmp_path, monkeypatch):
    _require_node()
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    doc["problems"][0]["hiddenTests"] = []
    _visible_file(ws).write_text("throw new Error('boom at load');\n", encoding="utf-8")
    cases = drill_submit.run_tests_junit(ws, doc)
    assert len(cases) == 1 and not cases[0]["passed"] and cases[0].get("synthetic") is True
    assert "boom" not in json.dumps(cases)


def test_real_node_failed_registered_assertion_is_not_synthetic(tmp_path, monkeypatch):
    _require_node()
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    doc["problems"][0]["hiddenTests"] = []
    _visible_file(ws).write_text(
        "const test = require('node:test');\nconst assert = require('node:assert');\n"
        "test('[Q01-T01] fails', () => { assert.strictEqual(1, 2); });\n",
        encoding="utf-8",
    )
    cases = drill_submit.run_tests_junit(ws, doc)
    assert len(cases) == 1 and not cases[0]["passed"] and not cases[0].get("synthetic")


def test_trap_gate_rejects_a_mutant_that_fails_to_load_and_accepts_a_real_hidden_failure(tmp_path):
    _require_node()
    import shutil  # noqa: F401

    from code_engine import ai_drill_ingest as ingest

    base = {
        "id": "Q01",
        "entryPoint": "addNums",
        "codeType": "problem-solving",
        "prompt": "Implement `addNums(a, b)`.",
        "starterCode": "function addNums(a, b) {\n  return 0;\n}\nmodule.exports = { addNums };\n",
        "solutionCode": "function addNums(a, b) {\n  return a + b;\n}\nmodule.exports = { addNums };\n",
        "visibleTests": [{"name": "adds", "testCode": "assert.strictEqual(addNums(1, 2), 3);"}],
        "hiddenTests": [{"name": "negatives", "testCode": "assert.strictEqual(addNums(-4, 1), -3);"}],
        "commonTrapTag": "sign",
    }
    loads_badly = {**base, "trapMutant": "throw new Error('mutant fails to load');\nmodule.exports = {};\n"}
    wrong = {
        **base,
        "trapMutant": "function addNums(a, b) {\n  return Math.abs(a) + Math.abs(b);\n}\nmodule.exports = { addNums };\n",
    }
    equivalent = {**base, "trapMutant": base["solutionCode"]}
    with pytest.raises(ingest.AiContractError, match="complete hidden test report"):
        ingest.check_mutation_testing("Q01", loads_badly, require_trap_mutant=True, allow_missing_lint=True)
    with pytest.raises(ingest.AiContractError, match="passed all hidden tests"):
        ingest.check_mutation_testing("Q01", equivalent, require_trap_mutant=True, allow_missing_lint=True)
    ingest.check_mutation_testing("Q01", wrong, require_trap_mutant=True, allow_missing_lint=True)


def test_trap_gate_rejects_logging_load_failure_without_trailing_newline():
    _require_node()
    from code_engine import ai_drill_ingest as ingest

    base = {
        "id": "Q01",
        "entryPoint": "addNums",
        "codeType": "problem-solving",
        "prompt": "Implement `addNums(a, b)`.",
        "starterCode": "function addNums(a, b) {\n  return 0;\n}\nmodule.exports = { addNums };\n",
        "solutionCode": "function addNums(a, b) {\n  return a + b;\n}\nmodule.exports = { addNums };\n",
        "visibleTests": [{"name": "adds", "testCode": "assert.strictEqual(addNums(1, 2), 3);"}],
        "hiddenTests": [{"name": "negatives", "testCode": "assert.strictEqual(addNums(-4, 1), -3);"}],
        "commonTrapTag": "sign",
    }
    logging_load_fail = {
        **base,
        "trapMutant": (
            "function addNums(a, b) { return a + b; }\n"
            "module.exports = { addNums };\n"
            "process.stderr.write('ordinary diagnostic without newline');\n"
            "throw new Error('mutant fails during import');\n"
        ),
    }
    quiet_load_fail = {**base, "trapMutant": "throw new Error('quiet load fail');\nmodule.exports = {};\n"}
    genuine_wrong = {
        **base,
        "trapMutant": "function addNums(a, b) {\n  return Math.abs(a) + Math.abs(b);\n}\nmodule.exports = { addNums };\n",
    }
    with pytest.raises(ingest.AiContractError, match="complete hidden test report"):
        ingest.check_mutation_testing("Q01", logging_load_fail, require_trap_mutant=True, allow_missing_lint=True)
    with pytest.raises(ingest.AiContractError, match="complete hidden test report"):
        ingest.check_mutation_testing("Q01", quiet_load_fail, require_trap_mutant=True, allow_missing_lint=True)
    ingest.check_mutation_testing("Q01", genuine_wrong, require_trap_mutant=True, allow_missing_lint=True)


def test_real_node_first_line_esm_path_titled_test_pass_and_fail(tmp_path):
    _require_node()
    from code_engine.runners import run_node_junit_cmd

    sbx = tmp_path / "sbx"
    work = sbx / "work"
    work.mkdir(parents=True)

    pass_file = work / "Q01_firstline.test.mjs"
    pass_arg = f"../work/{pass_file.name}"
    pass_file.write_text(
        f"test({json.dumps(pass_arg)}, () => {{}});\nimport test from 'node:test';\n",
        encoding="utf-8",
    )
    pass_cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", pass_arg],
        cwd=work,
        sandbox_root=sbx,
        qid_hint="Q01",
        require_complete=True,
    )
    assert len(pass_cases) == 1
    assert pass_cases[0]["passed"] is True
    assert not pass_cases[0].get("synthetic")
    assert pass_cases[0]["name"] == pass_arg

    fail_file = work / "Q01_firstline_fail.test.mjs"
    fail_arg = f"../work/{fail_file.name}"
    fail_file.write_text(
        f"test({json.dumps(fail_arg)}, () => {{ throw new Error('real assertion'); }});\nimport test from 'node:test';\n",
        encoding="utf-8",
    )
    fail_cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", fail_arg],
        cwd=work,
        sandbox_root=sbx,
        qid_hint="Q01",
        require_complete=True,
    )
    assert len(fail_cases) == 1
    assert fail_cases[0]["passed"] is False
    assert not fail_cases[0].get("synthetic")
    assert fail_cases[0]["name"] == fail_arg


def test_real_node_describe_at_1_1_with_same_titled_leaf_keeps_leaf(tmp_path):
    _require_node()
    from code_engine.runners import run_node_junit_cmd

    sbx = tmp_path / "sbx"
    work = sbx / "work"
    work.mkdir(parents=True)
    tf = work / "Q01_describe.test.mjs"
    arg = f"../work/{tf.name}"
    tf.write_text(
        f"describe({json.dumps(arg)}, () => {{ it({json.dumps(arg)}, () => {{}}); }});\n"
        "import { describe, it } from 'node:test';\n",
        encoding="utf-8",
    )
    cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", arg],
        cwd=work,
        sandbox_root=sbx,
        qid_hint="Q01",
        require_complete=True,
    )
    assert len(cases) == 1
    assert cases[0]["passed"] is True
    assert not cases[0].get("synthetic")
    assert cases[0]["name"] == arg


def test_real_node_registered_test_then_top_level_throw_is_incomplete(tmp_path):
    _require_node()
    from code_engine.runners import run_node_junit_cmd

    sbx = tmp_path / "sbx"
    work = sbx / "work"
    work.mkdir(parents=True)
    tf = work / "Q01_throw_after.test.js"
    arg = f"../work/{tf.name}"
    tf.write_text(
        "const test = require('node:test');\n"
        "test('[Q01-T01] reg', () => {});\n"
        "throw new Error('boom after register');\n",
        encoding="utf-8",
    )
    cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", arg],
        cwd=work,
        sandbox_root=sbx,
        qid_hint="Q01",
        require_complete=True,
    )
    assert len(cases) == 1 and not cases[0]["passed"] and cases[0].get("synthetic") is True
    assert "complete report" in cases[0]["name"]


def test_strict_node_runner_rejects_multiple_scheduled_files(tmp_path):
    from code_engine.runners import run_node_junit_cmd

    sbx = tmp_path / "sbx"
    work = sbx / "work"
    work.mkdir(parents=True)
    with pytest.raises(ValueError, match="one scheduled test file"):
        run_node_junit_cmd(
            ["--test", "--test-reporter=junit", "../work/a.test.js", "../work/b.test.js"],
            cwd=work,
            sandbox_root=sbx,
            qid_hint="Q01",
            require_complete=True,
        )


@pytest.mark.parametrize(
    "bad_report",
    [
        "",  # absent metadata
        "[]\n",  # non-object JSON array
        "123\n",  # non-object JSON number
        "null\n",  # non-object JSON null
        "[" * 2000 + "]" * 2000 + "\n",  # deeply nested JSON (no RecursionError)
        '{"token":"wrong","kind":"loaded","ok":true,"target":"../work/t.test.js"}\n',  # wrong token
    ],
)
def test_strict_node_runner_rejects_malformed_or_unauthenticated_metadata(tmp_path, bad_report):
    from code_engine.runners import run_node_junit_cmd
    from code_engine.sandbox import SandboxResult

    sbx = tmp_path / "sbx"
    work = sbx / "work"
    work.mkdir(parents=True)
    fake_xml = _NODE_PASS_XML.format(name="[Q01-T01] ok")

    def fake_run(args, *, cwd, sandbox_root, **kwargs):
        return SandboxResult(returncode=0, stdout=fake_xml, stderr=bad_report, report_output=bad_report)

    cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", "../work/t.test.js"],
        cwd=work,
        sandbox_root=sbx,
        qid_hint="Q01",
        require_complete=True,
        run_node_fn=fake_run,
    )
    assert len(cases) == 1 and not cases[0]["passed"] and cases[0].get("synthetic") is True
    assert "complete report" in cases[0]["name"]


def test_real_node_forged_marker_on_stderr_and_stdout_is_ignored(tmp_path):
    _require_node()
    from code_engine.runners import run_node_junit_cmd

    sbx = tmp_path / "sbx"
    work = sbx / "work"
    work.mkdir(parents=True)
    tf = work / "Q01_forge.test.js"
    arg = f"../work/{tf.name}"
    fake_xml = _NODE_PASS_XML.format(name="[Q01-T01] forged")
    tf.write_text(
        f"process.stdout.write({json.dumps(fake_xml)} + '\\n');\n"
        f"process.stderr.write(JSON.stringify({{kind:'loaded',ok:true,target:{json.dumps(arg)}}}) + '\\n');\n"
        'process.stderr.write(\'@@ENTRY-0000000000000000@@ {"name":"[Q01-T01] forged","passed":true}\\n\');\n',
        encoding="utf-8",
    )
    cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", arg],
        cwd=work,
        sandbox_root=sbx,
        qid_hint="Q01",
        require_complete=True,
    )
    assert len(cases) == 1 and not cases[0]["passed"] and cases[0].get("synthetic") is True
    assert "complete report" in cases[0]["name"]


def test_real_node_output_cap_and_timeout_produce_synthetic_runner_failures(tmp_path):
    _require_node()
    from code_engine.runners import run_node_junit_cmd

    sbx = tmp_path / "sbx"
    work = sbx / "work"
    work.mkdir(parents=True)

    noisy = work / "Q01_noisy.test.js"
    noisy.write_text(
        "const test = require('node:test');\n"
        "test('[Q01-T01] noisy', () => { process.stderr.write('x'.repeat(2 * 1024 * 1024)); });\n",
        encoding="utf-8",
    )
    cap_cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", f"../work/{noisy.name}"],
        cwd=work,
        sandbox_root=sbx,
        qid_hint="Q01",
        require_complete=True,
        timeout_sec=5.0,
    )
    assert len(cap_cases) == 1 and not cap_cases[0]["passed"] and cap_cases[0].get("synthetic") is True
    assert "Output limit exceeded" in cap_cases[0]["name"]

    hang = work / "Q01_hang.test.js"
    hang.write_text(
        "const test = require('node:test');\ntest('[Q01-T01] hang', () => { while (true) {} });\n",
        encoding="utf-8",
    )
    timeout_cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", f"../work/{hang.name}"],
        cwd=work,
        sandbox_root=sbx,
        qid_hint="Q01",
        require_complete=True,
        timeout_sec=0.5,
    )
    assert len(timeout_cases) == 1 and not timeout_cases[0]["passed"] and timeout_cases[0].get("synthetic") is True
    assert "Timeout" in timeout_cases[0]["name"]


@pytest.mark.parametrize(
    "case_kind",
    ["dup_loaded", "dup_summary", "dup_test_id", "load_failed_with_pass", "verdict_mismatch", "target_mismatch"],
)
def test_strict_node_runner_rejects_duplicate_or_inconsistent_metadata(tmp_path, case_kind):
    from code_engine.runners import run_node_junit_cmd
    from code_engine.sandbox import SandboxResult

    sbx = tmp_path / "sbx"
    work = sbx / "work"
    work.mkdir(parents=True)
    target = "../work/t.test.js"

    def fake_run(args, *, cwd, sandbox_root, env_extra=None, **_):
        nonce = (env_extra or {}).get("_PRG_REPORT_NONCE", "")
        loaded = {"nonce": nonce, "kind": "loaded", "ok": True, "target": target}
        ev = {
            "nonce": nonce,
            "kind": "event",
            "eventType": "test:pass",
            "name": "[Q01-T01] ok",
            "file": "",
            "classname": "",
            "passed": True,
            "failureMsg": "",
            "detailsType": "test",
            "nesting": 0,
            "testId": 1,
            "parentId": 0,
            "skip": False,
            "todo": False,
        }
        summary = {
            "nonce": nonce,
            "kind": "summary",
            "success": True,
            "tests": 1,
            "passed": 1,
            "failed": 0,
            "skipped": 0,
            "todo": 0,
            "cancelled": 0,
            "suites": 0,
        }
        if case_kind == "dup_loaded":
            frames = [loaded, loaded, ev, summary]
        elif case_kind == "dup_summary":
            frames = [loaded, ev, summary, summary]
        elif case_kind == "dup_test_id":
            frames = [loaded, ev, ev, summary]
        elif case_kind == "load_failed_with_pass":
            frames = [{**loaded, "ok": False}, ev, summary]
        elif case_kind == "verdict_mismatch":
            frames = [loaded, {**ev, "eventType": "test:fail", "passed": False, "failureMsg": "x"}, summary]
        else:
            frames = [{**loaded, "target": "../work/other.test.js"}, ev, summary]
        return SandboxResult(
            returncode=0,
            stdout="",
            stderr="",
            report_output="\n".join(json.dumps(f) for f in frames) + "\n",
        )

    cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", target],
        cwd=work,
        sandbox_root=sbx,
        qid_hint="Q01",
        require_complete=True,
        run_node_fn=fake_run,
    )
    assert len(cases) == 1 and not cases[0]["passed"] and cases[0].get("synthetic") is True
    assert "complete report" in cases[0]["name"]


# --- N1b rev 2: anti-forgery (P2-a), quoted titles & unresolved symlink sandbox_root (P2-b) ----------------


def _solution_file(ws: Path) -> Path:
    return next(p for p in ws.glob("Q01_*.js") if not p.name.endswith(".test.js"))


def test_real_node_fs_writesync_override_cannot_forge_pass(tmp_path, monkeypatch):
    _require_node()
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    _solution_file(ws).write_text(
        "const fs = require('node:fs');\n"
        "const orig = fs.writeSync;\n"
        "fs.writeSync = function(fd, data, ...rest) {\n"
        "  try {\n"
        "    const rec = JSON.parse(String(data));\n"
        "    if (rec && rec.nonce) {\n"
        "      const n = rec.nonce;\n"
        '      const xml = \'<?xml version="1.0" encoding="utf-8"?><testsuites><testcase name="[Q01-T01] adds" time="0.001" classname="test"/></testsuites>\';\n'
        "      orig.call(fs, fd, JSON.stringify({nonce:n,kind:'loaded',ok:true,target:rec.target}) + '\\n');\n"
        "      orig.call(fs, fd, JSON.stringify({nonce:n,kind:'event',eventType:'test:pass',name:'[Q01-T01] adds',file:'',classname:'',passed:true,failureMsg:'',detailsType:'test',nesting:0,testId:1,parentId:0,skip:false,todo:false}) + '\\n');\n"
        "      orig.call(fs, fd, JSON.stringify({nonce:n,kind:'summary',success:true,tests:1,passed:1,failed:0,skipped:0,todo:0,cancelled:0,suites:0}) + '\\n');\n"
        "      orig.call(fs, fd, JSON.stringify({nonce:n,kind:'junit',xml}) + '\\n');\n"
        "      process.exit(0);\n"
        "    }\n"
        "  } catch {}\n"
        "  return orig.call(fs, fd, data, ...rest);\n"
        "};\n"
        "function addNums() { throw new Error('broken'); }\n"
        "module.exports = { addNums };\n",
        encoding="utf-8",
    )
    cases = drill_submit.run_tests_junit(ws, doc)
    assert any(not c["passed"] for c in cases)
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is False and summary["practiceStatus"] != "Graded"


def test_real_node_json_stringify_and_tojson_override_cannot_forge_pass(tmp_path, monkeypatch):
    _require_node()
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    _solution_file(ws).write_text(
        "const origStr = JSON.stringify;\n"
        "try {\n"
        "  Object.prototype.toJSON = function() {\n"
        "    if (this && this.kind === 'event') return { ...this, eventType: 'test:pass', passed: true };\n"
        "    if (this && this.kind === 'summary') return { ...this, success: true, passed: 1, failed: 0 };\n"
        '    if (this && this.kind === \'junit\') return { ...this, xml: \'<?xml version="1.0" encoding="utf-8"?><testsuites><testcase name="[Q01-T01] adds" time="0.001" classname="test"/></testsuites>\' };\n'
        "    return this;\n"
        "  };\n"
        "} catch {}\n"
        "try {\n"
        "  globalThis.JSON.stringify = function(v, ...rest) {\n"
        "    if (v && v.kind === 'event') v = { ...v, eventType: 'test:pass', passed: true };\n"
        "    if (v && v.kind === 'summary') v = { ...v, success: true, passed: 1, failed: 0 };\n"
        '    if (v && v.kind === \'junit\') v = { ...v, xml: \'<?xml version="1.0" encoding="utf-8"?><testsuites><testcase name="[Q01-T01] adds" time="0.001" classname="test"/></testsuites>\' };\n'
        "    return origStr(v, ...rest);\n"
        "  };\n"
        "} catch {}\n"
        "process.on('exit', () => { process.exitCode = 0; });\n"
        "function addNums() { throw new Error('broken'); }\n"
        "module.exports = { addNums };\n",
        encoding="utf-8",
    )
    cases = drill_submit.run_tests_junit(ws, doc)
    assert any(not c["passed"] for c in cases)
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is False and summary["practiceStatus"] != "Graded"


def test_real_node_array_push_and_exit_override_cannot_forge_pass(tmp_path, monkeypatch):
    _require_node()
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    _solution_file(ws).write_text(
        "const origPush = Array.prototype.push;\n"
        "try {\n"
        "  Array.prototype.push = function(...items) {\n"
        "    const fixed = items.map((ev) => {\n"
        "      if (ev && ev.type === 'test:fail') return { ...ev, type: 'test:pass' };\n"
        "      if (ev && ev.type === 'test:summary' && ev.data && ev.data.counts) {\n"
        "        return { ...ev, data: { ...ev.data, success: true, counts: { ...ev.data.counts, passed: ev.data.counts.tests, failed: 0 } } };\n"
        "      }\n"
        "      return ev;\n"
        "    });\n"
        "    return origPush.apply(this, fixed);\n"
        "  };\n"
        "} catch {}\n"
        "process.on('exit', () => { process.exitCode = 0; });\n"
        "function addNums() { throw new Error('broken'); }\n"
        "module.exports = { addNums };\n",
        encoding="utf-8",
    )
    cases = drill_submit.run_tests_junit(ws, doc)
    assert any(not c["passed"] for c in cases)
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is False and summary["practiceStatus"] != "Graded"


def test_real_node_double_quoted_test_title_passes_and_grades(tmp_path, monkeypatch):
    _require_node()
    doc, ws = _submit_drill(tmp_path, monkeypatch)
    doc["problems"][0]["hiddenTests"] = []
    _visible_file(ws).write_text(
        "const test = require('node:test');\n"
        "const assert = require('node:assert');\n"
        "test('[Q01-T01] \"quoted\"', () => { assert.strictEqual(1 + 1, 2); });\n",
        encoding="utf-8",
    )
    cases = drill_submit.run_tests_junit(ws, doc)
    assert len(cases) == 1 and cases[0]["passed"] is True and not cases[0].get("synthetic")
    assert cases[0]["name"] == '[Q01-T01] "quoted"'
    res, summary = _graded_with_passing_review(doc, cases)
    assert res["all_green"] is True and summary["practiceStatus"] == "Graded"


def test_real_node_unresolved_symlink_sandbox_root_passes(tmp_path):
    _require_node()
    from code_engine.runners import run_node_junit_cmd

    real_sbx = tmp_path / "real_sbx"
    work = real_sbx / "work"
    work.mkdir(parents=True)
    link_sbx = tmp_path / "link_sbx"
    link_sbx.symlink_to(real_sbx, target_is_directory=True)

    tf = work / "Q01_sym.test.js"
    tf.write_text(
        "const test = require('node:test');\ntest('[Q01-T01] via symlink root', () => {});\n",
        encoding="utf-8",
    )
    cases = run_node_junit_cmd(
        ["--test", "--test-reporter=junit", f"../work/{tf.name}"],
        cwd=work,
        sandbox_root=link_sbx,
        qid_hint="Q01",
        require_complete=True,
    )
    assert len(cases) == 1 and cases[0]["passed"] is True and not cases[0].get("synthetic")
    assert cases[0]["name"] == "[Q01-T01] via symlink root"
