"""math_engine.gate_sweep: report-only sweep of baseline-backed gates (synthetic corpus, no real drills)."""

import builtins
import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from math_engine import ai_drill_ingest as ai
from math_engine import gate_sweep as gs

SECRET = "ZZ-PROMPT-SECRET-7731"
FAKE_BASE_GATE = """
import json
from pathlib import Path
def _step_detail_items(root):
    for p in sorted((Path(root) / "drills" / "data").glob("MTH-*/*.json")):
        d = json.loads(p.read_text())
        for prob in d["problems"]:
            yield "drills", d["drillId"], prob["id"], prob
    for p in sorted((Path(root) / "drills" / "variants").glob("*.json")):
        d = json.loads(p.read_text())
        for prob in d["variants"]:
            yield "variants", d["unitCode"], prob["variantId"], prob
# the base ref's step-detail gate flags Q01 only; its other gates do not exist yet
step_detail_errors = lambda prob: ["bad"] if prob.get("id") == "Q01" else []
problem_step_fingerprint = lambda prob: "0" * 64
load_step_detail_baseline = lambda root: {"drills": {}, "variants": {}}
sentence_final_math_period_errors = lambda prob: []
problem_math_period_fingerprint = lambda prob: "0" * 64
load_math_period_baseline = lambda root: {"drills": {}, "variants": {}}
collect_short_l2_problems = lambda root: ({}, 0)
collect_short_l2_variants = lambda root: ({}, 0)
load_l2_step_floor_baseline = lambda root: {"drills": {}, "variants": {}}
"""


def _corpus(root: Path) -> None:
    drills = root / "drills" / "data" / "MTH-T09-C01-U01"
    drills.mkdir(parents=True)
    probs = [
        {"id": "Q01", "prompt": f"{SECRET} first", "display": "x", "steps": [{"latex": "x", "explain": SECRET}]},
        {"id": "Q02", "prompt": f"{SECRET} second", "display": "y", "steps": [{"latex": "y", "explain": SECRET}]},
    ]
    (drills / "DRL-MTH-T09-C01-U01-01.json").write_text(
        json.dumps({"drillId": "DRL-MTH-T09-C01-U01-01", "problems": probs}), encoding="utf-8"
    )
    (root / "drills" / "variants").mkdir(parents=True)
    (root / "drills" / "variants" / "MTH-T09-C01-U01.json").write_text(
        json.dumps({"unitCode": "MTH-T09-C01-U01", "variants": []}), encoding="utf-8"
    )
    (root / "tests" / "data").mkdir(parents=True)


def _flag(*ids):
    return lambda prob: ["bad"] if prob.get("id") in ids else []


def _tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode() + p.read_bytes())
    return h.hexdigest()


@pytest.fixture()
def corpus(tmp_path):
    _corpus(tmp_path)
    return tmp_path


