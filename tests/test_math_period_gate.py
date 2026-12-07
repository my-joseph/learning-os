"""Tests for the sentence-final math-period gate, shrink-only baseline, PRG code-block isolation, and DRL-02 Q01 display."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from code_engine import verify as code_verify
from math_engine import ai_drill_ingest as ingest
from math_engine import variant_bank
from math_engine.step_fields import step_detail_errors, step_field_errors
from math_engine.verify import verify_problem
from quality_rules import has_sentence_final_math_period, sentence_final_math_period_errors, strip_rendered_code

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = ROOT / ".claude" / "skills" / "new-math-drill" / "template"
UNIT = "MTH-T01-C01-U01"
DRILL = f"DRL-{UNIT}-01"
VARIANT = f"VAR-{UNIT}-01"


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _template_draft() -> dict:
    return json.loads((TEMPLATE_DIR / "draft.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "text",
    [
        r"Simplify $\frac{1}{i^{11}}$.",
        "Solve $x$.",
        "Solve $x$ .",
        "Solve $x$.\nWrite the answer",
        "Solve $x$.\r\nWrite the answer",
        "Solve $x$. Write the answer as a number.",
        "Evaluate $$x$$.",
        "Evaluate $$\nx + 1\n$$.",
        r"Simplify \(x + 1\).",
        r"Simplify \[x + 1\].",
        r"Simplify \(x + 1\) .",
        r"The cost is $\$15$.",
        r"Use `foo` and solve $x$.",
        "He said \u201cuse $x$.\u201d",
        "He said \u2018use $x$.\u2019",
        "(Use $x$.)",
        "[Use $x$.]",
        "**Use $x$.**",
        '"Use $x$."',
        "*Use $x$.*",
        "(Use $x$.) Then continue.",
        "**Use $x$.**\nNext line",
        "**Use $x$**.",
        "Use **$x$**. Then continue.",
        "*Use $x$*.",
        "_Use $x$_.",
        "__Use $x$__.",
        "**_Use $x$_**.",
        "_**Use $x$**_.",
        "**Use _$x$_.**",
        "**Use _$x$._**",
        "***Use $x$***.",
        "**Use $x$** .",
        "(**Use $x$**.)",
        "\u201c**Use $x$**.\u201d",
        "**Use `$y$` and $x$**.",
        "Use **$$x$$**.",
        r"Use **\(x\)**.",
        r"Use **\[x\]**.",
        '```js\nconst fence = "```";\n```\nSolve $y$.',
        "Use ``` inline\nand solve $x$.\nthen ``` inline",
        "He said 'use $x + 1$.'",
        "{Use $x$.}",
        "{Use $x$.} Then continue.",
    ],
    ids=[
        "inline-end",
        "inline-simple-end",
        "space-before-period",
        "before-lf-newline",
        "before-crlf-newline",
        "mid-sentence",
        "display-dollar",
        "display-dollar-multiline",
        "paren-inline",
        "bracket-display",
        "paren-space-period",
        "escaped-dollar-inside-math",
        "code-span-plus-math-period",
        "closing-curly-double-quote",
        "closing-curly-single-quote",
        "closing-round-bracket",
        "closing-square-bracket",
        "closing-bold-marker",
        "closing-straight-double-quote",
        "closing-italic-marker",
        "closing-round-bracket-mid-sentence",
        "closing-bold-before-newline",
        "closing-bold-then-period",
        "closing-bold-then-period-mid-sentence",
        "closing-star-italic-then-period",
        "closing-underscore-italic-then-period",
        "closing-double-underscore-then-period",
        "closing-nested-bold-underscore-then-period",
        "closing-nested-underscore-bold-then-period",
        "closing-underscore-period-bold",
        "period-then-closing-underscore-bold",
        "closing-triple-star-then-period",
        "closing-bold-space-period",
        "closing-bold-then-period-inside-parens",
        "closing-bold-then-period-inside-curly-quotes",
        "inline-code-plus-math-closing-bold-then-period",
        "display-dollar-closing-bold-then-period",
        "paren-inline-closing-bold-then-period",
        "bracket-display-closing-bold-then-period",
        "properly-closed-fence-then-math-period",
        "midline-triple-backticks-not-a-fence",
        "non-code-single-quote-with-math-period",
        "closing-curly-brace",
        "closing-curly-brace-mid-sentence",
    ],
)
def test_detects_sentence_final_math_period(text: str) -> None:
    assert has_sentence_final_math_period(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "Simplify $3.5$",
        "The value is $3.5$ today.",
        "Evaluate $x$.5 for $x = 1$",
        "Write $x$, e.g. $2$",
        "Write $x$ e.g. $2$",
        "Find $x$ (e.g., $x > 0$).",
        "Find the value of $x$ in the equation.",
        r"Simplify $\frac{1}{i^{11}}$",
        "Solve $x$?",
        "Compute $x$!",
        r"The fee is \$15.",
        "List $1, 2, 3$... and stop.",
        "Open `$x$.` in the editor.",
        "Use ``$x$.`` in the editor.",
        "**Use `$x$.`**",
        "Use `$$x$$.` and `\\(y\\).` literally.",
        "Return '$x$.' from the helper.",
        'Check the snippet:\n```js\nconst s = "$x$.";\n```\nThen return the sum.',
        'Check:\n```js\nconst fence = "```";\nconst s = "$x$.";\n```\nReturn `s`.',
        'Trace the snippet:\n```js\nconst s = "$x$.";\nconst t = "\\\\(y\\\\).";',
        '> ```js\n> const s = "$x$.";\n> ```',
        '- Example:\n  ```js\n  const s = "$x$.";\n  ```',
        "($x$)",
        "($x$.5)",
        "Use `$x$.)` in code.",
        "Use `$x$.}` in code.",
        'Check:\n```js\nconst s = "($x$.)";\n```\n',
        "{Use $x$}",
        "{$x$.5}",
        "**Use $x$**",
        "*Use $x$*",
        "[Use $x$]",
        '"Use $x$"',
        "**$x$** and",
        "**$x$**,",
        "**$x$**.5",
        "**$x$.5**",
        "**$x$**...",
        "**Use $x$** and $y$ in prose.",
        "**Use `$x$`**.",
        "Use `**$x$**.` in Markdown.",
        "Find $x$ (see **$y$**).",
        "Use **$x$**; then continue.",
        "Plain prose with no math spans.",
    ],
    ids=[
        "period-inside-math",
        "period-inside-math-with-trailing-word",
        "decimal-right-after-math",
        "comma-eg-after-math",
        "eg-after-math",
        "paren-eg-ending-paren",
        "sentence-ends-in-word",
        "math-without-period",
        "math-question-mark",
        "math-exclamation",
        "escaped-dollar-plain-text",
        "ellipsis-after-math",
        "inline-code-span-ignored",
        "double-backtick-inline-code-ignored",
        "inline-code-inside-bold-ignored",
        "inline-code-display-and-paren-ignored",
        "single-quoted-inline-code-ignored",
        "fenced-code-block-ignored",
        "fenced-block-with-triple-backtick-string",
        "unclosed-fence-to-eof-ignored",
        "blockquote-fenced-code-ignored",
        "list-fenced-code-ignored",
        "parens-without-period",
        "decimal-after-math-inside-parens",
        "closing-paren-period-inside-inline-code",
        "closing-brace-period-inside-inline-code",
        "closing-paren-period-inside-fenced-code",
        "curly-brace-without-period",
        "decimal-after-math-inside-curly-brace",
        "bold-without-period",
        "italic-without-period",
        "bracket-without-period",
        "quote-without-period",
        "bold-math-followed-by-word",
        "bold-math-followed-by-comma",
        "decimal-after-closing-bold",
        "decimal-inside-bold",
        "ellipsis-after-closing-bold",
        "bold-math-followed-by-prose-and-math",
        "inline-code-inside-bold-then-period",
        "bold-math-and-period-inside-inline-code",
        "paren-with-bold-math-before-period",
        "bold-math-followed-by-semicolon",
        "plain-prose",
    ],
)
def test_allows_valid_text_and_adversarial_near_misses(text: str) -> None:
    assert has_sentence_final_math_period(text) is False


@pytest.mark.parametrize(
    ("field_setter", "expected_field"),
    [
        (lambda p: p.__setitem__("prompt", "Solve $4x + 7 = 39$."), "prompt"),
        (lambda p: p.__setitem__("context", "The rate is $r$."), "context"),
        (lambda p: p.__setitem__("checkpointHint", "Remember $a + b$."), "checkpointHint"),
        (lambda p: p.__setitem__("inputHint", "Write as $a + bi$."), "inputHint"),
        (lambda p: p.__setitem__("placeholder", "Enter $x$."), "placeholder"),
        (lambda p: p.__setitem__("category", "Topic $x$."), "category"),
        (lambda p: p["steps"][0].__setitem__("explain", "Simplify $x$."), "steps[0].explain"),
        (lambda p: p["steps"][0].__setitem__("group", "Step $x$."), "steps[0].group"),
        (
            lambda p: p.__setitem__(
                "answerSpec", {"type": "choice", "options": [{"id": "A", "label": "Value $x$."}], "correct": "A"}
            ),
            "options[0].label",
        ),
        (
            lambda p: p.__setitem__("examples", [{"input": "1", "output": "2", "explanation": "Because $x$."}]),
            "examples[0].explanation",
        ),
        (lambda p: p.__setitem__("constraints", ["Assume $n > 0$."]), "constraints[0]"),
        (
            lambda p: p.__setitem__("visibleTests", [{"id": "t1", "name": "Returns $x$.", "testCode": ""}]),
            "visibleTests[0].name",
        ),
        (
            lambda p: p.__setitem__(
                "figure", {"kind": "geometry_2d", "title": "Angle $x$.", "points": {}, "shapes": []}
            ),
            "figure.title",
        ),
        (
            lambda p: p.__setitem__(
                "figure", {"kind": "geometry_2d", "note": "Scale $k$.", "points": {}, "shapes": []}
            ),
            "figure.note",
        ),
    ],
)
def test_checks_all_learner_visible_schema_fields(field_setter, expected_field: str) -> None:
    prob = {"id": "Q01", "steps": [{"latex": "x = 1", "explain": "Clean explanation."}]}
    field_setter(prob)
    errors = sentence_final_math_period_errors(prob)
    assert len(errors) == 1
    assert expected_field in errors[0]
    assert "drop the period after the equation" in errors[0]


def test_math_drill_ingest_and_check_reject_sentence_final_math_period(tmp_path: Path) -> None:
    draft = _template_draft()
    draft["problems"][1]["prompt"] = "Solve for $x$: **$4x + 7 = 39$**."

    errors = ingest.check_ai_drill(draft, vault_dir=str(TEMPLATE_DIR), allow_step_detail_baseline=False)
    assert any("[Q02] prompt" in err and "drop the period after the equation" in err for err in errors), errors

    with pytest.raises(ingest.AiContractError, match="drop the period after the equation"):
        ingest.ingest_ai_drill(draft, data_root=str(tmp_path / "data"), vault_dir=str(TEMPLATE_DIR))


def test_variant_bank_add_and_check_reject_new_violation_while_preserving_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    variants_dir = tmp_path / "variants"
    monkeypatch.setenv("VARIANTS_DIR", str(variants_dir))
    seed_bank = json.loads((ROOT / "drills" / "variants" / "MTH-T01-C04.json").read_text(encoding="utf-8"))
    variant_bank.save_bank("MTH-T01-C04", seed_bank, variants_dir=str(variants_dir))

    bad_var = {
        "parentProblem": "DRL-MTH-T01-C04-01/Q01",
        "level": 1,
        "category": "Fraction Simplification",
        "archetype": "problem-solving",
        "archetypeKey": "c04-fraction-simplification-gcf",
        "form": "direct",
        "context": "",
        "verificationLevel": "partial",
        "prompt": r"Reduce **$\frac{26}{39}$**.",
        "display": r"\frac{26}{39}",
        "plainText": "26/39",
        "givens": {"a": 26, "b": 39},
        "constants": {},
        "trapGivens": [26, 39],
        "answerSpec": {"type": "number", "value": "2/3", "tol": 0, "forms": ["reduced_fraction", "exact"]},
        "answerPlain": "2/3",
        "answerDisplay": r"\frac{2}{3}",
        "inputHint": "Enter a reduced fraction",
        "commonTrapTag": "c04-partial-common-factor-reduction",
        "trapDerivation": "(39 - 26) / 39",
        "trapValue": "1/3",
        "verify": {"source": "26 / 39", "trapValue": "1/3"},
        "checkpointHint": "Factor out the greatest common divisor shared by numerator and denominator.",
        "references": ["MTH-T01-C04"],
        "review": {"verdict": "pass", "note": "Verified test variant."},
        "steps": [
            {
                "latex": r"\frac{26}{39} = \frac{2 \cdot 13}{3 \cdot 13}",
                "explain": "Factor out the greatest common divisor.",
                "eq": ["26 / 39", "(2 * 13) / (3 * 13)"],
            },
            {
                "latex": r"\frac{2 \cdot 13}{3 \cdot 13} = \frac{2}{3}",
                "explain": "Cancel the common factor.",
                "val": "2/3",
            },
        ],
    }

    with pytest.raises(variant_bank.VariantBankError, match="drop the period after the equation"):
        variant_bank.add_variants({"unitCode": "MTH-T01-C04", "variants": [bad_var]}, variants_dir=str(variants_dir))

    errs = variant_bank.check_variant_bank(
        {
            "unitCode": "MTH-T01-C04",
            "variants": [
                bad_var
                | {
                    "variantId": "VAR-MTH-T01-C04-c04-fraction-simplification-gcf-99",
                    "sourceArchetype": "c04-fraction-simplification-gcf",
                }
            ],
        }
    )
    assert any("drop the period after the equation" in err for err in errs), errs


@pytest.mark.parametrize(
    "prompt",
    [
        r"Price is \$5. Use the `$` operator.",
        r"Total cost is \$12 and tax is \$3. Format with `${amount}`.",
        r"Return `\$5` or `$total` when price is \$5.",
        r"The fee is $\$15$ in USD and `a$b` in regex.",
        'Use `price = "$5"` in:\n```js\nconst tag = "$";\n```\nPrice is \\$5.',
        r"Price is \$5 and total is $x$ in the loop.",
    ],
)
def test_prg_ignores_escaped_and_code_dollars_for_delimiter_balance(prompt: str) -> None:
    code_verify.check_text_safety("Q01", "prompt", prompt)


@pytest.mark.parametrize(
    "prompt",
    [
        r"Price is \$5 and total is $x",
        "Use `$` and return $5.",
        '```js\nconst s = "$";\n```\nPrice is $5',
    ],
)
def test_prg_rejects_unbalanced_prose_math_delimiters(prompt: str) -> None:
    with pytest.raises(code_verify.VerificationError, match=r"unbalanced \$ delimiters"):
        code_verify.check_text_safety("Q01", "prompt", prompt)


def test_prg_verify_enforces_rule_outside_code_blocks() -> None:
    # Plain prose and code blocks with `$x$.` inside pass, matching Studio renderer rules.
    code_verify.check_text_safety("Q01", "prompt", "Return the sum of items in `nums`.")
    code_verify.check_text_safety("Q01", "prompt", 'Trace `$x$.` and:\n```js\nconst s = "$x$.";\n```\nReturn `s`.')
    code_verify.check_text_safety(
        "Q01",
        "prompt",
        'Trace ``$x$.`` and:\n```js\nconst fence = "```";\nconst s = "$x$.";\n```\nReturn `s`.',
    )
    code_verify.check_text_safety("Q01", "prompt", 'Unclosed fence:\n```js\nconst s = "$x$.";')
    code_verify.check_text_safety("Q01", "prompt", "Return `$5` from `nums`.")

    # Math span ending a sentence outside code blocks fails (including before closing delimiters or after a closed fence).
    with pytest.raises(code_verify.VerificationError, match="drop the period after the equation"):
        code_verify.check_text_safety("Q01", "prompt", "Return the sum $a + b$.")
    with pytest.raises(code_verify.VerificationError, match="drop the period after the equation"):
        code_verify.check_text_safety("Q01", "prompt", "**Use $x$.**")
    with pytest.raises(code_verify.VerificationError, match="drop the period after the equation"):
        code_verify.check_text_safety("Q01", "prompt", "**Use $x$**.")
    with pytest.raises(code_verify.VerificationError, match="drop the period after the equation"):
        code_verify.check_text_safety("Q01", "prompt", '```js\nconst s = "$x$.";\n```\nReturn $y$.')

    prob = {
        "id": "Q01",
        "archetype": "problem-solving",
        "codeType": "implement",
        "archetypeKey": "prg-math-period-test",
        "category": "Core Skill",
        "level": 1,
        "prompt": 'Implement `f()`:\n```js\nconst fence = "```";\nconst s = "$x$.";\n```\nReturn `s`.',
        "examples": [{"input": "[1, 2]", "output": "3", "explanation": "(Sum equals $3$.)"}],
        "steps": [{"explain": "Add the elements."}],
        "answerSpec": {"type": "text", "value": "3"},
        "answerPlain": "3",
        "checkpointHint": "Use a loop.",
        "commonTrapTag": "off-by-one",
        "trapDerivation": "0",
        "verify": {"trapValue": "0"},
        "visibleTests": [{"name": "ok", "testCode": "assert.strictEqual(1, 1);"}],
        "hiddenTests": [{"name": "edge", "testCode": "assert.strictEqual(1, 1);"}],
        "solutionCode": "function f() { return 3; }",
    }
    # Directly verify sentence_final_math_period_errors and verify_problem catch examples[0].explanation while ignoring fenced code.
    assert sentence_final_math_period_errors(prob) == [
        "[Q01] examples[0].explanation ends a sentence with a math span followed by a period "
        "(the learner may read it as a multiplication dot); "
        "drop the period after the equation or rephrase so the sentence does not end in math."
    ]
    with pytest.raises(code_verify.VerificationError, match=r"examples\[0\]\.explanation"):
        code_verify.verify_problem(prob)

    # Confirm strip_rendered_code preserves prose while replacing fenced and inline code.
    assert strip_rendered_code('A\n```js\nconst fence = "```";\n```\nB `$x$.`') == "A\n CODE \nB  CODE "


@pytest.fixture
def saved_math_period(tmp_path: Path):
    problem = {
        "id": "Q01",
        "display": "2x = 8",
        "prompt": "Solve $2x = 8$.",
        "steps": [{"latex": "x = 4", "explain": "Divide by $2$."}],
    }
    variant = {**problem, "variantId": VARIANT}
    drill_file = tmp_path / "drills" / "data" / UNIT / f"{DRILL}.json"
    variant_file = tmp_path / "drills" / "variants" / f"{UNIT}.json"
    baseline = {
        "drills": {DRILL: {"Q01": ingest.problem_math_period_fingerprint(problem)}},
        "variants": {UNIT: {VARIANT: ingest.problem_math_period_fingerprint(variant)}},
    }
    _write(drill_file, {"drillId": DRILL, "problems": [problem]})
    _write(variant_file, {"unitCode": UNIT, "variants": [variant]})
    _write(tmp_path / ingest.MATH_PERIOD_BASELINE_PATH, baseline)
    return problem, drill_file, variant_file, baseline


def test_math_period_fingerprint_allows_display_edit_and_blocks_text_edit(tmp_path: Path, saved_math_period) -> None:
    problem, drill_file, _, baseline = saved_math_period
    assert ingest.check_math_period_gate(tmp_path)[0]
    ingest.validate_math_period(problem, drill_id=DRILL, baseline=baseline)
    with pytest.raises(ingest.AiContractError):
        ingest.validate_math_period(problem)

    # Editing `display` (pure LaTeX, like Part 2) preserves the text-field fingerprint.
    problem_disp = copy.deepcopy(problem)
    problem_disp["display"] = "x = 4"
    _write(drill_file, {"drillId": DRILL, "problems": [problem_disp]})
    assert ingest.check_math_period_gate(tmp_path)[0]

    # Editing a checked text field without fixing the period triggers a fingerprint mismatch.
    problem_bad = copy.deepcopy(problem)
    problem_bad["prompt"] = "Solve $2x = 8$ .\n"
    _write(drill_file, {"drillId": DRILL, "problems": [problem_bad]})
    passed, report = ingest.check_math_period_gate(tmp_path)
    assert not passed and "fingerprint mismatch" in report and DRILL in report
    assert problem_bad["prompt"] not in report
    with pytest.raises(ingest.AiContractError):
        ingest.validate_math_period(problem_bad, drill_id=DRILL, baseline=baseline)


def test_math_period_baseline_rejects_stale_unbaselined_malformed_and_refreshed(
    tmp_path: Path, saved_math_period, monkeypatch: pytest.MonkeyPatch
) -> None:
    problem, drill_file, variant_file, baseline = saved_math_period

    # Fixed item and quarantined variant become stale.
    fixed = copy.deepcopy(problem)
    fixed["prompt"] = "Solve $2x = 8$"
    fixed["steps"][0]["explain"] = "Divide by $2$"
    _write(drill_file, {"drillId": DRILL, "problems": [fixed]})
    _write(variant_file, {"unitCode": UNIT, "status": "quarantined", "variants": [{**problem, "variantId": VARIANT}]})
    passed, report = ingest.check_math_period_gate(tmp_path)
    assert not passed
    assert report.count("Stale math-period baseline entry") == 2

    # Unbaselined violation fails.
    _write(drill_file, {"drillId": DRILL, "problems": [problem]})
    baseline["drills"] = {}
    _write(tmp_path / ingest.MATH_PERIOD_BASELINE_PATH, baseline)
    assert "Unbaselined math-period violation" in ingest.check_math_period_gate(tmp_path)[1]

    # Refreshing a published fingerprint cannot grandfather edits.
    published = json.loads(json.dumps(baseline))
    published["drills"][DRILL] = {"Q01": ingest.problem_math_period_fingerprint(problem)}
    monkeypatch.setattr(ingest, "_published_math_period_baseline", lambda _root: published)
    edited = copy.deepcopy(problem)
    edited["prompt"] = "Compute $2x = 8$."
    baseline["drills"][DRILL] = {"Q01": ingest.problem_math_period_fingerprint(edited)}
    _write(drill_file, {"drillId": DRILL, "problems": [edited]})
    _write(tmp_path / ingest.MATH_PERIOD_BASELINE_PATH, baseline)
    passed, report = ingest.check_math_period_gate(tmp_path)
    assert not passed and "Added or refreshed math-period baseline entry" in report

    # Malformed / duplicate baseline JSON fails.
    (tmp_path / ingest.MATH_PERIOD_BASELINE_PATH).write_text(
        '{"drills": {}, "variants": {}, "drills": {}}', encoding="utf-8"
    )
    with pytest.raises(ingest.AiContractError):
        ingest.load_math_period_baseline(tmp_path)
    assert not ingest.check_math_period_gate(tmp_path)[0]


def test_canonical_math_period_baseline_is_current() -> None:
    passed, report = ingest.check_math_period_gate(ROOT)
    assert passed, report


def test_drl_mth_t02_c01_u01_02_q01_display_uses_prompt_values_and_passes_gates() -> None:
    path = ROOT / "drills" / "data" / "MTH-T02-C01-U01" / "DRL-MTH-T02-C01-U01-02.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    q01 = next(p for p in doc["problems"] if p["id"] == "Q01")
    assert q01["display"] == r"\frac{1}{i^{11}} = i^{-11}"
    assert "11" in q01["display"]
    assert "n" not in q01["display"]
    assert step_field_errors(q01) == []
    assert step_detail_errors(q01) == []
    assert verify_problem(copy.deepcopy(q01))
    assert (
        ingest.check_ai_drill(
            doc,
            check_step_math=False,
            allow_l2_baseline=True,
            allow_step_detail_baseline=True,
            allow_math_period_baseline=True,
        )
        == []
    )
