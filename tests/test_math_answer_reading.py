"""Independent examples of the supplemental reading contract and ingest wiring."""

import json
import subprocess
import sys

import pytest

from math_engine import ai_drill_ingest, answer_reading


@pytest.mark.parametrize(
    ("expression", "reading"),
    [
        ("3+5", "Three plus five"),
        ("5", "Five"),
        ("i", "i"),
        ("i", "the imaginary unit"),
        ("3+5", "  “The sum of THREE, and FIVE!”  "),
        ("5-3", "three subtracted from five"),
        ("5-3", "subtract three from five"),
        ("5-3", "the difference between five and three"),
        ("3*5", "the product of three and five"),
        ("3/5", "the quotient of three and five"),
        ("3/5", "three fifths"),
        ("3/5", "three over five"),
        ("1/2", "half"),
        ("1/2", "a half"),
        ("2/4", "two quarters"),
        ("-1/2", "negative one half"),
        ("-(1/2)", "negative (one half)"),
        ("1.020", "one point zero two zero"),
        (".05", "point zero five"),
        ("1201", "one thousand two hundred and one"),
        ("1245 + 21", "1,245 plus twenty-one"),
        ("3+5*2", "three plus five multiplied by two"),
        ("(3+5)*2", "open parenthesis three plus five close parenthesis times two"),
        ("(a-b)/(x+y)", "(a minus b) over (ex plus y)"),
        (r"\frac{x^{2}+1}{\frac{3}{5}}", "(x squared plus one) divided by (three fifths)"),
        ("2x²", "two x squared"),
        ("3+2I", "three plus two i"),
        ("2π", "two times pi"),
        ("x^3 + 1", "x to the third power plus one"),
        ("x^(2+1) + 5", "x raised to the power of (two plus one) plus five"),
        ("-x^2", "negative x squared"),
        ("(-x)^2", "(negative x) squared"),
        ("8/2/2", "eight divided by two divided by two"),
        ("8/(2/2)", "eight divided by (two divided by two)"),
        ("3+(5+2)", "three plus (five plus two)"),
    ],
)
def test_supported_readings(expression, reading):
    assert answer_reading.check_reading(expression, reading) == "match"


@pytest.mark.parametrize(
    ("expression", "reading"),
    [
        ("3+5", "eight"),
        ("3+5", "five minus three"),
        ("3+5", "five plus three"),
        ("3+5", "three plus six"),
        ("2x", "two times y"),
        ("(3+5)*2", "three plus five times two"),
        ("3+(5+2)", "three plus five plus two"),
        ("8/(2/2)", "eight divided by two divided by two"),
        ("-x^2", "(negative x) squared"),
        ("2/4", "a half"),
        ("-(1/2)", "negative one half"),
        ("3.10", "three point one"),
        ("0.12345678901234567891", "0.12345678901234567892 plus zero"),
        ("3/0", "three over two"),
    ],
)
def test_known_different_structure_is_mismatch(expression, reading):
    assert answer_reading.check_reading(expression, reading) == "mismatch"


@pytest.mark.parametrize(
    ("expression", "reading"),
    [
        ("3+5", "tree plus five"),
        ("3+5", "three plus"),
        ("3+5", "3+5"),
        ("3+5", "three added_to five"),
        ("3+5", "three plus five; the result is eight"),
        ("3+5", "the square root of sixty-four"),
        ("3+5", "three plus five or eight"),
        ("3+5", "the sum of three and five times two"),
        ("3/5+2", "three over five plus two"),
        ("x^2+1", "x to the power of two plus one"),
        ("x^2*3", "x to the power of two times three"),
        ("2", "two third"),
        ("1.2345", "1.2,345 plus zero"),
        ("3", "three" + " " * 800),
        ("3" + " " * 200, "three"),
        ("x", "(" * 81 + "x" + ")" * 81),
        ("[1,2]", "one and two"),
        ("x = 3", "x equals three"),
        ("x+X", "x plus x"),
        ("x_1", "x sub one"),
        ("3 # plus five", "three"),
        ("1e3", "one thousand"),
        ("1.__class__", "one"),
        ("__import__('os')", "three"),
        ("3 and 5", "three and five"),
        ("9**9**9", "nine to the power of nine"),
        ("9**9999", "nine to the power of nine"),
        ("([3)]", "three"),
        (r"\frac{3}", "three"),
        (r"1\quad2", "twelve"),
        ("sqrt(9)", "three"),
        ("", ""),
        (3, "three"),
        ("3", None),
    ],
)
def test_unknown_ambiguous_and_bounded_input_is_unsupported(expression, reading):
    assert answer_reading.check_reading(expression, reading) == "unsupported"


