"""Step-detail contract, strict CLI, and shrink-only fingerprint baseline."""

import json
from pathlib import Path

import pytest

from math_engine import ai_drill_ingest as ingest
from math_engine.step_fields import step_detail_errors, step_field_errors

ROOT = Path(__file__).resolve().parents[1]
PILOT = "DRL-MTH-T02-C01-U01-07"
PILOT_PATH = Path("drills/data/MTH-T02-C01-U01") / f"{PILOT}.json"
UNIT = "MTH-T01-C01-U01"
DRILL = f"DRL-{UNIT}-01"
VARIANT = f"VAR-{UNIT}-01"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def test_pilot_passes_strict_gates(tmp_path, monkeypatch, capsys):
    doc = json.loads((ROOT / PILOT_PATH).read_bytes())
    pilot = next(p for p in doc["problems"] if p["id"] == "Q03")
    doc["problems"] = [pilot]
    assert len(pilot["steps"]) == 17
    assert step_field_errors(pilot) == []
    assert step_detail_errors(pilot) == []
    assert ingest.validate_ai_problem_contract(pilot)
    saved_gates = json.dumps(pilot["qualityGates"], sort_keys=True)
    assert ingest.verify_problem(pilot)
    assert json.dumps(pilot["qualityGates"], sort_keys=True) == saved_gates
    assert ingest.check_ai_drill(doc, allow_step_detail_baseline=False) == []
    assert "Q03" not in ingest.load_step_detail_baseline(ROOT)["drills"].get(PILOT, {})
    path = tmp_path / PILOT_PATH.name
    write(path, doc)
    monkeypatch.setenv("DRILLS_DATA_DIR", str(tmp_path))
    assert ingest.main(["--ingest-file", str(path), "--check", "--strict-steps", "--no-originality"]) == 0
    assert "OK: all 1 problems pass checked gates" in capsys.readouterr().out


@pytest.fixture
def saved(tmp_path):
    problem = {
        "id": "Q01",
        "display": "2x = 8",
        "prompt": "Synthetic gate fixture.",
        "steps": [{"latex": "x = 4", "explain": "Find the result."}],
    }
    variant = {**problem, "variantId": VARIANT}
    drill_file = tmp_path / "drills" / "data" / UNIT / f"{DRILL}.json"
    variant_file = tmp_path / "drills" / "variants" / f"{UNIT}.json"
    baseline = {
        "drills": {DRILL: {"Q01": ingest.problem_step_fingerprint(problem)}},
        "variants": {UNIT: {VARIANT: ingest.problem_step_fingerprint(variant)}},
    }
    write(drill_file, {"drillId": DRILL, "problems": [problem]})
    write(variant_file, {"unitCode": UNIT, "variants": [variant]})
    write(tmp_path / ingest.STEP_DETAIL_BASELINE_PATH, baseline)
    return problem, drill_file, variant_file, baseline


@pytest.mark.parametrize("field", ["steps", "prompt", "display"])
def test_fingerprint_blocks_changes_to_any_authored_field(tmp_path, saved, field):
    problem, drill_file, _, baseline = saved
    assert ingest.check_step_detail_gate(tmp_path)[0]
    ingest.validate_step_detail(problem, drill_id=DRILL, baseline=baseline)
    with pytest.raises(ingest.AiContractError):
        ingest.validate_step_detail(problem)
    if field == "steps":
        problem["steps"][0]["explain"] += " Check it."
    else:
        problem[field] += " "
    write(drill_file, {"drillId": DRILL, "problems": [problem]})
    passed, report = ingest.check_step_detail_gate(tmp_path)
    assert not passed and "fingerprint mismatch" in report and DRILL in report
    assert problem["prompt"] not in report
    with pytest.raises(ingest.AiContractError):
        ingest.validate_step_detail(problem, drill_id=DRILL, baseline=baseline)


def test_fixed_removed_and_quarantined_entries_are_stale(tmp_path, saved):
    problem, drill_file, variant_file, _ = saved
    problem["steps"][0]["op"] = "÷2"
    write(drill_file, {"drillId": DRILL, "problems": [problem]})
    write(variant_file, {"unitCode": UNIT, "status": "quarantined", "variants": [{**problem, "variantId": VARIANT}]})
    passed, report = ingest.check_step_detail_gate(tmp_path)
    assert not passed
    assert report.count("Stale step-detail baseline entry") == 2
    drill_file.unlink()
    assert "Stale step-detail baseline entry" in ingest.check_step_detail_gate(tmp_path)[1]


@pytest.mark.parametrize(
    "bad_json",
    [
        "{",
        '{"drills": {}, "variants": {}, "drills": {}}',
        '{"drills": {"DRL": {"Q01": "bad"}}, "variants": {}}',
        '{"drills": {"DRL": {"Q01": "one", "Q01": "two"}}, "variants": {}}',
        '{"drills": {"DRL": {"Q01": "' + "A" * 64 + '"}}, "variants": {}}',
    ],
)
def test_malformed_and_duplicate_baseline_entries_fail(tmp_path, saved, bad_json):
    (tmp_path / ingest.STEP_DETAIL_BASELINE_PATH).write_text(bad_json, encoding="utf-8")
    with pytest.raises(ingest.AiContractError):
        ingest.load_step_detail_baseline(tmp_path)
    assert not ingest.check_step_detail_gate(tmp_path)[0]


def test_new_violations_and_duplicate_canonical_ids_fail(tmp_path, saved):
    problem, drill_file, _, baseline = saved
    baseline["drills"] = {}
    write(tmp_path / ingest.STEP_DETAIL_BASELINE_PATH, baseline)
    assert "Unbaselined step-detail violation" in ingest.check_step_detail_gate(tmp_path)[1]
    write(drill_file, {"drillId": DRILL, "problems": [problem, problem]})
    assert "Duplicate or invalid canonical item ID" in ingest.check_step_detail_gate(tmp_path)[1]


def test_canonical_baseline_is_current():
    passed, report = ingest.check_step_detail_gate(ROOT)
    assert passed, report


def test_refreshing_a_published_fingerprint_cannot_grandfather_edits(tmp_path, saved, monkeypatch):
    problem, drill_file, _, baseline = saved
    published = json.loads(json.dumps(baseline))
    monkeypatch.setattr(ingest, "_published_step_detail_baseline", lambda _root: published)
    problem["steps"][0]["explain"] = "Renaming the explanation changes the fingerprint."
    baseline["drills"][DRILL]["Q01"] = ingest.problem_step_fingerprint(problem)
    write(drill_file, {"drillId": DRILL, "problems": [problem]})
    write(tmp_path / ingest.STEP_DETAIL_BASELINE_PATH, baseline)
    passed, report = ingest.check_step_detail_gate(tmp_path)
    assert not passed and "Added or refreshed step-detail baseline entry" in report
