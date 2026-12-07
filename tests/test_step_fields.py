"""Optional steps[].op (ghost operation) and steps[].group (heading) gates."""

import copy
import json
from pathlib import Path

import pytest

from math_engine import ai_drill_ingest
from math_engine.ai_drill_ingest import AiContractError, count_real_steps
from math_engine.step_fields import (
    _equal,
    _sides_to_exprs,
    given_equation,
    group_errors,
    latex_to_plain,
    op_errors,
    parse_op,
    state_errors,
    step_detail_errors,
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
    prob["steps"][0]["latex"] = "(3x) + \\bar{2y} = 15 + 4i"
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
    baseline = ai_drill_ingest.load_step_detail_baseline(ROOT)["drills"]
    used = 0
    for path in sorted((ROOT / "drills" / "data").glob("MTH-*/*.json")):
        for problem in json.loads(path.read_text(encoding="utf-8")).get("problems", []):
            if any(isinstance(s, dict) and ({"op", "work", "group"} & set(s)) for s in problem.get("steps") or []):
                stored = baseline.get(path.stem, {}).get(problem["id"])
                legacy = stored == ai_drill_ingest.problem_step_fingerprint(problem)
                assert step_field_errors(problem, legacy_work=legacy) == [], f"{path.name}/{problem.get('id')}"
                used += 1
    assert used >= 2


@pytest.mark.parametrize("bar", [r"\bar{z}", r"\overline { z }"])
def test_conjugate_is_an_independent_symbol_with_implicit_multiplication(bar):
    result = _sides_to_exprs(f"3i*{bar} + w{bar} + {bar}i = 0", True)
    expected = _sides_to_exprs(f"(4i + w){bar} = 0", True)
    wrong = _sides_to_exprs("(4i + w)z = 0", True)
    assert result is not None and expected is not None and wrong is not None
    assert _equal(result[0], expected[0])
    assert not _equal(result[0], wrong[0])


@pytest.mark.parametrize(
    "bad",
    [r"\bar{\bar{z}}", r"\bar{12}", r"\bar{z+1}", r"\bar{i}", r"\overline{I}", "Conjbarz"],
)
def test_unsupported_and_spoofed_bars_fail(bad):
    assert latex_to_plain(bad) is None
    assert work_errors({"display": "x = 1", "steps": [{"latex": "x = 1", "work": [f"x = {bad}"]}]})


def test_real_identity_and_complex_numeric_fallback():
    import sympy as sp

    x = sp.Symbol("x")
    assert _equal(sp.sin(x) ** 2 + sp.cos(x) ** 2, sp.S.One)
    assert not _equal(sp.conjugate(x), x)


def _detail(display, latex, work=None, *, imaginary=False, **step_fields):
    step = dict(latex=latex, explain="Calculate the result.", **step_fields)
    if work is not None:
        step["work"] = work
    return {"display": display, "steps": [step], "answerSpec": {"type": "complex" if imaginary else "number"}}


def test_single_term_isolation_uses_operation_or_visible_quotient():
    assert step_detail_errors(_detail("8x = 56", "x = 7", op="÷8")) == []
    assert step_detail_errors(_detail("8x = 56", "x = 7", [r"x = \frac{56}{8}"])) == []
    assert step_detail_errors(_detail("8x = 56", "x = 7"))


def test_system_result_must_have_a_traceable_source():
    problem = _detail(r"x - 3y = 1,\quad 3x - y = 19", "3x - y = 19")
    problem["steps"].append({"latex": "x = 7", "explain": "Find $x$."})
    assert any("Step 2" in error and "missing a derivation" in error for error in step_detail_errors(problem))


@pytest.mark.parametrize("latex,work", [("2a + 2b = 8", ["2(a+b) = 8"]), ("0 = 0", ["2 - 2 = 0"])])
def test_fabricated_work_has_no_source(latex, work):
    prob = _detail("3x + 8 = 20", latex, work)
    assert any("no proven source" in error for error in work_errors(prob))
    assert step_detail_errors(prob)


@pytest.mark.parametrize(
    "work",
    [
        ["3(w + iz) = 3(-6 + 8i)"],
        [r"3 \cdot w + 3 \cdot iz = 3(-6) + 3(8i)"],
        ["3(w + iz) = 3(-6 + 8i)", "3w + 3iz = -18 + (24)i"],
    ],
)
def test_scaling_requires_visible_uncombined_terms_and_whole_side_scaling(work):
    prob = _detail(r"w + iz = -6 + 8i\quad w - iz = 13", "3w + 3iz = -18 + 24i", work, imaginary=True)
    assert any("distribution" in error for error in step_detail_errors(prob))


def test_scaling_accepts_explicit_distributed_divisors():
    problem = _detail(
        "6x + 12y = 18 + 24z",
        "x + 2y = 3 + 4z",
        [
            r"\frac{6x}{6} + \frac{12y}{6} = \frac{18}{6} + \frac{24z}{6}",
        ],
        op="÷6",
    )
    assert step_detail_errors(problem) == []


@pytest.mark.parametrize(
    "line",
    [
        "2x + 2(3) + 0 = 14",
        "2x + 2(3) - 0 = 14",
        r"2x + 2(3) \cdot 1 = 14",
        "2x + 2(3)/1 = 14",
        "6 + 2x = 14",
        "2x + 2(3) + k - k = 14",
        "((2x + 6)) = (14)",
    ],
)
def test_work_rejects_padding_and_reordered_copies(line):
    assert work_errors(_detail("2(x + 3) = 14", "2x + 6 = 14", [line]))


def test_elimination_requires_both_sources_and_distributed_signs():
    display = r"3a + x = 10 + 2b;\qquad 3a + y = 6 + 2b"
    latex = "x - y = 4"
    wrapped = "(3a + x) - (3a + y) = (10 + 2b) - (6 + 2b)"
    flat = "3a + x - 3a - y = 10 + 2b - 6 - 2b"
    assert step_detail_errors(_detail(display, latex, [wrapped, flat])) == []
    assert any("both source" in error for error in step_detail_errors(_detail(display, latex, ["x - y = 10 - 6"])))
    assert any("subtraction sign" in error for error in step_detail_errors(_detail(display, latex, [wrapped])))


def test_elimination_cannot_drop_the_conjugate_bar():
    display = r"3w + 3iz = -18 + 24i,\quad 3w - \bar{z} = -19 + 5i"
    swapped = _detail(display, "3iz + z = 1 + 19i", imaginary=True)
    assert any("conjugate" in error for error in step_detail_errors(swapped))
    swapped["steps"][0]["work"] = [r"3w + 3iz - 3w + \bar{z} = -18 + 24i + 19 - 5i"]
    assert work_errors(swapped)


def test_complex_expansion_shows_square_before_replacement_and_grouping():
    display = "2i(x + yi) + (x - yi) = 5 + 3i"
    latex = "(x - 2y) + (2x - y)i = 5 + 3i"
    square = "2ix + 2yi^{2} + x - yi = 5 + 3i"
    replace = "2ix + 2y(-1) + x - yi = 5 + 3i"
    assert step_detail_errors(_detail(display, latex, [square, replace], imaginary=True)) == []
    for work in (None, [replace], [square], [replace, square]):
        assert any("i squared" in error for error in step_detail_errors(_detail(display, latex, work, imaginary=True)))


def test_noncomplex_expansion_shows_terms_before_combining():
    assert not step_detail_errors(_detail("w(17 - w) = 70", "17w - w^2 = 70", [r"w \cdot 17 - w \cdot w = 70"]))
    assert step_detail_errors(_detail("2(x + 3) + 5x = 14", "7x + 6 = 14"))
    assert not step_detail_errors(_detail("2(x + 3) + 5x = 14", "7x + 6 = 14", ["2x + 2(3) + 5x = 14"]))


# ---------------------------------------------------------------------------
# state: the optional "Current equations" box on the last step of a group
# ---------------------------------------------------------------------------


def _stated(**state) -> dict:
    """Synthetic 3-group system. ``state`` maps a step number (1-based) to its state lines."""
    steps = [
        ("x - y = 1", "A"),
        ("y = x - 1", "A"),
        ("2x - (x - 1) = 6", "B"),
        ("x = 5", "B"),
        ("y = 5 - 1", "C"),
        ("y = 4", "C"),
    ]
    prob = {
        "id": "Q01",
        "display": r"2x - y = 6 \quad x - y = 1",
        "prompt": "Solve the system.",
        "answerSpec": {"type": "number", "value": "5"},
        "steps": [{"latex": latex, "explain": "Work.", "group": group} for latex, group in steps],
    }
    for number, lines in state.items():
        prob["steps"][int(number[1:]) - 1]["state"] = lines
    return prob


_GOOD = {"s2": ["2x - y = 6", "y = x - 1"], "s4": ["x = 5", "y = x - 1"], "s6": ["x = 5", "y = 4"]}


def test_state_accepts_live_equations_and_found_values() -> None:
    prob = _stated(**_GOOD)
    assert state_errors(prob) == []
    assert step_field_errors(prob) == []


def test_state_never_counts_toward_the_step_floor() -> None:
    assert count_real_steps(_stated(**_GOOD)) == count_real_steps(_stated())


@pytest.mark.parametrize(
    "state",
    [
        {"s2": ["2x - y = 7", "y = x - 1"]},  # wrong line
        {"s2": ["x + y = 9"]},  # true at the answer, never derived
        {"s2": ["2x - y = 6", "y = x - 1"], "s4": ["x = 5"], "s6": ["y = 4"]},  # found value x missing
        {"s2": ["y = x - 1", "x - 1 = y"]},  # duplicate
        {"s2": [r"x = \frac{"]},  # unparseable
        {"s2": ["x - y"]},  # not an equation
        {"s2": []},  # empty
        {"s2": ["x - y = 1", "y = x - 1", "2x - y = 6", "x - y = 1", "y = 1"]},  # five lines
    ],
)
def test_state_rejects_bad_boxes(state) -> None:
    assert state_errors(_stated(**state)), state


def test_state_only_on_the_last_step_of_a_group() -> None:
    assert any("last step of a group" in e for e in state_errors(_stated(s1=["x - y = 1"])))


def test_state_needs_groups() -> None:
    prob = _stated(s2=["2x - y = 6"])
    for step in prob["steps"]:
        del step["group"]
    assert any("last step of a group" in e for e in state_errors(prob))


def test_state_two_roots_need_both_lines() -> None:
    prob = {
        "id": "Q02",
        "display": "x^2 - 4 = 0",
        "answerSpec": {"type": "number", "value": "2"},
        "steps": [
            {"latex": "x^2 = 4", "explain": "Move.", "group": "A"},
            {"latex": "x = 2", "explain": "Root.", "group": "B"},
            {"latex": "x = -2", "explain": "Root.", "group": "B", "state": ["x = 2"]},
        ],
    }
    assert any("missing" in e for e in state_errors(prob))
    prob["steps"][2]["state"] = ["x = 2", "x = -2"]
    assert state_errors(prob) == []


def test_state_keeps_conjugate_and_plain_variable_apart() -> None:
    prob = {
        "id": "Q03",
        "display": r"\bar{z} = 3 - 2i",
        "answerSpec": {"type": "complex", "value": "3+2i"},
        "steps": [
            {"latex": r"\bar{z} = 3 - 2i", "explain": "Given.", "group": "A", "state": [r"\bar{z} = 3 - 2i"]},
            {"latex": "z = 3 + 2i", "explain": "Conjugate.", "group": "B"},
        ],
    }
    assert state_errors(prob) == []
    prob["steps"][0]["state"] = ["z = 3 - 2i"]
    assert state_errors(prob)
    prob["steps"][0]["state"] = [r"\bar{z} = 3 - 2i", r"conjbarz = 3 - 2i"]
    assert state_errors(prob)


def test_state_quad_separated_givens_are_all_available() -> None:
    prob = _stated(s2=["2x - y = 6", "x - y = 1", "y = x - 1"])
    assert state_errors(prob) == []


def test_state_group_labels_are_compared_trimmed() -> None:
    prob = _stated(s2=["2x - y = 6", "y = x - 1"])
    prob["steps"][0]["group"] = "A "  # same group as step 2 once trimmed
    assert state_errors(prob) == []
    early = _stated(s1=["x - y = 1"])
    early["steps"][0]["group"] = "A "
    assert any("last step of a group" in e for e in state_errors(early))


def _live() -> dict:
    return {
        "id": "Q04",
        "display": "x + y = 8",
        "answerSpec": {"type": "number", "value": "3"},
        "steps": [
            {"latex": "x = 5", "explain": "Given.", "group": "A"},
            {"latex": "5 + y = 8", "explain": "Substitute.", "group": "A"},
            {"latex": "y = 3", "explain": "Solve.", "group": "B"},
        ],
    }


def test_state_checks_solved_variables_as_written() -> None:
    prob = _live()
    prob["steps"][1]["state"] = ["x = 5", "5 + y = 8"]
    assert state_errors(prob) == []
    for bad in (["x = 5", "x - x + y + 5 = 8"], ["x = 5 + x - x", "5 + y = 8"], ["5 + x - x = 5", "5 + y = 8"]):
        prob["steps"][1]["state"] = bad
        assert state_errors(prob), bad


def _roots() -> dict:
    return {
        "id": "Q05",
        "display": "x^2 = 9",
        "answerSpec": {"type": "number", "value": "3"},
        "steps": [
            {"latex": "x^2 = 9", "explain": "Given.", "group": "A"},
            {"latex": r"x = \pm 3", "explain": "Roots.", "group": "B"},
        ],
    }


@pytest.mark.parametrize("lines", [[r"x = \pm 3"], ["x = 3", "x = -3"]])
def test_state_plus_minus_accepts_the_sign_line_or_both_roots(lines) -> None:
    prob = _roots()
    prob["steps"][1]["state"] = lines
    assert state_errors(prob) == [], lines


@pytest.mark.parametrize("lines", [["x = 3"], ["x = -3"], ["x^2 = 9"], [r"x = \pm 4"], [r"x = \pm 3", "x = 3"]])
def test_state_plus_minus_rejects_omitted_or_wrong_roots(lines) -> None:
    prob = _roots()
    prob["steps"][1]["state"] = lines
    assert state_errors(prob), lines


def _compact_roots(step_latex: str) -> dict:
    return {
        "id": "Q06",
        "display": "(x - 1)^2 = 4",
        "answerSpec": {"type": "number", "value": "3"},
        "steps": [
            {"latex": "(x - 1)^2 = 4", "explain": "Given.", "group": "A"},
            {"latex": step_latex, "explain": "Roots.", "group": "B"},
        ],
    }


@pytest.mark.parametrize("step", [r"x = 1 \pm 2", r"x = 1 \pm2", r"x = 1\pm 2", r"x = 1\pm2"])
def test_state_plus_minus_compact_and_spaced_forms_are_both_roots(step) -> None:
    for box in ([step], ["x = 3", "x = -1"]):
        prob = _compact_roots(step)
        prob["steps"][1]["state"] = box
        assert state_errors(prob) == [], (step, box)
    for box in (["x = 3"], ["x = -1"], ["(x - 1)^2 = 4"]):
        prob = _compact_roots(step)
        prob["steps"][1]["state"] = box
        assert state_errors(prob), (step, box)


def test_state_plus_minus_command_end_is_not_a_word_boundary() -> None:
    from math_engine.step_fields import _pm_lines

    assert _pm_lines(r"x = 1 \pm3") == ["x = 1 +3", "x = 1 -3"]
    assert len(_pm_lines(r"x = 1\pm 2")) == 2
    assert _pm_lines(r"x = \pmatrix") == [r"x = \pmatrix"]


def test_state_repeats_a_plus_minus_given_from_a_quad_separated_display() -> None:
    prob = {
        "id": "Q07",
        "display": r"x = 1 \pm 2 \quad y = 3",
        "answerSpec": {"type": "number", "value": "3"},
        "steps": [
            {"latex": "y = 3", "explain": "Given.", "group": "A", "state": [r"x = 1 \pm 2", "y = 3"]},
            {"latex": "x + y = 7", "explain": "Sum.", "group": "B"},
        ],
    }
    assert state_errors(prob) == []
    prob["steps"][0]["state"] = ["x = 3", "x = -1", "y = 3"]
    assert state_errors(prob) == []
    prob["steps"][0]["state"] = [r"x = 1 \pm 3", "y = 3"]
    assert state_errors(prob)


# ---------------------------------------------------------------------------
# state liveness: an equation with a solved variable stays only while a later step uses it
# ---------------------------------------------------------------------------


def _live_system(**state) -> dict:
    """Synthetic: x found in group A, the given 3x - y = 19 used in B, the given x + y = 9 used in C."""
    steps = [
        ("4x = 28", "A"),
        ("x = 7", "A"),
        ("3(7) - y = 19", "B"),
        ("21 - y = 19", "B"),
        ("7 + y = 9", "C"),
        ("y = 2", "C"),
    ]
    prob = {
        "id": "Q10",
        "display": r"3x - y = 19 \quad x + y = 9",
        "prompt": "Solve the system.",
        "answerSpec": {"type": "number", "value": "7"},
        "steps": [{"latex": latex, "explain": "Work.", "group": group} for latex, group in steps],
    }
    for number, lines in state.items():
        prob["steps"][int(number[1:]) - 1]["state"] = lines
    return prob


_LIVE_GOOD = {"s2": ["x = 7", "3x - y = 19"], "s4": ["x = 7", "x + y = 9"], "s6": ["x = 7", "y = 2"]}


def test_state_live_equation_stays_while_a_later_step_uses_it() -> None:
    assert state_errors(_live_system(**_LIVE_GOOD)) == []
    assert step_field_errors(_live_system(**_LIVE_GOOD)) == []


def test_state_live_box_is_order_independent() -> None:
    prob = _live_system(**{**_LIVE_GOOD, "s2": ["3x - y = 19", "x = 7"], "s4": ["x + y = 9", "x = 7"]})
    assert state_errors(prob) == []


def test_state_allows_a_far_use_but_does_not_require_it() -> None:
    far = _live_system(**{**_LIVE_GOOD, "s2": ["x = 7", "3x - y = 19", "x + y = 9"]})
    assert state_errors(far) == []  # x + y = 9 is used by step 5, two groups on


def test_state_missing_next_group_equation_names_the_step() -> None:
    errors = state_errors(_live_system(**{**_LIVE_GOOD, "s2": ["x = 7"]}))
    assert any("line missing: equation used by step 3" in e for e in errors), errors
    errors = state_errors(_live_system(**{**_LIVE_GOOD, "s4": ["x = 7"]}))
    assert any("line missing: equation used by step 5" in e for e in errors), errors


def test_state_rejects_stale_lines_no_later_step_uses() -> None:
    # x + y = 9 is used later (step 5) but 4x = 28 only produced x: nobody uses it again.
    assert state_errors(_live_system(**{**_LIVE_GOOD, "s2": ["x = 7", "3x - y = 19", "4x = 28"]}))
    # Past use only: 3x - y = 19 was used by step 3, no step after the box at step 4 uses it.
    assert state_errors(_live_system(**{**_LIVE_GOOD, "s4": ["x = 7", "x + y = 9", "3x - y = 19"]}))
    # The last group box keeps only found values; 4x = 28 is past use only.
    assert state_errors(_live_system(**{**_LIVE_GOOD, "s6": ["x = 7", "y = 2", "4x = 28"]}))


def test_state_rejects_a_substituted_form_from_a_later_step() -> None:
    assert state_errors(_live_system(**{**_LIVE_GOOD, "s2": ["x = 7", "3(7) - y = 19"]}))


def test_state_last_group_needs_only_found_values() -> None:
    assert state_errors(_live_system(**{**_LIVE_GOOD, "s6": ["y = 2", "x = 7"]})) == []
    assert any("missing" in e for e in state_errors(_live_system(**{**_LIVE_GOOD, "s6": ["y = 2"]})))


def test_state_value_line_may_be_written_reversed() -> None:
    assert state_errors(_live_system(**{**_LIVE_GOOD, "s2": ["7 = x", "3x - y = 19"]})) == []


def test_state_live_rule_does_not_allow_hidden_variables_as_written() -> None:
    assert state_errors(_live_system(**{**_LIVE_GOOD, "s2": ["x = 7", "x - x + 3x - y = 19"]}))


def test_state_fails_closed_on_an_unparseable_later_step() -> None:
    prob = _live_system(**{**_LIVE_GOOD, "s2": ["x = 7", "3x - y = 19"]})
    prob["steps"][2]["latex"] = r"3(7) - y = \frac{"
    prob["steps"][3]["latex"] = r"21 - y = \frac{"  # step 4 would otherwise prove the same use
    errors = state_errors(prob)
    assert errors and all("rejected" in e for e in errors)


def test_state_cap_overflow_says_split_the_group() -> None:
    prob = _conj_system(s4=["x = 3", "y = 2", "x + y = 5"])
    assert any("split the group" in e for e in state_errors(prob))


def _conj_system(**state) -> dict:
    steps = [
        ("2x = 6", "A"),
        ("x = 3", "A"),
        ("3 + y = 5", "B"),
        ("y = 2", "B"),
        ("z = 3 + 2i", "C"),
        (r"\bar{z} = 3 - 2i", "C"),
    ]
    prob = {
        "id": "Q11",
        "display": r"z = x + yi \quad \bar{z} = x - yi \quad x + y = 5 \quad x - y = 1",
        "answerSpec": {"type": "complex", "value": "3+2i"},
        "steps": [{"latex": latex, "explain": "Work.", "group": group} for latex, group in steps],
    }
    for number, lines in state.items():
        prob["steps"][int(number[1:]) - 1]["state"] = lines
    return prob


def test_state_keeps_z_and_conjugate_equations_alive_for_the_next_group() -> None:
    box = ["x = 3", "y = 2", "z = x + yi", r"\bar{z} = x - yi"]
    assert state_errors(_conj_system(s2=["x = 3", "x + y = 5"])) == []
    good = _conj_system(s4=box, s6=["x = 3", "y = 2", "z = 3 + 2i", r"\bar{z} = 3 - 2i"])
    assert state_errors(good) == []
    missing = _conj_system(s4=["x = 3", "y = 2", "z = x + yi"])
    assert any("step 6" in e for e in state_errors(missing))


def test_state_partial_display_still_sees_prompt_givens() -> None:
    prob = {
        "id": "Q12",
        "prompt": "Solve the system $x + y = 9$ and $3x - y = 19$ for $x$ and $y$.",
        "display": "3x - y = 19",
        "answerSpec": {"type": "number", "value": 2},
        "steps": [
            {"latex": "4x = 28", "explain": "Add the two equations.", "group": "Solve for x"},
            {"latex": "x = 7", "explain": "Divide by 4.", "group": "Solve for x", "state": ["x = 7", "x + y = 9"]},
            {"latex": "7 + y = 9", "explain": "Substitute x into the first equation.", "group": "Solve for y"},
            {"latex": "y = 2", "explain": "Subtract 7.", "group": "Solve for y", "state": ["x = 7", "y = 2"]},
        ],
    }
    assert state_errors(prob) == []
    assert step_field_errors(prob) == []
