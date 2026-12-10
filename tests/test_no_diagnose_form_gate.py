"""No-diagnose-form gate (rule of 2026-12-09): new math drills and Similars reject diagnose-form / verify.flaw; legacy items stay valid via allowlist."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from math_engine import ai_drill_ingest, variant_bank

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = ROOT / ".claude" / "skills" / "new-math-drill" / "template"


def _template_draft() -> dict:
    return json.loads((TEMPLATE_DIR / "draft.json").read_text(encoding="utf-8"))


def _with_l2_parent(problem: dict, drills_data: Path) -> dict:
    unit = "MTH-TEMPLATE"
    drill_id = "DRL-MTH-TEMPLATE-01"
    unit_dir = drills_data / unit
    unit_dir.mkdir(parents=True, exist_ok=True)
    parent = copy.deepcopy(problem)
    parent["id"] = "Q01"
    (unit_dir / f"{drill_id}.json").write_text(
        json.dumps({"drillId": drill_id, "unitCode": unit, "problems": [parent]}),
        encoding="utf-8",
    )
    return problem | {"parentDrillId": drill_id, "parentProblemId": "Q01"}


@pytest.mark.parametrize(
    "mutator",
    [
        lambda p: p.__setitem__("form", "diagnose"),
        lambda p: p.__setitem__("verify", {"flaw": {"line": 1, "reason": "Sign error."}}),
        lambda p: p.__setitem__(
            "blindSolve",
            {
                "task": "diagnose",
                "setup": "given",
                "strategy": "prescribed",
                "check": "none",
                "reverse": False,
                "steps": 3,
            },
        ),
        lambda p: p.update(
            {
                "answerSpec": {"type": "choice", "options": ["Line 1", "Line 2"], "answer": "Line 1"},
                "verify": {"flaw": {"line": 1, "reason": "Sign error."}},
            }
        ),
    ],
    ids=["form-diagnose", "verify-flaw", "blind-solve-diagnose", "find-the-flaw-choice"],
)
def test_check_ai_drill_rejects_new_diagnose_problem(mutator) -> None:
    draft = _template_draft()
    prob = copy.deepcopy(draft["problems"][1])
    mutator(prob)
    draft["problems"] = [prob]

    errors = ai_drill_ingest.check_ai_drill(draft, vault_dir=str(TEMPLATE_DIR))
    assert any("Diagnose form" in err for err in errors), errors


def test_add_variants_rejects_new_similar_with_flaw(tmp_path: Path) -> None:
    draft = _template_draft()
    flaw_similar = _with_l2_parent(copy.deepcopy(draft["problems"][1]), tmp_path / "drills_data")
    flaw_similar["verify"] = {"flaw": {"line": 2, "reason": "Dropped minus sign."}}
    flaw_similar["review"] = {"verdict": "pass", "note": "Fixture flaw variant."}

    variants_dir = tmp_path / "variants"
    variants_dir.mkdir()
    with pytest.raises(variant_bank.VariantBankError, match="Diagnose form"):
        variant_bank.add_variants(
            {"unitCode": "MTH-TEMPLATE", "variants": [flaw_similar]},
            variants_dir=str(variants_dir),
            data_root=str(tmp_path / "drills_data"),
            vault_dir=str(TEMPLATE_DIR),
        )
    assert not (variants_dir / "MTH-TEMPLATE.json").exists()


def test_template_draft_passes_no_diagnose_gate() -> None:
    draft = _template_draft()
    for prob in draft["problems"]:
        assert not ai_drill_ingest.has_diagnose_form(prob)
    errors = ai_drill_ingest.check_ai_drill(draft, vault_dir=str(TEMPLATE_DIR))
    assert not any("Diagnose form" in err for err in errors), errors


def test_legacy_diagnose_baseline_covers_all_merged_items() -> None:
    baseline = ai_drill_ingest.load_diagnose_form_baseline(ROOT)
    found_drills: dict[str, list[str]] = {}
    for path in sorted((ROOT / "drills" / "data").glob("MTH-*/*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        drill_id = doc.get("drillId") or path.stem
        for prob in doc.get("problems", []):
            if ai_drill_ingest.has_diagnose_form(prob):
                ai_drill_ingest.validate_no_diagnose_form(prob, drill_id=drill_id, baseline=baseline)
                found_drills.setdefault(drill_id, []).append(str(prob.get("id")))

    found_variants: dict[str, list[str]] = {}
    for path in sorted((ROOT / "drills" / "variants").glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        unit_code = doc.get("unitCode") or path.stem
        for var in doc.get("variants", []):
            if ai_drill_ingest.has_diagnose_form(var):
                ai_drill_ingest.validate_no_diagnose_form(var, bank_unit=unit_code, baseline=baseline)
                found_variants.setdefault(unit_code, []).append(str(var.get("variantId")))

    assert found_drills == baseline["drills"]
    assert found_variants == baseline["variants"]
    # Pinned: the allowlist is frozen. Shrinking needs a conscious edit here; growing is never allowed.
    assert sum(len(ids) for ids in baseline["drills"].values()) == 12
    assert sum(len(ids) for ids in baseline["variants"].values()) == 34


def test_legacy_diagnose_items_match_pinned_fingerprints() -> None:
    expected = json.loads((ROOT / "tests" / "data" / "diagnose_form_fingerprints.json").read_text(encoding="utf-8"))
    baseline = ai_drill_ingest.load_diagnose_form_baseline(ROOT)
    actual: dict[str, str] = {}
    for drill_id, ids in baseline["drills"].items():
        path = next((ROOT / "drills" / "data").glob(f"MTH-*/{drill_id}.json"))
        by_id = {p["id"]: p for p in json.loads(path.read_text(encoding="utf-8"))["problems"]}
        for pid in ids:
            actual[f"drill {drill_id} {pid}"] = ai_drill_ingest.problem_diagnose_fingerprint(by_id[pid])
    for unit, ids in baseline["variants"].items():
        doc = json.loads((ROOT / "drills" / "variants" / f"{unit}.json").read_text(encoding="utf-8"))
        by_id = {v["variantId"]: v for v in doc["variants"]}
        for vid in ids:
            actual[f"variant {unit} {vid}"] = ai_drill_ingest.problem_diagnose_fingerprint(by_id[vid])
    assert len(expected) == 46
    assert actual == expected


@pytest.mark.parametrize(
    "prompt",
    [
        "Which line contains the first error? Line 1: $2x=4$.",
        "Which step is wrong in the work below, and what is the result?",
        "A student found $x=3$ but the first wrong move gives a different value. Find $x$.",
        "Something went wrong in the solution for $2x+1=7$. Find $x$.",
        "The student made a slip while solving $2x+1=7$. What is $x$?",
        "The student made a mistake solving $2x+1=7$. What is $x$?",
        "The student made an error solving $2x+1=7$. What is $x$?",
        "WHICH STEP did the student get wrong? Solve $2x+1=7$.",
        "Solve $2x+1=7$.\nStep 2: $2x=6$\nStep 3: $x=3$\nWhich step is wrong?",
    ],
    ids=[
        "which-line",
        "which-step",
        "first-wrong",
        "went-wrong",
        "made-a-slip",
        "made-a-mistake",
        "made-an-error",
        "uppercase",
        "step-n-colon",
    ],
)
def test_wording_only_diagnose_with_numeric_answer_is_rejected(prompt: str) -> None:
    draft = _template_draft()
    prob = copy.deepcopy(draft["problems"][1])
    prob["prompt"] = prompt
    assert ai_drill_ingest.has_diagnose_form(prob)
    draft["problems"] = [prob]
    errors = ai_drill_ingest.check_ai_drill(draft, vault_dir=str(TEMPLATE_DIR))
    assert any("Diagnose form" in err for err in errors), errors


@pytest.mark.parametrize(
    "prompt",
    [
        "Which line is steeper: $y=2x+1$ or $y=3x-4$?",
        "Which line passes through $(2,3)$: $y=x+1$ or $y=2x$?",
        "Which step of the staircase is at height $1.2$ m? The first step is $0.2$ m.",
        "Step 1: Write the equation of the model.\nStep 2: Solve for $t$.",
        "A scale made an error of $0.4$ kg on a $20$ kg load. What is the percent error?",
        "Mali made a mistake and bought $3$ extra pens at $12$ baht each. How much extra did she pay?",
        "Bus routes are listed.\nLine 1: 15 baht\nLine 2: 20 baht\nWhat is the total fare?",
        "The delivery went wrong and $40\\%$ of $250$ boxes were lost. How many remain?",
        "Follow the plan. Step 1: find the slope.",
        "Find the error in using $3.14$ for $\\pi$ when $r=2$.",
    ],
    ids=[
        "which-line-steeper",
        "which-line-passes",
        "staircase-step",
        "scaffold",
        "scale-error",
        "bought-extra",
        "line-data",
        "delivery",
        "inline-step",
        "approximation-error",
    ],
)
def test_ordinary_maths_prompts_are_not_flagged(prompt: str) -> None:
    assert ai_drill_ingest.diagnose_wording_match(prompt) is None
    assert not ai_drill_ingest.has_diagnose_form({"prompt": prompt})


@pytest.mark.parametrize(
    "prompt",
    [
        "Spot the error in the work below, then give the corrected value of $x$.",
        "Where did she go wrong while solving $2x+1=7$? Enter the step number.",
        "Find the mistake in the solution of $2x+1=7$ and give $x$.",
        "Which lines of the solution contain an error? Enter how many.",
        "Which of the steps is incorrect? Enter its number.",
        "The student made one error solving $2x+1=7$. What is $x$?",
        "The student made two mistakes in the working. How many lines are fine?",
        "Locate the earliest error in the solution of $2x+1=7$.",
        "Enter the number of the incorrect move in the work below.",
        "Line 1 \u2014 $2x=6$\nLine 2 \u2014 $x=3$\nWhich line is wrong?",
        "Line 1: add $3$.\nLine 2: this step is wrong. Which one?",
        "\u0e1c\u0e34\u0e14\u0e17\u0e35\u0e48\u0e02\u0e31\u0e49\u0e19\u0e15\u0e2d\u0e19\u0e44\u0e2b\u0e19",
        "\u0e02\u0e31\u0e49\u0e19\u0e15\u0e2d\u0e19\u0e43\u0e14\u0e1c\u0e34\u0e14",
        "\u0e1a\u0e23\u0e23\u0e17\u0e31\u0e14\u0e43\u0e14\u0e1c\u0e34\u0e14",
    ],
    ids=[
        "spot-the-error",
        "where-did-she-go-wrong",
        "find-the-mistake",
        "which-lines",
        "which-of-the-steps",
        "made-one-error",
        "made-two-mistakes",
        "earliest-error",
        "incorrect-move",
        "line-dash-no-colon",
        "line-with-error-cue",
        "thai-step-which",
        "thai-step-which-wrong",
        "thai-line-which-wrong",
    ],
)
def test_easy_diagnose_rewordings_are_flagged(prompt: str) -> None:
    assert ai_drill_ingest.diagnose_wording_match(prompt) is not None, prompt


@pytest.mark.parametrize(
    "prompt",
    [
        "Line 1: $y = 2x + 1$\nLine 2: $y = -x + 4$\nAt what $x$ do the lines intersect?",
        "Step 1: Let $w$ = width.\nStep 2: Then length = $w + 3$. Find the area.",
        "Which step size gives the smaller rounding error?",
        "Which line of best fit has the smaller total error?",
        "Line 1: measured 12.1 cm\nLine 2: true 12.0 cm\nFind the percent error.",
        "Step 1: Expand.\nStep 2: Combine.\nAvoid a sign error.",
        "Step 1: Let $x = 5$.\nStep 2: Then $y = 2x + 1$.\nFind $y$.",
    ],
    ids=["system", "scaffold-two-equals", "step-size", "best-fit", "percent-error", "sign-error", "two-equation-steps"],
)
def test_equation_scaffolds_and_error_words_pass(prompt: str) -> None:
    assert ai_drill_ingest.diagnose_wording_match(prompt) is None


@pytest.mark.parametrize(
    "prompt",
    [
        "The error is in which line?",
        "Enter 1 if the bad step is (a)",
        "which equation is the first false one?",
        "At which stage does the reasoning fail?",
        "\u0e04\u0e33\u0e19\u0e27\u0e13\u0e1c\u0e34\u0e14\u0e43\u0e19\u0e1a\u0e23\u0e23\u0e17\u0e31\u0e14\u0e17\u0e35\u0e48\u0e40\u0e17\u0e48\u0e32\u0e44\u0e23",
        "Ploy blundered in one move. Enter the number of that move.",
        "Line 1: $2x=6$\nLine 2: $x=4$\nLine 3: $x+1=5$\nWhich line is wrong?",
    ],
    ids=[
        "error-in-which",
        "bad-step",
        "first-false",
        "stage-fails",
        "thai-wrong-in-line",
        "blundered",
        "worked-lines-question",
    ],
)
def test_more_diagnose_rewordings_are_flagged(prompt: str) -> None:
    assert ai_drill_ingest.diagnose_wording_match(prompt) is not None


@pytest.mark.parametrize(
    "tail",
    [
        "Enter the line number of the first error.",
        "Enter the line where the error occurs.",
        "Which line needs to be fixed?",
        "Which line is not correct?",
        "Name the step with faulty reasoning.",
    ],
)
def test_shown_work_with_other_error_locating_questions_is_flagged(tail: str) -> None:
    assert ai_drill_ingest.diagnose_wording_match(f"Line 1: $2x=6$\nLine 2: $x=4$\n{tail}") is not None


@pytest.mark.parametrize(
    "tail",
    ["Is the answer correct? Enter 1 or 0.", "Find the percent error.", "Which line has the larger slope?"],
)
def test_shown_work_with_ordinary_questions_still_passes(tail: str) -> None:
    assert ai_drill_ingest.diagnose_wording_match(f"Line 1: $y=2x$\nLine 2: $y=3x$\n{tail}") is None


def test_error_message_names_the_matched_phrase() -> None:
    prob = {"id": "Q09", "prompt": "Which step is wrong in the work below? Enter its number."}
    with pytest.raises(ai_drill_ingest.AiContractError, match=r"Diagnose form \(prompt wording 'Which step is wrong"):
        ai_drill_ingest.validate_no_diagnose_form(prob)


def test_fingerprint_covers_learner_visible_fields_but_not_bookkeeping() -> None:
    base = {"prompt": "p", "display": "d", "steps": [], "givens": {}, "level": 3, "context": "c"}
    ref = ai_drill_ingest.problem_diagnose_fingerprint(base)
    for key, value in (("display", "e"), ("steps", [1]), ("givens", {"a": 1}), ("level", 4), ("context", "x")):
        assert ai_drill_ingest.problem_diagnose_fingerprint(base | {key: value}) != ref, key
    for key in ("status", "quarantineReason", "since", "review", "qualityGates", "fingerprint"):
        assert ai_drill_ingest.problem_diagnose_fingerprint(base | {key: "x"}) == ref, key


def test_blind_solve_task_is_lowercased_before_check() -> None:
    prob = copy.deepcopy(_template_draft()["problems"][1])
    prob["blindSolve"] = {"task": "Diagnose "}
    assert ai_drill_ingest.has_diagnose_form(prob)


@pytest.mark.parametrize("form", ["diagnoze", "translation", "Direct", "", 3])
def test_new_problem_form_must_be_direct_reverse_or_choose(form) -> None:
    prob = copy.deepcopy(_template_draft()["problems"][1])
    prob["form"] = form
    with pytest.raises(ai_drill_ingest.AiContractError, match="'form' must be one of direct, reverse, choose"):
        ai_drill_ingest.validate_problem_form(prob)


def test_form_enum_accepts_allowed_values_and_frozen_legacy_translation() -> None:
    prob = copy.deepcopy(_template_draft()["problems"][1])
    for form in ("direct", "reverse", "choose"):
        prob["form"] = form
        ai_drill_ingest.validate_problem_form(prob)
    prob.pop("form")
    ai_drill_ingest.validate_problem_form(prob)
    prob["form"] = "translation"
    prob["id"] = "Q04"
    ai_drill_ingest.validate_problem_form(prob, drill_id="DRL-MTH-T02-C04-U01-01")
    prob["id"] = "Q99"
    with pytest.raises(ai_drill_ingest.AiContractError):
        ai_drill_ingest.validate_problem_form(prob, drill_id="DRL-MTH-T02-C04-U01-01")


def test_reverify_never_restores_quarantined_diagnose_variants() -> None:
    report = variant_bank.reverify_quarantined_variants("MTH-T02-C02-U05", check_originality=False)
    failing = {e["variantId"]: e["errors"] for e in report["failing"]}
    for vid in ("read-and-apply-transformation-03", "combine-transformations-03"):
        key = f"VAR-MTH-T02-C02-U05-t02-c02-u05-{vid}"
        assert key in failing, sorted(failing)
        assert any("cannot restore" in err for err in failing[key]), failing[key]


def test_gate_is_math_only_prg_find_the_bug_stays_allowed() -> None:
    from code_engine import ai_drill_ingest as code_ingest

    for name in ("has_diagnose_form", "validate_no_diagnose_form", "validate_problem_form"):
        assert not hasattr(code_ingest, name)


def test_load_diagnose_form_baseline_rejects_malformed_and_duplicates(tmp_path: Path) -> None:
    bad_path = tmp_path / ai_drill_ingest.DIAGNOSE_FORM_BASELINE_PATH
    bad_path.parent.mkdir(parents=True)

    bad_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ai_drill_ingest.AiContractError, match="Malformed baseline JSON"):
        ai_drill_ingest.load_diagnose_form_baseline(tmp_path)

    bad_path.write_text(json.dumps({"drills": {"D1": ["Q01", "Q01"]}, "variants": {}}), encoding="utf-8")
    with pytest.raises(ai_drill_ingest.AiContractError, match="Malformed diagnose-form baseline list"):
        ai_drill_ingest.load_diagnose_form_baseline(tmp_path)