def test_baseline_exempt_hit_is_counted(corpus, monkeypatch):
    monkeypatch.setattr(ai, "step_detail_errors", _flag("Q01"))
    prob = json.loads((corpus / "drills/data/MTH-T09-C01-U01/DRL-MTH-T09-C01-U01-01.json").read_text())["problems"][0]
    baseline = {"drills": {"DRL-MTH-T09-C01-U01-01": {"Q01": ai.problem_step_fingerprint(prob)}}, "variants": {}}
    (corpus / "tests/data/step_detail_baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
    # the normal gate accepts this item because it is baselined ...
    ai.validate_step_detail(prob, drill_id="DRL-MTH-T09-C01-U01-01", baseline=baseline)
    # ... and the sweep still counts it, marked as exempt
    entry = gs.collect(corpus)["step-detail"]
    assert entry["hits"] == [["drills", "DRL-MTH-T09-C01-U01-01", "Q01"]]
    assert (entry["items"], entry["exempt"], entry["error"]) == (2, 1, None)


def test_sweep_writes_nothing_and_never_opens_for_write(corpus, monkeypatch, capsys):
    monkeypatch.setattr(ai, "step_detail_errors", _flag("Q01", "Q02"))
    (corpus / "tests/data/step_detail_baseline.json").write_text('{"drills":{},"variants":{}}', encoding="utf-8")
    before = _tree_hash(corpus)
    real_open = builtins.open

    def guarded(file, mode="r", *a, **k):
        if isinstance(file, (str, os.PathLike)) and any(c in mode for c in "wax+"):
            raise AssertionError(f"sweep opened a file for writing: {file}")
        return real_open(file, mode, *a, **k)

    monkeypatch.setattr(builtins, "open", guarded)
    assert gs.main(["--root", str(corpus)]) == 0
    assert gs.main(["--root", str(corpus), "--json"]) == 0
    monkeypatch.undo()
    assert _tree_hash(corpus) == before  # baselines and drills byte-identical
    out = capsys.readouterr().out
    assert "step-detail: 2 hit(s)" in out and "0 baseline-exempt, 2 unbaselined" in out


def test_output_has_ids_and_counts_only(corpus, monkeypatch, capsys):
    monkeypatch.setattr(ai, "step_detail_errors", _flag("Q01"))
    assert gs.main(["--root", str(corpus)]) == 0
    assert gs.main(["--root", str(corpus), "--json"]) == 0
    out = capsys.readouterr().out
    assert SECRET not in out and "first" not in out and "second" not in out
    assert gs.format_report(gs.collect(corpus), None, None, None).count(SECRET) == 0


@pytest.mark.parametrize(
    "flag", ["--write", "--update-baseline", "--refresh", "--fix", "--apply", "--output", "-o", "--update=1"]
)
def test_write_like_flags_are_rejected(flag, capsys):
    assert gs.main([flag]) == 2
    assert "report-only" in capsys.readouterr().err


def test_unknown_flag_and_abbreviation_rejected():
    with pytest.raises(SystemExit) as exc:
        gs.main(["--baselin"])  # no abbreviation magic toward a future write flag
    assert exc.value.code == 2


def test_missing_base_ref_fails_clearly(corpus, capsys):
    subprocess.run(["git", "init", "-q", str(corpus)], check=True)
    assert gs.main(["--root", str(corpus), "--base", "no-such-ref"]) == 2
    err = capsys.readouterr().err
    assert "no-such-ref" in err and "not found" in err


def test_delta_between_base_gate_code_and_head_gate_code(corpus, monkeypatch, capsys):
    base_pkg = corpus / "math_engine"
    base_pkg.mkdir()
    (base_pkg / "__init__.py").write_text("", encoding="utf-8")
    (base_pkg / "ai_drill_ingest.py").write_text(FAKE_BASE_GATE, encoding="utf-8")
    git = ["git", "-C", str(corpus), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "math_engine"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    # head gate code flags Q02 instead of Q01: Q02 is new, Q01 is cleared
    monkeypatch.setattr(ai, "step_detail_errors", _flag("Q02"))
    head = gs.collect(corpus)
    real_mkdtemp, made = gs.tempfile.mkdtemp, []
    monkeypatch.setattr(gs.tempfile, "mkdtemp", lambda **k: made.append(real_mkdtemp(**k)) or made[-1])
    sha, base = gs.collect_at_ref(corpus, "HEAD")
    assert len(sha) == 7 and [tuple(h) for h in base["step-detail"]["hits"]] == [
        ("drills", "DRL-MTH-T09-C01-U01-01", "Q01")
    ]
    diff = gs.delta(head, base)
    assert diff["step-detail"] == {
        "new": [["drills", "DRL-MTH-T09-C01-U01-01", "Q02"]],
        "cleared": [["drills", "DRL-MTH-T09-C01-U01-01", "Q01"]],
        "error": None,
    }
    assert diff["math-period"] == {"new": [], "cleared": [], "error": None}
    assert gs.main(["--root", str(corpus), "--base", "HEAD"]) == 0
    out = capsys.readouterr().out
    assert "step-detail: +1 new hit(s), -1 cleared hit(s)" in out and "NEW drills DRL-MTH-T09-C01-U01-01 Q02" in out
    assert SECRET not in out
    assert made and not Path(made[0]).exists()  # this run's temp export was removed


def test_gate_missing_at_base_is_reported_not_crashed(corpus):
    report = {g: {"items": None, "hits": [], "exempt": None, "error": "AttributeError"} for g in gs.GATES}
    assert "unavailable (AttributeError)" in gs.format_report(report, None, None, None)


def test_real_gate_names_exist():
    """The sweep reuses these gate internals; a rename must update the sweep (and its docs) in the same PR."""
    for name in (
        "step_detail_errors",
        "sentence_final_math_period_errors",
        "problem_step_fingerprint",
        "problem_math_period_fingerprint",
        "load_step_detail_baseline",
        "load_math_period_baseline",
        "collect_short_l2_problems",
        "collect_short_l2_variants",
        "load_l2_step_floor_baseline",
        "_step_detail_items",
    ):
        assert hasattr(ai, name), name


def _report(**errors):
    rep = {g: {"items": 1, "hits": [["drills", "D", "Q01"]], "exempt": 1, "error": None} for g in gs.GATES}
    for gate, err in errors.items():
        rep[gate.replace("_", "-")] = {"items": None, "hits": [], "exempt": None, "error": err}
    return rep


def test_base_error_makes_the_delta_unavailable_not_all_new():
    diff = gs.delta(_report(), _report(l2_step_floor="AttributeError"))
    assert diff["l2-step-floor"] == {"new": None, "cleared": None, "error": "base: AttributeError"}
    assert diff["step-detail"] == {"new": [], "cleared": [], "error": None}
    text = gs.format_report(_report(), "abc1234", "origin/main", diff)
    assert "l2-step-floor: delta unavailable (base: AttributeError)" in text and "+1 new" not in text.split("Delta")[1]


def test_head_error_makes_the_delta_unavailable_and_keeps_json_error():
    diff = gs.delta(_report(math_period="KeyError"), _report())
    assert diff["math-period"]["error"] == "head: KeyError" and diff["math-period"]["new"] is None
    both = gs.delta(_report(math_period="KeyError"), _report(math_period="ValueError"))
    assert both["math-period"]["error"] == "base: ValueError, head: KeyError"
    assert json.dumps(diff)  # serialisable, error class only


def test_main_exits_3_when_a_delta_is_unavailable_and_prints_the_gate(corpus, monkeypatch, capsys):
    monkeypatch.setattr(gs, "collect", lambda root: _report())
    monkeypatch.setattr(gs, "collect_at_ref", lambda root, ref: ("abc1234", _report(step_detail="RuntimeError")))
    assert gs.main(["--root", str(corpus), "--base", "origin/main"]) == gs.EXIT_DELTA_UNAVAILABLE == 3
    captured = capsys.readouterr()
    assert "step-detail: delta unavailable (base: RuntimeError)" in captured.out
    assert "unavailable for step-detail" in captured.err
    assert gs.main(["--root", str(corpus), "--base", "origin/main", "--json"]) == 3
    assert json.loads(capsys.readouterr().out)["delta"]["step-detail"]["error"] == "base: RuntimeError"


def test_failed_base_driver_still_removes_its_temp_dir(corpus, monkeypatch):
    base_pkg = corpus / "math_engine"
    base_pkg.mkdir()
    (base_pkg / "__init__.py").write_text("", encoding="utf-8")
    (base_pkg / "ai_drill_ingest.py").write_text("raise SystemExit(5)\n", encoding="utf-8")
    git = ["git", "-C", str(corpus), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "math_engine"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    real_mkdtemp, made = gs.tempfile.mkdtemp, []
    monkeypatch.setattr(gs.tempfile, "mkdtemp", lambda **k: made.append(real_mkdtemp(**k)) or made[-1])
    with pytest.raises(ValueError, match="could not be run"):
        gs.collect_at_ref(corpus, "HEAD")
    assert made and not Path(made[0]).exists()


def test_head_gate_error_without_base_exits_3_with_class_name_only(corpus, monkeypatch, capsys):
    monkeypatch.setattr(gs, "collect", lambda root: _report(math_period="KeyError"))
    assert gs.main(["--root", str(corpus)]) == gs.EXIT_DELTA_UNAVAILABLE
    captured = capsys.readouterr()
    assert "math-period: unavailable (KeyError)" in captured.out
    assert "unavailable for math-period" in captured.err and SECRET not in captured.out + captured.err
    monkeypatch.setattr(gs, "collect", lambda root: _report())
    assert gs.main(["--root", str(corpus)]) == 0
