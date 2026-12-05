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


def quotient_problem(steps):
    return {
        "display": r"2 \cdot \frac{9 + 6i}{3}",
        "answerSpec": {"type": "complex"},
        "steps": steps,
    }


FULL_FRACTION = r"\frac{18 + 12i}{3}"
SPLIT_QUOTIENT = r"\frac{18}{3} + \frac{12}{3}i"


def test_full_fraction_can_be_work_or_previous_result():
    assert step_detail_errors(quotient_problem([{"latex": SPLIT_QUOTIENT, "work": [FULL_FRACTION]}])) == []
    problem = quotient_problem([{"latex": FULL_FRACTION}, {"latex": SPLIT_QUOTIENT}])
    problem["display"] = FULL_FRACTION
    assert step_detail_errors(problem) == []


@pytest.mark.parametrize("reverse", [False, True], ids=["fraction-first", "fraction-second"])
@pytest.mark.parametrize(
    ("other_side", "valid"),
    [
        (FULL_FRACTION, True),
        (r"2 \cdot \frac{9 + 6i}{3}", False),
        (r"\frac{18 + 12i}{4}", False),
        (r"\frac{18 + 12i + 0}{3}", False),
        (rf"\frac{{3({SPLIT_QUOTIENT})}}{{3}}", False),
    ],
    ids=["equivalent", "product", "inequivalent", "padded", "recombined"],
)
def test_whole_fraction_on_the_other_side_of_a_split(other_side, valid, reverse):
    product = quotient_problem([])["display"]
    origin = (other_side, product)
    result = (other_side, SPLIT_QUOTIENT)
    if reverse:
        origin, result = origin[::-1], result[::-1]
    # Keep the quotient in the history without making the target a same-equation expansion.
    problem = quotient_problem([{"latex": " = ".join(origin)}, {"latex": "1 = 1"}, {"latex": " = ".join(result)}])
    errors = step_detail_errors(problem)
    if valid:
        assert errors == []
    else:
        assert any("one equivalent fraction" in error for error in errors)


def test_first_step_can_split_the_display_fraction_in_work():
    problem = quotient_problem([{"latex": "6 + 4i", "work": [SPLIT_QUOTIENT]}])
    assert any("one equivalent fraction" in error for error in step_detail_errors(problem))
    problem["display"] = FULL_FRACTION
    assert step_field_errors(problem) == []
    assert step_detail_errors(problem) == []


@pytest.mark.parametrize(
    "steps",
    [
        [{"latex": SPLIT_QUOTIENT}],
        [{"latex": SPLIT_QUOTIENT, "work": [r"\frac{18 + 12i}{4}"]}],
        [{"latex": SPLIT_QUOTIENT, "work": [rf"{FULL_FRACTION} + 0"]}],
        [{"latex": SPLIT_QUOTIENT, "work": [r"\frac{1 \cdot (18 + 12i)}{3}"]}],
        [{"latex": SPLIT_QUOTIENT, "work": [rf"\frac{{3({SPLIT_QUOTIENT})}}{{3}}"]}],
        [{"latex": SPLIT_QUOTIENT, "work": ["6 + 4i", FULL_FRACTION]}],
        [{"latex": SPLIT_QUOTIENT, "work": [r"\frac{12}{3}i + \frac{18}{3}"]}],
        [{"latex": r"\frac{18 + 12i + 0}{3}"}, {"latex": SPLIT_QUOTIENT}],
        [{"latex": r"\frac{18}{3}"}, {"latex": SPLIT_QUOTIENT}],
    ],
    ids=[
        "missing",
        "inequivalent",
        "zero",
        "unit-factor",
        "recombined",
        "late",
        "reordered",
        "padded-step",
        "two-fake-steps",
    ],
)
def test_complex_quotient_requires_a_whole_fraction(steps):
    assert any("one equivalent fraction" in error for error in step_detail_errors(quotient_problem(steps)))


def test_grouped_result_still_requires_a_fraction_in_work_or_previous_step():
    grouped = rf"\begin{{gathered}}{FULL_FRACTION} \\ {SPLIT_QUOTIENT}\end{{gathered}}"
    assert any(
        "one equivalent fraction" in error for error in step_detail_errors(quotient_problem([{"latex": grouped}]))
    )


def substitution_problem(steps, *, definition="x = 5", formula="a = 3x + 4"):
    return {
        "display": definition,
        "steps": [{"latex": definition}, {"latex": formula}, *steps],
    }


def test_substitution_can_be_work_or_its_own_step():
    written = "a = 3(5) + 4"
    assert step_detail_errors(substitution_problem([{"latex": "a = 19", "work": [written]}])) == []
    assert step_detail_errors(substitution_problem([{"latex": written}, {"latex": "a = 19"}])) == []
    symbolic = substitution_problem([{"latex": "a = 3(y + 2) + 4"}], definition="x = y + 2")
    assert step_detail_errors(symbolic) == []


