"""Optional steps[].op (ghost operation) and steps[].group (heading) gates."""

import copy
import json
from pathlib import Path

import pytest

from math_engine import ai_drill_ingest
from math_engine.ai_drill_ingest import AiContractError, count_real_steps
from math_engine.step_fields import (
    given_equation,
    group_errors,
    op_errors,
    parse_op,
    step_field_errors,
    work_errors,
)

ROOT = Path(__file__).resolve().parents[1]


def _linear() -> dict:
    return {
        "id": "Q01",
        "display": "3x + 8 = 20",
        "prompt": "Solve $3x + 8 = 20$.",
        "answerSpec": {"type": "number", "value": "4"},
        "steps": [
            {"latex": "3x + 8 - 8 = 20 - 8", "explain": "Subtract $8$ from both sides.", "op": "-8"},
            {"latex": "3x = 12", "explain": "Simplify both sides."},
            {"latex": "x = 4", "explain": "Divide both sides by $3$.", "op": "÷3"},
        ],
    }


def test_correct_op_passes_and_first_step_uses_the_given_equation() -> None:
    prob = _linear()
    prob["steps"] = [
        {"latex": "3x = 12", "explain": "Subtract $8$ from both sides.", "op": "-8"},
        {"latex": "x = 4", "explain": "Divide both sides by $3$.", "op": "÷3"},
    ]
    assert given_equation(prob) == "3x + 8 = 20"
    assert op_errors(prob) == []


@pytest.mark.parametrize("bad", ["-6", "+8", "×3", "÷4"])
def test_wrong_op_fails(bad: str) -> None:
    prob = _linear()
    prob["steps"] = [{"latex": "3x = 12", "explain": "Subtract $8$ from both sides.", "op": bad}]
    errors = op_errors(prob)
    assert len(errors) == 1 and "does not match" in errors[0]


def test_op_with_two_operations_or_latex_is_rejected() -> None:
    for bad in ["-8÷2", "-8+3", "×2×3", "-\\frac{8}{1}", "- 8 = 0", "8", "", "÷", "-(8", "-8)"]:
        assert parse_op(bad)[0] is None, bad
    assert parse_op("×(3-4i)")[0] == ("*", "(3-4i)")
    assert parse_op("−8")[0] == ("-", "8")
    assert parse_op("+3x")[0] == ("+", "3x")


def test_op_on_unparseable_line_is_rejected_not_skipped() -> None:
    prob = _linear()
    prob["steps"] = [{"latex": "3x = \\bar{12}", "explain": "Subtract $8$ from both sides.", "op": "-8"}]
    errors = op_errors(prob)
    assert len(errors) == 1 and "rejected" in errors[0] and "cannot be read" in errors[0]
    # previous step not an equation -> rejected
    prob = _linear()
    prob["steps"] = [
        {"latex": "3x + 8", "explain": "Write the left side."},
        {"latex": "3x = 12", "explain": "Subtract $8$ from both sides.", "op": "-8"},
    ]
    assert any("previous step" in e for e in op_errors(prob))
    # ambiguous given (system of two equations): step 1 op rejected
    prob = _linear()
    prob["display"] = "x + y = 3,\\quad x - y = 1"
    prob["prompt"] = "Solve $x + y = 3$ and $x - y = 1$."
    prob["steps"] = [{"latex": "x = 3 - y", "explain": "Subtract $y$.", "op": "-y"}]
    assert any("given equation" in e for e in op_errors(prob))


def test_op_division_by_zero_and_non_numeric_operand_rejected() -> None:
    prob = _linear()
    prob["steps"] = [{"latex": "0 = 0", "explain": "Multiply by zero.", "op": "×0"}]
    assert any("zero" in e for e in op_errors(prob))
    prob["steps"] = [{"latex": "3x = 12", "explain": "Subtract.", "op": "-@"}]
    assert op_errors(prob)


def test_op_works_with_complex_conjugate_style_operands_and_implicit_i() -> None:
    prob = {
        "id": "Q02",
        "display": "(3 + 2i)z = 13",
        "prompt": "Solve $(3 + 2i)z = 13$ for $z$.",
        "answerSpec": {"type": "complex", "value": "3 - 2*I"},
        "steps": [
            {"latex": "z = \\frac{13}{3 + 2i}", "explain": "Divide by $3 + 2i$.", "op": "÷(3+2i)"},
            {"latex": "(3 - 2i)z = \\frac{13(3 - 2i)}{3 + 2i}", "explain": "Multiply by $3 - 2i$.", "op": "×(3-2i)"},
        ],
    }
    errors = op_errors(prob)
    # step 2 starts from step 1's "z = ..." so z(3-2i) != 13(3-2i)/(3+2i)... but the sides do match: z*(3-2i) vs rhs*(3-2i)
    assert errors == []
    prob["steps"][1]["op"] = "×(3+2i)"
    assert op_errors(prob)


