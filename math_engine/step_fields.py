"""Optional display fields on ``steps[]``: ``op`` (ghost operation), ``expand`` (ghost expansion) and ``group`` (heading).

Both fields are optional and independent of ``steps[].unit`` (bridge drills) and of the L2 real-step floor
(``count_real_steps`` reads only ``latex`` and ``explain``). Rules: ``rules/03_stem.md`` §1, ``rules/06_quality_contract.md`` §2.1.

``op`` grammar
    ONE operator (``+``, ``-``, ``×``, ``÷``; ``−`` is read as ``-``) followed by ONE operand, for example
    ``"-8"``, ``"+3x"``, ``"×2"``, ``"÷4"``, ``"×(3-4i)"``. No LaTeX, braces, ``$``, ``=`` or a second operator
    outside parentheses (``"-8÷2"`` is rejected; write ``"÷(...)"`` for a compound operand).

``op`` gate (side-wise, never skipped)
    The operation is applied to BOTH sides of the previous line with SymPy and each result must equal the matching
    side of this step's ``latex``. Anything that cannot be parsed (the step line, the previous line or the operand)
    makes ``op`` REJECTED, so a wrong ghost can never pass because it was unreadable. Authors omit ``op`` on such steps.

    The previous line of step N > 1 is the ``latex`` of step N-1. The previous line of step 1 is the given
    equation: ``display`` when it is one single equation, otherwise the only inline ``$...$`` equation of the
    prompt; if neither is unique, ``op`` on step 1 is rejected.

``expand`` gate
    One LaTeX line, same shape as the step's ``latex``, showing the expanded form before simplifying. It must parse
    (otherwise rejected), be equivalent side by side to the previous line (with this step's ``op`` applied when
    present) and to the step's result, have more top-level terms than the expression it expands, and not be identical
    to ``latex``. Complex numbers: keep ``i^{2}`` visible in ``expand``; ``i^{2} = -1`` is applied in ``latex``.

``group`` gate
    A short English heading (1-40 characters, no ``$``, ``\\`` or control characters). If any step has ``group``
    every step has one, the groups are contiguous (A, B, A is invalid), and there are at least 2 groups.
"""

from __future__ import annotations

import random
import re
from typing import Any, Dict, List, Optional, Tuple

import sympy as sp

from math_engine._parse import WHITELIST_CONSTANTS, WHITELIST_FUNCS, SafeParseError, safe_parse

MAX_OP_LEN = 24
MAX_GROUP_LEN = 40
MAX_EXPAND_LEN = 200

_OP_SYMBOLS = {"+": "+", "-": "-", "−": "-", "×": "*", "÷": "/"}
_OP_RE = re.compile(r"^\s*([+\-−×÷])\s*(\S.*?)\s*$")
_OP_FORBIDDEN_RE = re.compile(r"[\\{}$=<>,;:&|!?]")
_OPERAND_OPERATORS = set("+-−×÷*/")
_INLINE_MATH_RE = re.compile(r"\$([^$]+)\$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_KNOWN_NAMES = set(WHITELIST_FUNCS) | set(WHITELIST_CONSTANTS) | {"I"}


# ---------------------------------------------------------------------------
# op grammar
# ---------------------------------------------------------------------------


def parse_op(op: Any) -> Tuple[Optional[Tuple[str, str]], Optional[str]]:
    """Return ``((operator, operand), None)`` for a valid ``op`` string, else ``(None, reason)``.

    ``operator`` is one of ``+ - * /`` and ``operand`` is a plain expression string (``×``/``÷``/``−`` normalised).
    """
    if not isinstance(op, str) or not op.strip():
        return None, "must be a non-empty string"
    if len(op) > MAX_OP_LEN:
        return None, f"is longer than {MAX_OP_LEN} characters"
    if _CONTROL_RE.search(op) or _OP_FORBIDDEN_RE.search(op):
        return None, "contains LaTeX or a character outside the op grammar"
    match = _OP_RE.match(op)
    if not match:
        return None, "must start with one operator (+ - × ÷)"
    symbol, operand = match.group(1), match.group(2)
    depth = 0
    for ch in operand:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return None, "has unbalanced parentheses"
        elif depth == 0 and ch in _OPERAND_OPERATORS:
            return None, "has more than one operation (put a compound operand in parentheses)"
    if depth != 0:
        return None, "has unbalanced parentheses"
    normalised = operand.replace("−", "-").replace("×", "*").replace("÷", "/")
    return (_OP_SYMBOLS[symbol], normalised), None


# ---------------------------------------------------------------------------
# restricted LaTeX -> plain expression
# ---------------------------------------------------------------------------


def _braced(text: str, start: int) -> Optional[Tuple[str, int]]:
    """Return ``(content, index_after)`` for the ``{...}`` group opening at ``text[start]``."""
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : index], index + 1
    return None