def test_precise_decimals_and_no_evaluation():
    math = "0.12345678901234567891 + 3/0"
    assert answer_reading.check_reading(math, "0.12345678901234567891 plus (three over zero)") == "match"
    assert answer_reading.check_reading(math, "0.12345678901234567892 plus (three over zero)") == "mismatch"


def test_round_trip_uses_checker_and_discards_reading(monkeypatch):
    assert answer_reading.verify_reading_round_trip("1.20/(3-x)") == "match"
    assert answer_reading.verify_reading_round_trip("sqrt(9)") == "unsupported"
    assert answer_reading.verify_reading_round_trip(" + ".join(["999999999999"] * 12)) == "unsupported"
    monkeypatch.setattr(answer_reading, "check_reading", lambda *_: "mismatch")
    with pytest.raises(ai_drill_ingest.AiContractError, match=r"^\[Q01\] Canonical English answer reading failed"):
        ai_drill_ingest._prepare_answer_reading(
            {"id": "Q01", "answerSpec": {"type": "number", "value": 3}}, "MTH-T01", enable=True
        )


@pytest.mark.parametrize(
    ("scope", "answer_spec"),
    [
        ("MTH-T01", None),
        ("MTH-T01", {"type": "number"}),
        ("MTH-T01", {"type": "choice", "correct": "A"}),
        ("MTH-T01", {"type": "solution_set", "values": ["3", "5"]}),
        ("MTH-T01", {"type": "number", "value": "sqrt(9)"}),
        ("PHY-T01", {"type": "number", "value": "3"}),
        ("PRG-T01", {"type": "predict_output", "value": "3"}),
    ],
)
def test_authoring_skips_legacy_and_out_of_scope_entries(scope, answer_spec, monkeypatch):
    # Wrong canonical text would stop an eligible item. These entries stay on the existing path.
    monkeypatch.setattr(answer_reading, "check_reading", lambda *_: "mismatch")
    item = {"id": "Q01", "answerSpec": answer_spec}
    ai_drill_ingest._prepare_answer_reading(item, scope, enable=True)
    assert item == {"id": "Q01", "answerSpec": answer_spec}


def test_reading_capability_is_explicit_versioned_and_text_free():
    item = {"id": "synthetic", "answerSpec": {"type": "complex", "value": "i"}}
    ai_drill_ingest._prepare_answer_reading(item, "MTH-T01")
    assert "readingPractice" not in item
    ai_drill_ingest._prepare_answer_reading(item, "MTH-T01", enable=True)
    assert item == {"id": "synthetic", "answerSpec": {"type": "complex", "value": "i"}, "readingPractice": "v1"}
    ai_drill_ingest._prepare_answer_reading(item, "MTH-T01")


@pytest.mark.parametrize("version", [None, 1, [], {}, "v2", "canonical reading"])
def test_rejects_unknown_reading_capability_without_echoing_it(version):
    item = {"id": "synthetic", "answerSpec": {"type": "number", "value": 3}, "readingPractice": version}
    with pytest.raises(ai_drill_ingest.AiContractError, match=r"^\[synthetic\] Unsupported readingPractice version\.$"):
        ai_drill_ingest._prepare_answer_reading(item, "MTH-T01")


def test_rejects_opt_in_for_unsupported_answer():
    item = {"id": "synthetic", "answerSpec": {"type": "number", "value": "sqrt(9)"}, "readingPractice": "v1"}
    with pytest.raises(ai_drill_ingest.AiContractError, match="does not support readingPractice"):
        ai_drill_ingest._prepare_answer_reading(item, "MTH-T01")


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (json.dumps({"math_input": "3+5", "english_reading": "three plus five"}), "match"),
        (json.dumps({"math_input": "3+5", "english_reading": "eight"}), "mismatch"),
        (json.dumps({"math_input": "3", "english_reading": "three", "answerSpec": {}}), "unsupported"),
        ("{", "unsupported"),
        (" " * 8193, "unsupported"),
    ],
)
def test_cli_returns_only_status(body, status):
    result = subprocess.run(
        [sys.executable, "-m", "math_engine.answer_reading"], input=body, capture_output=True, text=True, check=True
    )
    assert json.loads(result.stdout) == {"status": status}
    assert result.stderr == ""
