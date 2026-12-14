from __future__ import annotations

import pytest

from math_engine.ai_drill_ingest import (
    _matches_prompt_placeholder_baseline,
    load_prompt_placeholder_baseline,
    problem_prompt_placeholder_fingerprint,
    validate_prompt_placeholder_contract,
)
from quality_rules import math_placeholder_prompt_errors


def _problem(**overrides):
    problem = {
        "id": "Q01",
        "prompt": "Find the value.",
        "answerSpec": {"type": "number", "value": "7"},
        "answerPlain": "7",
        "trapValue": "5",
        "inputHint": "For example: 12",
    }
    problem.update(overrides)
    return problem


def test_one_digit_and_trap_values_are_spoilers() -> None:
    assert math_placeholder_prompt_errors(_problem(inputHint="For example: 7"))
    assert math_placeholder_prompt_errors(_problem(inputHint="For example: 5"))
    assert not math_placeholder_prompt_errors(_problem(inputHint="For example: 4"))


def test_polynomial_structure_spoiler_and_rank_clarity() -> None:
    polynomial = _problem(
        prompt="Rank the polynomial $19r^4s^2+23rs^6-29r^5+37$ by its highest term degree",
        answerSpec={"type": "number", "value": "6"},
        inputHint="For example: 2x^3 + x - 1",
    )
    assert any("Ordering/list" in error for error in math_placeholder_prompt_errors(polynomial))
    polynomial["prompt"] = "Find the degree (highest single-term degree) of the polynomial. Enter a single integer."
    assert not any("Ordering/list" in error for error in math_placeholder_prompt_errors(polynomial))

    shape = _problem(
        answerSpec={"type": "expression", "value": "19*r**4*s**2 + 23*r*s**6 - 29*r**5 + 37"},
        inputHint="For example: 19r^4s^2 + 23rs^6 - 29r^5 + 37",
    )
    assert math_placeholder_prompt_errors(shape)

    safe_expression = _problem(
        answerSpec={"type": "expression", "value": "7*x**2 + 2*x + 1"},
        answerPlain="7*x**2 + 2*x + 1",
        trapValue="11",
        inputHint="For example: 2y - 5",
    )
    assert not math_placeholder_prompt_errors(safe_expression)


def test_scientific_and_factored_answers_require_form_cues() -> None:
    scientific = _problem(
        answerSpec={"type": "expression", "value": "3*10^4"},
        answerPlain="3*10^4",
        inputHint="For example: 2x + 1",
    )
    assert math_placeholder_prompt_errors(scientific)
    scientific["prompt"] = "Give the answer in scientific notation."
    assert not any("scientific notation" in error for error in math_placeholder_prompt_errors(scientific))

    factored = _problem(
        answerSpec={"type": "expression", "value": "(2*x + 1)*(x - 3)"},
        answerPlain="(2*x + 1)*(x - 3)",
        inputHint="For example: 3y + 2",
    )
    assert math_placeholder_prompt_errors(factored)
    factored["prompt"] = "Give the polynomial in factored form."
    assert not any("factored form" in error for error in math_placeholder_prompt_errors(factored))


def test_baseline_fingerprint_is_exact_and_shrink_only() -> None:
    baseline = load_prompt_placeholder_baseline()
    assert baseline["drills"]
    container = next(iter(baseline["drills"]))
    item = next(iter(baseline["drills"][container]))
    digest = baseline["drills"][container][item]
    problem = {"id": item, "prompt": "", "answerSpec": {}, "inputHint": "", "placeholder": ""}
    assert isinstance(digest, str) and len(digest) == 64
    assert problem_prompt_placeholder_fingerprint(problem) != digest
    assert not _matches_prompt_placeholder_baseline(problem, container, None, baseline)


def test_new_or_changed_item_cannot_use_legacy_exemption() -> None:
    problem = _problem(inputHint="Enter your answer")
    with pytest.raises(Exception):
        validate_prompt_placeholder_contract(problem)