def _replace_command(text: str, command: str, arity: int, template: str) -> Optional[str]:
    """Replace every ``\\command{..}{..}`` by ``template`` (``{0}``, ``{1}``) or return None when malformed."""
    marker = "\\" + command
    while marker in text:
        index = text.index(marker)
        pos = index + len(marker)
        while pos < len(text) and text[pos] == " ":
            pos += 1
        args: List[str] = []
        for _ in range(arity):
            got = _braced(text, pos)
            if got is None:
                return None
            args.append(got[0])
            pos = got[1]
        text = text[:index] + template.format(*args) + text[pos:]
    return text


def latex_to_plain(side: str) -> Optional[str]:
    """Convert a restricted LaTeX expression to the plain syntax ``safe_parse`` reads, or None if unsupported."""
    s = side.strip()
    if not s:
        return None
    s = re.sub(r"\\(?:left|right)\b\s*", "", s)
    s = re.sub(r"\\[,;!]|\\ ", " ", s)
    s = s.replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac")
    for command, arity, template in (("frac", 2, "(({0})/({1}))"), ("sqrt", 1, "sqrt({0})")):
        s = _replace_command(s, command, arity, template)  # type: ignore[assignment]
        if s is None:
            return None
    s = s.replace("\\cdot", "*").replace("\\times", "*").replace("\\div", "/").replace("\\pi", "pi")
    # Exponents: ^{...} and ^x
    out = []
    i = 0
    while i < len(s):
        if s[i] == "^":
            j = i + 1
            while j < len(s) and s[j] == " ":
                j += 1
            got = _braced(s, j)
            if got is not None:
                out.append("**(" + got[0] + ")")
                i = got[1]
                continue
            out.append("**")
            i += 1
            continue
        out.append(s[i])
        i += 1
    s = "".join(out).replace("{", "(").replace("}", ")")
    if "\\" in s or "_" in s or "&" in s:
        return None
    return s


def _prepare_expr(plain: str, imaginary: bool) -> str:
    """Make implicit imaginary units explicit when ``imaginary`` (``yi`` -> ``y*i``)."""
    if imaginary:
        plain = re.sub(
            r"(?<![A-Za-z_])([A-Za-z])i(?![A-Za-z_0-9])",
            lambda m: m.group(0) if m.group(0) == "pi" else f"{m.group(1)}*i",
            plain,
        )
        plain = re.sub(r"(?<![A-Za-z_])i([A-Za-z])(?![A-Za-z_0-9])", r"i*\1", plain)
    return plain


def _to_expr(plain: str, imaginary: bool, evaluate: bool = True) -> Optional[sp.Expr]:
    plain = _prepare_expr(plain, imaginary)
    tokens = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", plain))
    if imaginary:
        variables = sorted(t for t in tokens if t not in _KNOWN_NAMES and t != "i")
    else:
        variables = sorted(t for t in tokens if t not in _KNOWN_NAMES)
    try:
        return safe_parse(plain, variables=variables, allow_i=imaginary, evaluate=evaluate)
    except (SafeParseError, ValueError, TypeError, ZeroDivisionError):
        return None
    except Exception:  # noqa: BLE001 - any parser failure means "cannot parse", never "skip"
        return None