def test_op_does_not_raise_the_step_floor() -> None:
    prob = _linear()
    without = copy.deepcopy(prob)
    for step in without["steps"]:
        step.pop("op", None)
    assert count_real_steps(prob) == count_real_steps(without)
    # a step that repeats the given line is still not counted, op or not
    padded = copy.deepcopy(prob)
    padded["steps"].insert(0, {"latex": "3x + 8 = 20", "explain": "Restate the equation.", "op": "+0"})
    assert count_real_steps(padded) == count_real_steps(prob)


def _grouped(labels: list[str]) -> dict:
    prob = _linear()
    prob["steps"] = [{"latex": f"x = {i}", "explain": "Step.", "group": label} for i, label in enumerate(labels)]
    return prob


def test_group_valid_contiguous_with_two_groups() -> None:
    assert group_errors(_grouped(["Find x", "Find x", "Find y", "Answer"])) == []


def test_group_partial_noncontiguous_and_single_group_fail() -> None:
    partial = _grouped(["Find x", "Find y", "Answer"])
    del partial["steps"][1]["group"]
    assert any("every step needs one" in e for e in group_errors(partial))
    assert any("not contiguous" in e for e in group_errors(_grouped(["Find x", "Find y", "Find x"])))
    assert any("at least 2 groups" in e for e in group_errors(_grouped(["Find x", "Find x"])))
    assert any("at least 2 groups" in e for e in group_errors(_grouped(["Find x"])))
    for bad in ["", "   ", "x" * 41, "Find $x$", "Find \\x", 3]:
        prob = _grouped(["Find x", "Find y"])
        prob["steps"][0]["group"] = bad
        assert group_errors(prob), bad


def test_group_is_independent_of_step_unit_tags() -> None:
    prob = _grouped(["Find x", "Find y"])
    prob["steps"][0]["unit"] = "MTH-T01-C01"
    prob["steps"][1]["unit"] = "MTH-T01-C01"
    assert group_errors(prob) == []


def test_old_problems_without_the_fields_are_untouched() -> None:
    checked = 0
    for path in sorted((ROOT / "drills" / "data").glob("MTH-*/*.json")):
        for problem in json.loads(path.read_text(encoding="utf-8")).get("problems", []):
            if any(isinstance(s, dict) and ("op" in s or "group" in s) for s in problem.get("steps") or []):
                continue
            assert step_field_errors(problem) == [], f"{path.name}/{problem.get('id')}"
            checked += 1
    assert checked > 50


def test_contract_gate_rejects_a_wrong_op_and_a_partial_group() -> None:
    prob = _linear()
    prob["steps"][0]["op"] = "-6"
    errors = step_field_errors(prob)
    assert errors
    with pytest.raises(AiContractError, match=r"Step 1 op"):
        ai_drill_ingest.validate_ai_problem_contract(
            {
                **_contract_problem(),
                "steps": [{**_contract_problem()["steps"][0], "op": "-6"}, *_contract_problem()["steps"][1:]],
            }
        )
    with pytest.raises(AiContractError, match=r"every step needs one"):
        steps = _contract_problem()["steps"]
        steps[0]["group"] = "Find x"
        ai_drill_ingest.validate_ai_problem_contract({**_contract_problem(), "steps": steps})


def _contract_problem() -> dict:
    template = json.loads((ROOT / ".claude/skills/new-math-drill/template/draft.json").read_text(encoding="utf-8"))
    return copy.deepcopy(template["problems"][1])


def _grouping() -> dict:
    return {
        "id": "Q03",
        "display": "(x + yi) + 2(x - yi) = 15 + 4i",
        "prompt": "Solve $(x + yi) + 2(x - yi) = 15 + 4i$.",
        "answerSpec": {"type": "complex", "value": "5 - 4*I"},
        "steps": [
            {
                "latex": "(3x) + (-y)i = 15 + 4i",
                "explain": "Expand and combine.",
                "work": [
                    "x + yi + 2x - 2yi = 15 + 4i",
                    "(1 + 2)x + (1 - 2)yi = 15 + 4i",
                    "3x + (-1)yi = 15 + 4i",
                ],
            }
        ],
    }


def test_valid_multi_line_work_chain_passes_and_does_not_count_toward_the_floor() -> None:
    prob = _grouping()
    assert work_errors(prob) == []
    without = copy.deepcopy(prob)
    del without["steps"][0]["work"]
    assert count_real_steps(prob) == count_real_steps(without)


def test_grouping_form_with_unevaluated_brackets_is_accepted() -> None:
    prob = _grouping()
    prob["steps"][0]["work"] = ["(1 + 2)x + (1 - 2)yi = 15 + 4i"]
    assert work_errors(prob) == []


