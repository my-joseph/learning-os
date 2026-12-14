from pathlib import Path

import pytest

from math_engine.ai_drill_ingest import check_latex_hygiene_gate, problem_latex_hygiene_fingerprint
from math_engine.verify import VerificationError, check_latex_hygiene, latex_hygiene_errors


def problem(**fields):
    return {"id": "Q01", "answerSpec": {"type": "number"}, **fields}


@pytest.mark.parametrize(
    ("field", "value", "rule"),
    [
        ("display", r"\frac{(3x^2)^4}{5/8}", "frac_slash_arg"),
        ("display", r"x^11", "unbraced_script"),
        ("display", r"3*a^3/b^2", "raw_asterisk"),
        ("display", r"(x+8)/3", "raw_slash"),
        ("display", r"\frac{x^{1/2}", "unbalanced_braces"),
        ("steps", [{"latex": r"\left. x"}], "unbalanced_left_right"),
        ("answerDisplay", r"10^-13", "unbraced_script"),
        ("steps", [{"work": [r"(4/7)"]}], "raw_slash"),
        ("steps", [{"explain": r"Multiply $3*a$"}], "raw_asterisk"),
        ("answerSpec", {"type": "choice", "options": [{"latex": r"3*a"}]}, "raw_asterisk"),
        ("display", r"x^-2", "unbraced_script"),
        ("display", r"x^+1", "unbraced_script"),
        ("display", r"a_-3", "unbraced_script"),
        ("display", r"a_+4", "unbraced_script"),
        ("display", r"a_12", "unbraced_script"),
        ("display", r"x^-n", "unbraced_script"),
    ],
)
def test_hygiene_rules_across_fields(field, value, rule):
    p = problem(**({field: value} if field != "answerSpec" else {field: value}))
    assert any(rule in error for error in latex_hygiene_errors(p))


@pytest.mark.parametrize(
    "display",
    [
        r"^{2/3}",
        r"^{3/2}",
        r"m/s",
        r"km/h",
        r"^{*}",
        r"^{ * }",
        r"\text{a * b / c}",
        r"\mathrm{m/s}",
        r"\left. x \right|",
        r"\{x\}",
        r"x^{-2}",
        r"a_{-3}",
        r"x^2",
        r"a_1",
    ],
)
def test_allowlisted_notation_passes(display):
    assert latex_hygiene_errors(problem(display=display)) == []


def test_plain_text_is_excluded_and_nested_fractions_are_allowed():
    assert (
        latex_hygiene_errors(
            problem(plainText=r"(3x^2)^4/(5/8)", display=r"\frac{\frac{5}{6}}{\frac{3}{4} - \frac{1}{8}}")
        )
        == []
    )


def test_code_items_are_excluded():
    assert latex_hygiene_errors(problem(codeType="python", display="3*a/b")) == []
    assert latex_hygiene_errors(problem(answerSpec={"type": "find_bug"}, display="3*a/b")) == []


def test_check_raises_without_echoing_content():
    with pytest.raises(VerificationError, match=r"display: raw_slash") as exc:
        check_latex_hygiene(problem(display="(4/7)"))
    assert "4/7" not in str(exc.value)


def test_corpus_baseline_is_shrink_only():
    passed, report = check_latex_hygiene_gate(Path.cwd())
    assert passed, report
    assert len(problem_latex_hygiene_fingerprint(problem(display="x"))) == 64