def _split_equation(latex: Any) -> Optional[Tuple[str, str]]:
    """Return the two sides of a single-equation LaTeX line, or None."""
    if not isinstance(latex, str) or "\\begin" in latex or "\\\\" in latex or "&" in latex:
        return None
    if re.search(r"[<>]|\\(?:le|ge|ne|neq|leq|geq|approx|equiv|quad|qquad|land|lor|text)\b", latex):
        return None
    if latex.count("=") != 1:
        return None
    left, right = latex.split("=")
    if not left.strip() or not right.strip():
        return None
    return left, right


def _sides_to_exprs(latex: Any, imaginary: bool) -> Optional[Tuple[sp.Expr, sp.Expr]]:
    sides = _split_equation(latex)
    if sides is None:
        return None
    exprs = []
    for side in sides:
        plain = latex_to_plain(side)
        if plain is None:
            return None
        expr = _to_expr(plain, imaginary)
        if expr is None:
            return None
        exprs.append(expr)
    return exprs[0], exprs[1]


def _equal(a: sp.Expr, b: sp.Expr) -> bool:
    diff = a - b
    try:
        if sp.expand(sp.together(diff)) == 0 or sp.simplify(diff) == 0:
            return True
    except Exception:  # noqa: BLE001
        pass
    symbols = sorted(diff.free_symbols, key=str)
    rng = random.Random(7)
    try:
        for _ in range(4):
            subs = {s: sp.Rational(rng.randint(2, 19), rng.randint(2, 7)) for s in symbols}
            value = sp.N(diff.subs(subs))
            if value.has(sp.zoo, sp.nan, sp.oo) or abs(complex(value)) > 1e-9:
                return False
        return True
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# problem-level checks
# ---------------------------------------------------------------------------