@pytest.mark.parametrize(
    ("previous_right", "result_left", "valid"),
    [
        (None, "3(5) + 4", True),
        ("3(5) + 4", "3(5) + 4", True),
        ("3(5) + 4", "15 + 4", True),
        ("15 + 4", "3(5) + 4", False),
        ("15 + 4", "15 + 4", False),
        ("3(5) + 4 + 0", "15 + 4", False),
        ("3(6) + 4", "15 + 4", False),
    ],
    ids=["current-side", "both-lines", "previous-side", "late", "missing", "padded", "inequivalent"],
)
def test_substitution_visible_in_successive_equalities(previous_right, result_left, valid):
    lines = ["x = 5", "y = 5", "3x + 4 = 3y + 4"]
    if previous_right is not None:
        lines.append(f"3x + 4 = {previous_right}")
    lines.append(f"{result_left} = 19")
    problem = {
        "display": "x = 5, y = 5",
        "steps": [{"latex": line} for line in lines],
    }
    errors = step_detail_errors(problem)
    if valid:
        assert errors == []
    else:
        assert any("substituted expression" in error for error in errors)


@pytest.mark.parametrize("coefficient", ["-", "-4"], ids=["unit", "nonunit"])
def test_negative_imaginary_coefficient_requires_visible_substitution(coefficient):
    value = "-1" if coefficient == "-" else coefficient
    result = f"z = x {coefficient}i"
    problem = substitution_problem([{"latex": result}], definition=f"y = {value}", formula="z = x + yi")
    problem["answerSpec"] = {"type": "complex"}
    assert any("substituted expression" in error for error in step_detail_errors(problem))

    written = f"z = x + ({value})i"
    problem["steps"][-1]["work"] = [written]
    assert step_field_errors(problem) == []
    assert step_detail_errors(problem) == []

    del problem["steps"][-1]["work"]
    problem["steps"].insert(-1, {"latex": written})
    assert step_detail_errors(problem) == []


@pytest.mark.parametrize(
    "steps",
    [
        [{"latex": "a = 19"}],
        [{"latex": "a = 19", "work": ["a = 3(6) + 4"]}],
        [{"latex": "a = 19", "work": ["a = 3(5) + 4 + 0"]}],
        [{"latex": "a = 19", "work": [r"a = 3(5) \cdot 1 + 4"]}],
        [{"latex": "a = 19", "work": ["a = 15 + 4", "a = 3(5) + 4"]}],
        [{"latex": "a = 15 + 4", "work": ["a = 4 + 15"]}],
        [{"latex": "a = 15 + 4"}, {"latex": "a = 19"}],
        [{"latex": "a = 3(5) + 4 + 0"}, {"latex": "a = 19"}],
    ],
    ids=["missing", "inequivalent", "zero", "unit-factor", "late", "reordered", "two-fake-steps", "padded-step"],
)
def test_substitution_requires_the_unsimplified_form(steps):
    assert any("substituted expression" in error for error in step_detail_errors(substitution_problem(steps)))


def test_hidden_symbolic_substitution_fails():
    problem = substitution_problem([{"latex": "a = 3y + 10"}], definition="x = y + 2")
    assert any("substituted expression" in error for error in step_detail_errors(problem))


def test_substitution_into_a_bare_expression():
    problem = substitution_problem([{"latex": "19"}], formula="3x + 4")
    assert any("substituted expression" in error for error in step_detail_errors(problem))
    problem["steps"][-1]["work"] = ["3(5) + 4"]
    assert step_detail_errors(problem) == []


def test_pilot_passes_strict_gates(tmp_path, monkeypatch, capsys):
    doc = json.loads((ROOT / PILOT_PATH).read_bytes())
    pilot = next(p for p in doc["problems"] if p["id"] == "Q03")
    doc["problems"] = [pilot]
    assert len(pilot["steps"]) == 17
    assert step_field_errors(pilot) == []
    assert step_detail_errors(pilot) == []
    mp_stored = ingest.load_math_period_baseline(ROOT)["drills"].get(PILOT, {}).get("Q03")
    assert mp_stored == ingest.problem_math_period_fingerprint(pilot)
    assert ingest.validate_ai_problem_contract(
        pilot,
        legacy_math_period=mp_stored == ingest.problem_math_period_fingerprint(pilot),
    )
    saved_gates = json.dumps(pilot["qualityGates"], sort_keys=True)
    assert ingest.verify_problem(pilot)
    assert json.dumps(pilot["qualityGates"], sort_keys=True) == saved_gates
    assert ingest.check_ai_drill(doc, allow_step_detail_baseline=False, allow_math_period_baseline=True) == []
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