def test_wrong_middle_line_fails() -> None:
    prob = _grouping()
    prob["steps"][0]["work"][1] = "(1 + 3)x + (1 - 2)yi = 15 + 4i"
    errors = work_errors(prob)
    assert len(errors) == 1 and "line 2" in errors[0] and "not equivalent" in errors[0]


def test_duplicate_or_repeated_lines_fail() -> None:
    prob = _grouping()
    prob["steps"][0]["work"] = ["x + yi + 2x - 2yi = 15 + 4i", "x + yi +  2x - 2yi = 15 + 4i"]
    assert any("repeats the line before it" in e for e in work_errors(prob))
    prob["steps"][0]["work"] = [
        "x + yi + 2x - 2yi = 15 + 4i",
        "(1 + 2)x + (1 - 2)yi = 15 + 4i",
        "x + yi + 2x - 2yi = 15 + 4i",
    ]
    assert any("appears twice" in e for e in work_errors(prob))
    # the first line may not copy the line it works from, and no line may copy the result
    prob["steps"][0]["work"] = ["(x + yi) + 2(x - yi) = 15 + 4i"]
    assert any("repeats the line before it" in e for e in work_errors(prob))
    prob["steps"][0]["work"] = ["x + yi + 2x - 2yi = 15 + 4i", "(3x) + (-y)i = 15 + 4i"]
    assert any("identical to the result" in e for e in work_errors(prob))


def test_unparseable_or_malformed_work_is_rejected_not_skipped() -> None:
    prob = _grouping()
    for bad in (
        ["x + \\bar{y} = 15 + 4i"],
        ["a = b = c"],
        ["\\text{expand}"],
        ["x + (y = 1"],
        [""],
        "x = 1",
        [3],
        [],
        ["x"] * 7,
    ):
        prob["steps"][0]["work"] = bad
        errors = work_errors(prob)
        assert errors, bad
    prob = _grouping()
    prob["steps"][0]["latex"] = "(3x) + \\bar{y} = 15 + 4i"
    assert any("cannot be read" in e for e in work_errors(prob))
    prob = _grouping()
    prob["steps"][0]["work"] = ["x + yi = 15"]  # parses but is a different equation
    assert work_errors(prob)


def test_work_with_i_squared_replacement_chain() -> None:
    prob = {
        "id": "Q04",
        "display": "w = (2 + 3i)(4 - i)",
        "prompt": "",
        "answerSpec": {"type": "complex", "value": "11 + 10*I"},
        "steps": [
            {
                "latex": "w = 11 + 10i",
                "explain": "Multiply out.",
                "work": [
                    "w = (2)(4) - 2i + 12i - 3i^{2}",
                    "w = 8 - 2i + 12i - 3(-1)",
                    "w = (8 + 3) + (-2 + 12)i",
                ],
            }
        ],
    }
    assert work_errors(prob) == []
    prob["steps"][0]["work"][1] = "w = 8 - 2i + 12i + 3(-1)"
    assert work_errors(prob)


def test_work_and_op_are_checked_independently_and_together() -> None:
    prob = {
        "id": "Q05",
        "display": "2(x + 3) = 14",
        "prompt": "",
        "answerSpec": {"type": "number", "value": "4"},
        "steps": [
            {"latex": "2x + 6 = 14", "explain": "Distribute.", "work": ["2 x + 2*3 = 14"]},
            {"latex": "2x = 8", "explain": "Subtract $6$.", "op": "-6"},
        ],
    }
    assert step_field_errors(prob) == []
    prob["steps"][1]["op"] = "-5"
    errors = step_field_errors(prob)
    assert len(errors) == 1 and "op" in errors[0]
    prob["steps"][1]["op"] = "-6"
    prob["steps"][0]["work"] = ["2 x + 5 = 14"]
    errors = step_field_errors(prob)
    assert len(errors) == 1 and "work" in errors[0]
    both = {
        "id": "Q06",
        "display": "2(x + 3) + 1 = 15",
        "prompt": "",
        "answerSpec": {"type": "number", "value": "4"},
        "steps": [
            {
                "latex": "2x + 6 = 14",
                "explain": "Subtract $1$, then distribute.",
                "op": "-1",
                "work": ["2 x + 2*3 + 1 - 1 = 15 - 1"],
            }
        ],
    }
    assert step_field_errors(both) == []


def test_every_stored_problem_that_uses_the_fields_passes_the_gates() -> None:
    used = 0
    for path in sorted((ROOT / "drills" / "data").glob("MTH-*/*.json")):
        for problem in json.loads(path.read_text(encoding="utf-8")).get("problems", []):
            if any(isinstance(s, dict) and ({"op", "work", "group"} & set(s)) for s in problem.get("steps") or []):
                assert step_field_errors(problem) == [], f"{path.name}/{problem.get('id')}"
                used += 1
    assert used >= 2
