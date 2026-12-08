"""Math G1 hint check (math_engine/verify.py `hint_leaks`): synthetic fixtures only, no corpus text."""

import pytest

from math_engine.verify import VerificationError, hint_leaks, verify_problem


def _num(value, **extra):
    return {
        "id": "Q01",
        "answerSpec": {"type": "number", "value": value, "tolerance": 0},
        "answerPlain": value,
        **extra,
    }


def _choice(correct="A", label="the segment is parallel to the base", **extra):
    opts = [{"id": "A", "label": "something else entirely"}, {"id": "B", "label": "another option"}]
    for opt in opts:
        if opt["id"] == correct:
            opt["label"] = label
    return {
        "id": "Q02",
        "answerSpec": {"type": "choice", "options": opts, "correct": correct},
        "answerPlain": correct,
        **extra,
    }


@pytest.mark.parametrize("answer", ["1", "i", "-1", "-i", "oo", "7"])
def test_former_exemptions_and_infinity_leak_in_input_hint(answer):
    assert [f for f, _ in hint_leaks(_num(answer, inputHint=f"Type {answer} to continue"))] == ["inputHint"]


@pytest.mark.parametrize("answer", ["1", "i", "-1", "-i", "oo"])
def test_generic_format_hint_passes(answer):
    assert (
        hint_leaks(_num(answer, inputHint="Enter a number, or use oo for an unbounded result.".replace("oo", "inf")))
        == []
    )
    assert hint_leaks(_num(answer, inputHint="Enter the limit as a number.")) == []


@pytest.mark.parametrize("field", ["inputHint", "checkpointHint", "placeholder"])
def test_every_hint_field_is_checked(field):
    assert [f for f, _ in hint_leaks(_num("42", **{field: "so the value is 42 here"}))] == [field]


def test_whole_token_only_and_no_substring_leak():
    assert hint_leaks(_num("42", inputHint="Use 420 or x42 as examples")) == []


def test_answer_display_and_accepted_entries_leak():
    p = _num("3/4", answerDisplay="\\frac{3}{4}", inputHint="Write it as \\frac{3}{4}")
    assert hint_leaks(p)[0][1]["kind"] == "answerDisplay"
    p = {"id": "Q", "answerSpec": {"type": "text", "accepted": ["server-only", "origin"]}, "answerPlain": "server-only"}
    p["checkpointHint"] = "Think about the origin of the request"
    assert hint_leaks(p) == [("checkpointHint", {"kind": "answerSpec.accepted", "hint": p["checkpointHint"]})]


def test_choice_answer_letter_in_prose_is_not_a_leak():
    assert hint_leaks(_choice("A", checkpointHint="A parallel line keeps the ratio, so compare each side first.")) == []
    assert hint_leaks(_choice("B", inputHint="Pick B or whichever you think", checkpointHint="B is a letter")) == []


def test_choice_hint_quoting_the_correct_option_text_leaks():
    p = _choice("A", checkpointHint="Remember that the segment is parallel to the base.")
    assert [f for f, _ in hint_leaks(p)] == ["checkpointHint"]
    assert hint_leaks(_choice("A", checkpointHint="Remember that another option is possible.")) == []  # distractor text


def test_choice_literal_is_not_an_answer_for_other_types():
    assert hint_leaks(_num("choice", inputHint="Choose carefully")) == []


def test_verify_problem_rejects_a_leaking_checkpoint_hint():
    problem = {
        "id": "Q01",
        "answerSpec": {"type": "number", "value": "5", "tolerance": 0},
        "answerPlain": "5",
        "steps": [{"latex": "x = 5", "explain": "Solve.", "val": "5"}],
        "verify": {"source": "5"},
        "checkpointHint": "The result is 5.",
    }
    with pytest.raises(VerificationError, match="checkpointHint leaks the answer"):
        verify_problem(problem)
    problem["checkpointHint"] = "Isolate the variable."
    try:
        verify_problem(problem)
    except Exception as exc:  # later checks may fail on this minimal fixture; only the leak check is under test
        assert "leaks the answer" not in str(exc)


@pytest.mark.parametrize(
    ("answer", "hint"),
    [
        ("2", "Compare with $x^2$ first"),
        ("5", "The tolerance is 0.5"),
        ("2", "Use a_2 and a_{2}"),
        ("2", "Compare $x^{2}$ first"),
        ("-1", "Compare $x^{-1}$ first"),
    ],
)
def test_answer_inside_exponent_decimal_or_subscript_is_not_a_whole_token(answer, hint):
    assert hint_leaks(_num(answer, inputHint=hint)) == []


@pytest.mark.parametrize(
    "hint",
    [
        "The value is $2$",
        "Type 2 here",
        "(2)",
        "Use {2} here",
        "Write \\boxed{2}",
        "Write \\text{2}",
        "The set is \\{2\\}",
    ],
)
def test_standalone_answer_still_leaks_with_quality_rules_boundaries(hint):
    assert [f for f, _ in hint_leaks(_num("2", inputHint=hint))] == ["inputHint"]