def _is_imaginary_problem(prob: Dict[str, Any]) -> bool:
    spec = prob.get("answerSpec") if isinstance(prob.get("answerSpec"), dict) else {}
    if spec.get("type") == "complex":
        return True
    haystack = []
    for step in prob.get("steps") or []:
        if isinstance(step, dict):
            for key in ("eq", "val"):
                value = step.get(key)
                haystack.append(" ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value or ""))
    haystack.append(str(prob.get("plainText") or ""))
    return bool(re.search(r"(?<![A-Za-z_])I(?![A-Za-z_])", " ".join(haystack)))


def given_equation(prob: Dict[str, Any]) -> Optional[str]:
    """The previous line of step 1: ``display`` if it is one equation, else the prompt's only inline equation."""
    display = prob.get("display")
    if isinstance(display, str) and _split_equation(display) is not None:
        return display
    candidates = [m for m in _INLINE_MATH_RE.findall(str(prob.get("prompt") or "")) if _split_equation(m)]
    return candidates[0] if len(candidates) == 1 else None


def op_errors(prob: Dict[str, Any]) -> List[str]:
    """Return one error per step whose ``op`` is invalid, unparseable or does not match the step."""
    steps = prob.get("steps")
    if not isinstance(steps, list):
        return []
    pid = prob.get("id", "?")
    imaginary = _is_imaginary_problem(prob)
    errors: List[str] = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or "op" not in step:
            continue
        label = f"[{pid}] Step {index + 1} op {step['op']!r}"
        parsed, reason = parse_op(step["op"])
        if parsed is None:
            errors.append(f"{label} rejected: {reason}.")
            continue
        operator, operand_text = parsed
        previous_latex = steps[index - 1].get("latex") if index else given_equation(prob)
        previous = _sides_to_exprs(previous_latex, imaginary)
        if previous is None:
            where = "the previous step" if index else "the given equation (display / prompt)"
            errors.append(f"{label} rejected: {where} cannot be read as one parseable equation; omit op on this step.")
            continue
        current = _sides_to_exprs(step.get("latex"), imaginary)
        if current is None:
            errors.append(f"{label} rejected: this step's latex cannot be read as one parseable equation; omit op.")
            continue
        operand = _to_expr(operand_text, imaginary)
        if operand is None:
            errors.append(f"{label} rejected: the operand cannot be parsed.")
            continue
        if operator in "*/" and operand == 0:
            errors.append(f"{label} rejected: multiplying or dividing by zero.")
            continue
        applied = []
        for side in previous:
            if operator == "+":
                applied.append(side + operand)
            elif operator == "-":
                applied.append(side - operand)
            elif operator == "*":
                applied.append(side * operand)
            else:
                applied.append(side / operand)
        if not (_equal(applied[0], current[0]) and _equal(applied[1], current[1])):
            errors.append(
                f"{label} does not match: applying it to both sides of the previous line does not give this step's "
                "left and right sides."
            )
    return errors


def group_errors(prob: Dict[str, Any]) -> List[str]:
    """Return errors for the ``group`` headings (all-or-none, contiguous, at least 2 groups)."""
    steps = prob.get("steps")
    if not isinstance(steps, list):
        return []
    pid = prob.get("id", "?")
    with_group = [i for i, s in enumerate(steps) if isinstance(s, dict) and "group" in s]
    if not with_group:
        return []
    errors: List[str] = []
    if len(with_group) != len(steps):
        missing = [str(i + 1) for i, s in enumerate(steps) if not (isinstance(s, dict) and "group" in s)]
        errors.append(
            f"[{pid}] If any step has 'group', every step needs one (missing on step(s) {', '.join(missing)})."
        )
    labels: List[Optional[str]] = []
    for i in with_group:
        value = steps[i]["group"]
        if not isinstance(value, str) or not value.strip():
            errors.append(f"[{pid}] Step {i + 1} group must be a non-empty string.")
            labels.append(None)
            continue
        if len(value.strip()) > MAX_GROUP_LEN:
            errors.append(f"[{pid}] Step {i + 1} group is longer than {MAX_GROUP_LEN} characters.")
        if "$" in value or "\\" in value or _CONTROL_RE.search(value):
            errors.append(
                f"[{pid}] Step {i + 1} group must be a plain English heading (no $, backslash or control characters)."
            )
        labels.append(value.strip())
    if errors:
        return errors
    seen = set()
    previous = None
    for i, label in zip(with_group, labels):
        if label != previous:
            if label in seen:
                errors.append(
                    f"[{pid}] Step {i + 1} group {label!r} is not contiguous (it appeared earlier and was left)."
                )
            seen.add(label)
            previous = label
    if len(seen) < 2 and not errors:
        errors.append(f"[{pid}] 'group' needs at least 2 groups; omit it on a single-group derivation.")
    return errors


# ---------------------------------------------------------------------------
# expand: ghost expansion line shown between the previous line and the result
# ---------------------------------------------------------------------------


def _line_sides(latex: Any) -> Optional[List[str]]:
    """Sides of a one-equation line (two items) or of a bare expression (one item); None when not readable."""
    if not isinstance(latex, str) or not latex.strip():
        return None
    if "=" in latex:
        sides = _split_equation(latex)
        return list(sides) if sides else None
    if "\\begin" in latex or "\\\\" in latex or "&" in latex or re.search(r"[<>]", latex):
        return None
    return [latex]


def _line_exprs(latex: Any, imaginary: bool, evaluate: bool = True) -> Optional[List[sp.Expr]]:
    sides = _line_sides(latex)
    if sides is None:
        return None
    exprs = []
    for side in sides:
        plain = latex_to_plain(side)
        expr = _to_expr(plain, imaginary, evaluate) if plain is not None else None
        if expr is None:
            return None
        exprs.append(expr)
    return exprs


def _top_terms(expr: sp.Expr) -> int:
    """Number of top-level additive terms of an UNEVALUATED expression (a product of sums counts as one term)."""
    return len(expr.args) if isinstance(expr, sp.Add) else 1


def _apply_op(side: sp.Expr, operator: str, operand: sp.Expr) -> sp.Expr:
    if operator == "+":
        return side + operand
    if operator == "-":
        return side - operand
    if operator == "*":
        return side * operand
    return side / operand


def _apply_op_unevaluated(side: sp.Expr, operator: str, operand: sp.Expr) -> sp.Expr:
    if operator == "+":
        return sp.Add(side, operand, evaluate=False)
    if operator == "-":
        return sp.Add(side, sp.Mul(-1, operand, evaluate=False), evaluate=False)
    if operator == "*":
        return sp.Mul(side, operand, evaluate=False)
    return sp.Mul(side, sp.Pow(operand, -1, evaluate=False), evaluate=False)


def expand_errors(prob: Dict[str, Any]) -> List[str]:
    """Return one error per step whose ``expand`` line is invalid, unparseable or not a real expansion.

    The source of step N is the previous line (step N-1's ``latex``; the given equation for step 1), with this
    step's valid ``op`` applied to each side when ``op`` is present. ``expand`` must be the same shape as ``latex``
    (one equation or one bare expression) and, side by side, equivalent to BOTH the source and the result, with more
    top-level terms than the source on at least one side (so it is a real expansion), and it must not be identical to
    the result. An unparseable line is rejected, never skipped. Complex numbers: keep ``i^{2}`` visible in
    ``expand`` and apply ``i^{2} = -1`` in ``latex``; equivalence is checked with ``i`` as the imaginary unit.
    """
    steps = prob.get("steps")
    if not isinstance(steps, list):
        return []
    pid = prob.get("id", "?")
    imaginary = _is_imaginary_problem(prob)
    errors: List[str] = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or "expand" not in step:
            continue
        label = f"[{pid}] Step {index + 1} expand"
        line = step["expand"]
        if not isinstance(line, str) or not line.strip():
            errors.append(f"{label} must be a non-empty LaTeX string.")
            continue
        if len(line) > MAX_EXPAND_LEN or _CONTROL_RE.search(line):
            errors.append(f"{label} rejected: longer than {MAX_EXPAND_LEN} characters or contains control characters.")
            continue
        expanded = _line_exprs(line, imaginary)
        expanded_raw = _line_exprs(line, imaginary, evaluate=False)
        result = _line_exprs(step.get("latex"), imaginary)
        if expanded is None or expanded_raw is None:
            errors.append(f"{label} rejected: the line cannot be read as one parseable equation or expression.")
            continue
        if result is None:
            errors.append(f"{label} rejected: this step's latex cannot be read, so the expansion cannot be checked.")
            continue
        previous_latex = steps[index - 1].get("latex") if index else given_equation(prob)
        source = _line_exprs(previous_latex, imaginary)
        source_raw = _line_exprs(previous_latex, imaginary, evaluate=False)
        if source is None or source_raw is None:
            where = "the previous step" if index else "the given equation (display / prompt)"
            errors.append(f"{label} rejected: {where} cannot be read as parseable math; omit expand on this step.")
            continue
        if "op" in step:
            parsed, _reason = parse_op(step["op"])
            operand = _to_expr(parsed[1], imaginary) if parsed else None
            operand_raw = _to_expr(parsed[1], imaginary, evaluate=False) if parsed else None
            if parsed is None or operand is None or operand_raw is None or parsed[0] in "*/" and operand == 0:
                errors.append(
                    f"{label} rejected: this step's op is invalid, so the source of the expansion is unknown."
                )
                continue
            source = [_apply_op(side, parsed[0], operand) for side in source]
            source_raw = [_apply_op_unevaluated(side, parsed[0], operand_raw) for side in source_raw]
        if not (len(expanded) == len(result) == len(source)):
            errors.append(
                f"{label} rejected: it must have the same shape (equation or expression) as latex and its source."
            )
            continue
        if not all(_equal(e, s) for e, s in zip(expanded, source)):
            errors.append(
                f"{label} does not match: it is not equivalent to the expression it expands (the previous line)."
            )
            continue
        if not all(_equal(e, r) for e, r in zip(expanded, result)):
            errors.append(f"{label} does not match: it is not equivalent to this step's result.")
            continue
        counts = [(_top_terms(e), _top_terms(s)) for e, s in zip(expanded_raw, source_raw)]
        if not (all(e >= s for e, s in counts) and any(e > s for e, s in counts)):
            errors.append(
                f"{label} rejected: it is not a real expansion (it needs more terms than the expression it expands)."
            )
            continue
        if re.sub(r"\s+", "", line) == re.sub(r"\s+", "", str(step.get("latex"))):
            errors.append(f"{label} rejected: it is identical to the result; expand is the step before simplifying.")
    return errors


def step_field_errors(prob: Dict[str, Any]) -> List[str]:
    """All ``op`` and ``group`` errors for one problem (empty when valid or when neither field is used)."""
    return [*op_errors(prob), *expand_errors(prob), *group_errors(prob)]
