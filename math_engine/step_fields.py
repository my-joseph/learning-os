"""Optional display fields on ``steps[]``: ``op`` (ghost operation), ``work`` (ordered ghost working lines) and ``group`` (heading).

The fields are independent of ``steps[].unit`` (bridge drills) and of the L2 real-step floor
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

``work`` gate
    An ordered list of 1-6 LaTeX lines of the same shape and value as the result. Known equations supply the source
    for each transformation, including whole-side operations, scaling, elimination, substitution and rearrangement.
    Written structure must distinguish each line from preceding working and the result. Padding and commutation alone
    are rejected. The detail gate requires visible intermediate forms for recognized shortcut-prone transformations.
    Show the full complex quotient as one fraction before splitting it into real and imaginary parts. The full fraction
    may be on the other side of the same equation. Show the written substitution before simplifying it, including
    when carrying an expression from one equality to the next.

``group`` gate
    A short English heading (1-40 characters, no ``$``, ``\\`` or control characters). If any step has ``group``
    every step has one, the groups are contiguous (A, B, A is invalid), and there are at least 2 groups.

``state`` gate (the "Current equations" box)
    An optional list of 1-4 equations (each at most ``MAX_WORK_LINE_LEN`` characters) allowed ONLY on the LAST
    step of a group. It is a display summary, not a step: it never counts toward the L2/G2 floor. The box lists
    every equation still in play and every value found so far, after that step. Rules:

    * Each line is side-wise equal (either orientation) to a given equation or to the ``latex`` of a step at or
      before the group's last step, never to a ``work`` line. A true but underived line is rejected.
    * Live equations: once a variable is solved (``var = number``) at or before that step, a state line may still
      mention it only if it is a live equation, that is some LATER step has a proven source (``_prove_step_source``,
      any equivalent proof) matching the line and the line is written like that source. Past use does not count, and
      a substituted form from a later step is not a given or an earlier result, so it is rejected. Otherwise the
      only line that may mention a solved variable is its ``var = value`` line.
    * Required lines: an equation that a step in the NEXT group uses and that exists at or before the box must be in
      the box ("line missing: equation used by step N"; "split the group" when the needed lines plus the found
      values exceed 4). An equation used further on is allowed but not required. The last group needs only the found
      values. An unreadable or unprovable later step contributes nothing (fail closed, never a crash).
    * Incomplete: every solved variable must appear as its ``var = value`` line (a variable with two solved values,
      such as the two roots of a quadratic, needs both lines). Conjugates use ``\\bar{z}`` and ``z`` as separate
      symbols, the same notation as ``work``.
    * Variables are checked as written (``x - x + y`` still uses ``x``; a value line is ``var = <expression free of var>``).
      ``x = a \\pm b`` counts as both roots, and a box may give the ``\\pm`` line or both separate roots.
      Group labels are compared trimmed, as in ``group_errors``.
    * No duplicates, no unparseable lines (rejected, never skipped), at most 4 lines (split the group otherwise).
"""

from __future__ import annotations

import ast
import itertools
import random
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import sympy as sp

from math_engine._parse import WHITELIST_CONSTANTS, WHITELIST_FUNCS, SafeParseError, _insert_implicit_mul, safe_parse

MAX_OP_LEN = 24
MAX_GROUP_LEN = 40
MAX_WORK_LINES = 6
MAX_WORK_LINE_LEN = 200
MAX_STATE_LINES = 4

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
    if "conjbar" in op.lower() or _CONTROL_RE.search(op) or _OP_FORBIDDEN_RE.search(op):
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
    if "conjbar" in side.lower():
        return None
    s = re.sub(
        r"\\(?:bar|overline)\s*\{\s*([A-Za-z])\s*\}",
        lambda match: match[0] if match[1] in "iI" else f" conjbar{match[1]} ",
        side,
    ).strip()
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


@lru_cache(maxsize=8192)
def _exact_equal(a: sp.Expr, b: sp.Expr) -> bool:
    if a == b:
        return not a.has(sp.nan, sp.zoo, sp.oo, -sp.oo)
    diff = a - b
    try:
        if sp.expand(sp.together(diff)) == 0:
            return True
        if not diff.atoms(sp.Function) and all(power.exp.is_Integer for power in diff.atoms(sp.Pow)):
            return False
        return sp.simplify(diff) == 0
    except Exception:  # noqa: BLE001
        pass
    return False


def _equal(a: sp.Expr, b: sp.Expr) -> bool:
    if _exact_equal(a, b):
        return True
    diff = a - b
    if diff.has(sp.conjugate) or any(str(symbol).startswith("conjbar") for symbol in diff.free_symbols):
        return False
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
    if spec.get("type") == "complex" or re.search(
        r"\\(?:bar|overline)\s*\{\s*[A-Za-z]\s*\}", str(prob.get("display") or "")
    ):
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
        previous_latex = _previous_latex(prob, index)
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
# work: ordered ghost working lines shown between the source line and the result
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


def _line_exprs(latex: Any, imaginary: bool, evaluate: bool = True) -> Optional[Tuple[sp.Expr, ...]]:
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
    return tuple(exprs)


def _apply_op(side: sp.Expr, operator: str, operand: sp.Expr) -> sp.Expr:
    if operator == "+":
        return side + operand
    if operator == "-":
        return side - operand
    if operator == "*":
        return side * operand
    return side / operand


MathLine = Tuple[sp.Expr, ...]


@dataclass(frozen=True)
class Equation:
    raw: str
    evaluated: MathLine
    written: MathLine


@dataclass(frozen=True)
class StepSource:
    kind: str
    source_eqs: Tuple[Equation, ...]
    factor: Optional[sp.Expr] = None
    sign: int = 1
    operand: Optional[sp.Expr] = None
    applied: Optional[MathLine] = None


def _previous_latex(prob: Dict[str, Any], index: int) -> Any:
    if index == 0:
        return given_equation(prob)
    previous = prob["steps"][index - 1]
    return previous.get("latex") if isinstance(previous, dict) else None


def _split_equations_from_display(display: str) -> List[str]:
    pieces = []
    depth = start = 0
    for part in re.finditer(r"\\q(?:quad|uad)\b|[(){}\[\],;]", display):
        token = part[0]
        if token in "({[":
            depth += 1
        elif token in ")}]":
            depth -= 1
        elif depth == 0:
            pieces.append(display[start : part.start()])
            start = part.end()
    pieces.append(display[start:])
    return pieces


@lru_cache(maxsize=4096)
def _read_line(latex: str, imaginary: bool) -> Optional[Equation]:
    evaluated = _line_exprs(latex, imaginary)
    written = _line_exprs(latex, imaginary, evaluate=False)
    if evaluated is None or written is None:
        return None
    return Equation(latex, evaluated, written)


def _known_equations(prob: Dict[str, Any], index: int, imaginary: bool) -> List[Equation]:
    def equations(lines):
        return [
            eq
            for line in lines
            if isinstance(line, str) and (eq := _read_line(line, imaginary)) is not None and len(eq.evaluated) == 2
        ]

    display_given = equations(_split_equations_from_display(str(prob.get("display") or "")))
    prompt_given = equations(
        piece
        for inline in _INLINE_MATH_RE.findall(str(prob.get("prompt") or ""))
        for piece in _split_equations_from_display(inline)
    )
    given: List[Equation] = list(display_given)
    for eq in prompt_given:
        if not any(_same_equation(eq.evaluated, existing.evaluated) for existing in given):
            given.append(eq)
    prior = equations(s.get("latex") for s in prob["steps"][:index] if isinstance(s, dict))
    return given + prior


def _same_sides(left: MathLine, right: MathLine) -> bool:
    return len(left) == len(right) and all(_exact_equal(a, b) for a, b in zip(left, right))


def _constant_ratio(result: sp.Expr, source: sp.Expr) -> Optional[sp.Expr]:
    if source == 0 or result == 0:
        return None
    if source.is_polynomial() and result.is_polynomial() and source.free_symbols != result.free_symbols:
        return None
    factor = sp.cancel(result / source)
    if factor.is_finite and factor.is_zero is False and not factor.free_symbols:
        return factor
    return None


def _definitions(known: List[Equation]) -> Dict[sp.Symbol, List[Tuple[sp.Expr, Equation]]]:
    defs: Dict[sp.Symbol, List[Tuple[sp.Expr, Equation]]] = {}
    for eq in known:
        if len(eq.evaluated) != 2:
            continue
        for var, expr in (eq.evaluated, eq.evaluated[::-1]):
            if var.is_Symbol and var not in expr.free_symbols:
                defs.setdefault(var, []).append((expr, eq))
    return defs


def _substitutions(result: MathLine, known: List[Equation]) -> Iterator[Tuple[Equation, Dict[sp.Symbol, Equation]]]:
    defs = _definitions(known)
    for eq in known:
        if len(eq.evaluated) != len(result):
            continue
        symbols = sorted(_symbols(eq.evaluated) & defs.keys(), key=str)
        if not symbols:
            continue
        # A single definition per variable, applied simultaneously. Bound the search
        # on long derivations with many interchangeable definitions.
        options = [
            [(var, None, None), *((var, expr, source) for expr, source in reversed(defs[var]) if source != eq)]
            for var in symbols
        ]
        for choices in itertools.islice(itertools.product(*options), 1, 256):
            replacements = {var: expr for var, expr, _ in choices if expr is not None}
            substituted = tuple(side.xreplace(replacements) for side in eq.evaluated)
            if _same_sides(substituted, result):
                yield eq, {var: source for var, _, source in choices if source is not None}


def _substitution_source(result: MathLine, known: List[Equation]) -> Optional[StepSource]:
    for formula, definitions in _substitutions(result, known):
        return StepSource("substitute_eq", (formula, *definitions.values()))
    return None


def _prove_step_source(
    step: Dict[str, Any], current: Equation, previous: Optional[Equation], known: List[Equation], imaginary: bool
) -> Optional[StepSource]:
    result = current.evaluated
    if "op" in step:
        parsed, _ = parse_op(step["op"])
        if parsed is None or previous is None or len(previous.evaluated) != 2:
            return None
        operator, text = parsed
        operand = _to_expr(text, imaginary)
        if operand is None or (operator in "*/" and operand == 0):
            return None
        applied = tuple(_apply_op(side, operator, operand) for side in previous.evaluated)
        if not _same_sides(applied, result):
            return None
        if operator in "*/":
            factor = operand if operator == "*" else 1 / operand
            return StepSource("op_scale", (previous,), factor=factor, operand=operand, applied=applied)
        return StepSource("op_addsub", (previous,), operand=operand, applied=applied)
    if previous is not None and _same_sides(previous.evaluated, result):
        return StepSource("same_eq", (previous,))
    if len(result) != 2:
        return _substitution_source(result, known)
    left, right = result
    # Recent equations first, with equivalent repeats excluded from elimination.
    ordered = list({eq.evaluated: eq for eq in known}.values())[::-1]
    if previous in ordered:
        ordered.remove(previous)
        ordered.insert(0, previous)
    for eq in ordered:
        lhs, rhs = eq.evaluated
        factor = _constant_ratio(left, lhs) if lhs != 0 else _constant_ratio(right, rhs)
        if factor is not None and _same_sides((factor * lhs, factor * rhs), result):
            return StepSource("scale_eq", (eq,), factor=factor)
    for first, second in itertools.combinations(ordered, 2):
        for e1, e2, sign in ((first, second, 1), (first, second, -1), (second, first, -1)):
            combined = tuple(a + sign * b for a, b in zip(e1.evaluated, e2.evaluated))
            if _same_sides(combined, result):
                return StepSource("combine_eqs", (e1, e2), sign=sign)
    if source := _substitution_source(result, ordered):
        return source
    residual = left - right
    if _exact_equal(residual, sp.S.Zero):
        return None
    solved = _solved(result)
    for eq in ordered:
        lhs, rhs = eq.evaluated
        if _exact_equal(lhs - rhs, residual) or _exact_equal(lhs - rhs, -residual):
            return StepSource("rearrange_eq", (eq,))
        # Isolating a variable may also divide the residual by a constant.
        if solved and eq == previous and _symbols(eq.evaluated) == {solved[0]}:
            if _constant_ratio(residual, lhs - rhs) is not None:
                return StepSource("rearrange_eq", (eq,))
    return None


def _symbols(line: MathLine) -> set[sp.Symbol]:
    return set().union(*(side.free_symbols for side in line))


def _terms(expr: sp.Expr) -> Tuple[sp.Expr, ...]:
    return expr.args if expr.is_Add else (expr,)


def _factors(expr: sp.Expr) -> Tuple[sp.Expr, ...]:
    if expr.is_Mul:
        return tuple(factor for arg in expr.args for factor in _factors(arg))
    return (expr,)


def _has_outer_imaginary_sign(expr: sp.Expr) -> bool:
    return (
        expr.is_Mul and len(expr.args) == 2 and expr.args[0] == -1 and expr.args[1].is_Mul and sp.I in expr.args[1].args
    )


def _written_key(expr: sp.Expr, *, preserve_imaginary_sign: bool = False) -> tuple:
    def key(arg: sp.Expr) -> tuple:
        return _written_key(arg, preserve_imaginary_sign=preserve_imaginary_sign)

    if expr.is_Add:
        return ("add", frozenset(Counter(map(key, expr.args)).items()))
    if expr.is_Mul:
        if preserve_imaginary_sign and _has_outer_imaginary_sign(expr):
            return ("negative_product", key(expr.args[1]))
        return ("mul", frozenset(Counter(map(key, _factors(expr))).items()))
    return (expr.func, tuple(map(key, expr.args))) if expr.args else (expr,)


def _line_key(eq: Equation, *, preserve_imaginary_sign: bool = False) -> tuple:
    return tuple(_written_key(side, preserve_imaginary_sign=preserve_imaginary_sign) for side in eq.written)


def _squash(text: str) -> str:
    def unwrap(side: str) -> str:
        side = re.sub(r"\\(?:left|right)\b|\s+", "", side)
        while side.startswith("(") and side.endswith(")"):
            depth = 0
            for index, char in enumerate(side):
                depth += (char == "(") - (char == ")")
                if depth == 0:
                    break
            if index != len(side) - 1:
                break
            side = side[1:-1]
        return side

    return "=".join(map(unwrap, text.split("=")))


def _syntax_tree(plain: str, imaginary: bool) -> ast.expr:
    return ast.parse(_insert_implicit_mul(_prepare_expr(plain, imaginary)), mode="eval").body


def _padding_counts(plain: str, imaginary: bool) -> Counter:
    # Inspect the operator tree before SymPy flattens multiplication: an
    # explicit unit factor and the numeral in a signed literal differ.
    tree = _syntax_tree(plain, imaginary)

    def literal(node, value):
        return isinstance(node, ast.Constant) and type(node.value) is int and node.value == value

    counts: Counter = Counter()
    for node in ast.walk(tree):
        if not isinstance(node, ast.BinOp):
            continue
        if isinstance(node.op, (ast.Add, ast.Sub)):
            for arg in (node.left, node.right):
                term = arg.operand if isinstance(arg, ast.UnaryOp) else arg
                counts["zero term"] += literal(term, 0)
        elif isinstance(node.op, ast.Mult):
            counts["unit factor"] += literal(node.left, 1) + literal(node.right, 1)
        elif isinstance(node.op, ast.Div):
            counts["unit divisor"] += literal(node.right, 1)
    return counts


def _line_padding(raw: str, imaginary: bool) -> Counter:
    return sum((_padding_counts(latex_to_plain(side), imaginary) for side in _line_sides(raw)), Counter())


def _cancelling_padding(side: sp.Expr, source_terms: set[sp.Expr]) -> bool:
    for node in sp.preorder_traversal(side):
        if not node.is_Add:
            continue
        terms = Counter(term.doit() for term in node.args)
        if any(
            term != 0 and -term in terms and term not in source_terms and -term not in source_terms for term in terms
        ):
            return True
    return False


def _work_error(step, current, previous, source, imaginary, label, *, legacy=False) -> Optional[str]:
    lines = step["work"]
    if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_WORK_LINES:
        return f"{label} must be a list of 1 to {MAX_WORK_LINES} LaTeX lines."
    bad = [i for i, line in enumerate(lines) if not isinstance(line, str) or not line.strip()]
    if bad:
        return f"{label} line {bad[0] + 1} must be a non-empty LaTeX string."
    too_long = [i for i, line in enumerate(lines) if len(line) > MAX_WORK_LINE_LEN or _CONTROL_RE.search(line)]
    if too_long:
        return f"{label} line {too_long[0] + 1} rejected: longer than {MAX_WORK_LINE_LEN} characters or has control characters."
    parsed = [_line_exprs(line, imaginary) for line in lines]
    unreadable = [i for i, exprs in enumerate(parsed) if exprs is None]
    if unreadable:
        return f"{label} line {unreadable[0] + 1} rejected: it cannot be read as one parseable equation or expression."
    if current is None:
        return f"{label} rejected: this step's latex cannot be read, so the working cannot be checked."
    if source is None:
        where = "the preceding line cannot be read; " if previous is None else ""
        return f"{label} rejected: {where}no proven source for this step (unproven derivation for Review)."
    for i, exprs in enumerate(parsed, 1):
        if len(exprs) != len(current.evaluated):
            return f"{label} line {i} rejected: it does not have the same shape as this step's latex."
        if not _same_sides(exprs, current.evaluated) or (
            source.applied is not None and not _same_sides(exprs, source.applied)
        ):
            return f"{label} line {i} does not match: it is not equivalent to the source and result."
    texts = [_squash(line) for line in lines]
    if any(a == b for a, b in zip(texts, texts[1:])) or (
        previous is not None
        and (source.kind == "same_eq" or source.applied is not None)
        and texts[0] == _squash(previous.raw)
    ):
        return f"{label} rejected: it repeats the line before it."
    if len(set(texts)) != len(texts):
        return f"{label} rejected: a line appears twice."
    if _squash(current.raw) in texts:
        return f"{label} rejected: a line is identical to the result (latex)."

    if legacy:
        return None

    source_sides = [side for eq in source.source_eqs for side in eq.written]
    source_padding = sum((_line_padding(eq.raw, imaginary) for eq in source.source_eqs), Counter())
    if source.operand is not None:
        parsed_op, _ = parse_op(step["op"])
        source_sides.append(_to_expr(parsed_op[1], imaginary, evaluate=False))
        source_padding.update(_padding_counts(parsed_op[1], imaginary))
    source_terms = {
        term.doit() for side in source_sides for node in sp.preorder_traversal(side) for term in _terms(node)
    }
    source_terms.update(term.doit() for side in source_sides for term in _expanded_terms(side))
    preserve_imaginary_sign = source.kind == "substitute_eq"
    result_key = _line_key(current, preserve_imaginary_sign=preserve_imaginary_sign)
    for i, line in enumerate(lines, 1):
        written = _read_line(line, imaginary)
        if written is None:
            return f"{label} line {i} rejected: it cannot be read as unevaluated working."
        if _line_key(written, preserve_imaginary_sign=preserve_imaginary_sign) == result_key:
            return f"{label} line {i} rejected: it only reorders the result."
        padding = _line_padding(line, imaginary)
        if padding - source_padding or any(_cancelling_padding(side, source_terms) for side in written.written):
            return f"{label} line {i} rejected: it introduces trivial arithmetic padding."
    return None


def _step_context(prob: Dict[str, Any], index: int, imaginary: bool):
    step = prob["steps"][index]
    raw = step.get("latex")
    preceding = _previous_latex(prob, index)
    if index == 0 and preceding is None and "op" not in step:
        display = prob.get("display")
        if isinstance(display, str) and "=" not in display:
            preceding = display
    current = _read_line(raw, imaginary) if isinstance(raw, str) else None
    previous = _read_line(preceding, imaginary) if isinstance(preceding, str) else None
    known = _known_equations(prob, index, imaginary)
    if current and len(current.evaluated) == 1:
        lines = [prob.get("display"), *(s.get("latex") for s in prob["steps"][:index] if isinstance(s, dict))]
        known.extend(
            eq
            for line in lines
            if isinstance(line, str) and (eq := _read_line(line, imaginary)) and len(eq.evaluated) == 1
        )
    source = _prove_step_source(step, current, previous, known, imaginary) if current else None
    return current, previous, known, source


def work_errors(prob: Dict[str, Any], *, legacy: bool = False) -> List[str]:
    """Check each working line against a proven source and the step result."""
    steps = prob.get("steps")
    if not isinstance(steps, list):
        return []
    imaginary = _is_imaginary_problem(prob)
    errors = []
    for index, step in enumerate(steps):
        if isinstance(step, dict) and "work" in step:
            current, previous, _, source = _step_context(prob, index, imaginary)
            label = f"[{prob.get('id', '?')}] Step {index + 1} work"
            if error := _work_error(step, current, previous, source, imaginary, label, legacy=legacy):
                errors.append(error)
    return errors


def step_field_errors(prob: Dict[str, Any], *, legacy_work: bool = False) -> List[str]:
    """Return all operation, working, group and state field errors for one problem."""
    return [*op_errors(prob), *work_errors(prob, legacy=legacy_work), *group_errors(prob), *state_errors(prob)]


def _group_last_steps(steps: List[Any]) -> set[int]:
    """Indexes of the last step of each group (empty when the problem is ungrouped or has no group labels).

    Labels are compared trimmed, like ``group_errors`` and the Studio renderer.
    """
    labels = [s.get("group") if isinstance(s, dict) else None for s in steps]
    if not all(isinstance(label, str) and label.strip() for label in labels):
        return set()
    labels = [label.strip() for label in labels]
    return {i for i, label in enumerate(labels) if i == len(labels) - 1 or labels[i + 1] != label}


def _pm_lines(raw: Any) -> Optional[List[str]]:
    """``x = a \\pm b`` stands for both roots: [raw] without a sign, two lines with one, None for more than one."""
    if not isinstance(raw, str):
        return None
    count = len(re.findall(r"\\pm(?![A-Za-z])", raw))
    if count == 0:
        return [raw]
    if count > 1:
        return None
    return [re.sub(r"\\pm(?![A-Za-z])", "+", raw), re.sub(r"\\pm(?![A-Za-z])", "-", raw)]


def _given_pieces(prob: Dict[str, Any]) -> List[str]:
    """Raw equation pieces of the givens (``display`` and the prompt's inline math), split like ``_known_equations``."""
    display_pieces = [x for x in _split_equations_from_display(str(prob.get("display") or "")) if "=" in x]
    prompt_pieces = [
        piece
        for inline in _INLINE_MATH_RE.findall(str(prob.get("prompt") or ""))
        for piece in _split_equations_from_display(inline)
        if "=" in piece
    ]
    seen = set(display_pieces)
    return display_pieces + [piece for piece in prompt_pieces if piece not in seen]


def _value_line(eq: Equation) -> Optional[Tuple[sp.Symbol, sp.Expr]]:
    """``var = <expression free of var>`` as written (so ``x = 5 + x - x`` is not a value line)."""
    return _solved(eq.written)


def _solved_values(prob: Dict[str, Any], upto: int, imaginary: bool) -> Dict[sp.Symbol, List[sp.Expr]]:
    found: Dict[sp.Symbol, List[sp.Expr]] = {}
    for step in prob["steps"][: upto + 1]:
        raw = step.get("latex") if isinstance(step, dict) else None
        for piece in _pm_lines(raw) or []:
            line = _read_line(piece, imaginary)
            solved = _solved(line.evaluated) if line else None
            if solved and not any(_exact_equal(solved[1], old) for old in found.get(solved[0], [])):
                found.setdefault(solved[0], []).append(solved[1])
    return found


def _same_equation(a: MathLine, b: MathLine) -> bool:
    return _same_sides(a, b) or _same_sides(a, b[::-1])


def _step_proofs(prob: Dict[str, Any], index: int, imaginary: bool, limit: int = 8) -> List[Tuple[Equation, ...]]:
    """Every distinct proven source set of step ``index`` (alternatives found by removing used equations).

    An unreadable or unprovable step returns ``[]`` (it contributes nothing, it never raises).
    """
    step = prob["steps"][index]
    raw = step.get("latex") if isinstance(step, dict) else None
    current = _read_line(raw, imaginary) if isinstance(raw, str) else None
    if current is None:
        return []
    preceding = _previous_latex(prob, index)
    previous = _read_line(preceding, imaginary) if isinstance(preceding, str) else None
    known = _known_equations(prob, index, imaginary)
    proofs: List[Tuple[Equation, ...]] = []
    seen: set = set()
    stack: List[Tuple[Equation, ...]] = [()]
    while stack and len(proofs) < limit:
        removed = stack.pop()
        key = frozenset(eq.evaluated for eq in removed)
        if key in seen:
            continue
        seen.add(key)
        gone = lambda eq: any(_same_equation(eq.evaluated, r.evaluated) for r in removed)  # noqa: E731
        prev = None if previous is not None and gone(previous) else previous
        try:
            source = _prove_step_source(step, current, prev, [k for k in known if not gone(k)], imaginary)
        except Exception:  # noqa: BLE001 - an unprovable step contributes nothing
            source = None
        if source is None:
            continue
        proofs.append(source.source_eqs)
        for eq in source.source_eqs:
            stack.append((*removed, eq))
    return proofs


def state_errors(prob: Dict[str, Any]) -> List[str]:
    """Check the optional ``steps[].state`` "Current equations" box (last step of a group only)."""
    steps = prob.get("steps")
    if not isinstance(steps, list):
        return []
    pid = prob.get("id", "?")
    last_steps = _group_last_steps(steps)
    imaginary = _is_imaginary_problem(prob)
    errors: List[str] = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or "state" not in step:
            continue
        label = f"[{pid}] Step {index + 1} state"
        lines = step["state"]
        if index not in last_steps:
            errors.append(f"{label} is only allowed on the last step of a group (and the problem needs groups).")
            continue
        if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_STATE_LINES:
            errors.append(f"{label} must be a list of 1-{MAX_STATE_LINES} equations; split the group if it needs more.")
            continue
        if any(
            not isinstance(x, str) or not x.strip() or len(x) > MAX_WORK_LINE_LEN or _CONTROL_RE.search(x)
            for x in lines
        ):
            errors.append(f"{label} lines must be non-empty strings of at most {MAX_WORK_LINE_LEN} characters.")
            continue
        # One entry per written line; a \\pm line expands to its two roots.
        groups = [[_read_line(piece, imaginary) for piece in (_pm_lines(x) or [""])] for x in lines]
        bad = [i + 1 for i, g in enumerate(groups) if any(eq is None or len(eq.evaluated) != 2 for eq in g)]
        if bad:
            errors.append(f"{label} line(s) {', '.join(map(str, bad))} must be single equations that can be parsed.")
            continue
        read = [(number, eq) for number, g in enumerate(groups, 1) for eq in g]
        sources = _known_equations(prob, index + 1, imaginary)
        for prior in steps[: index + 1]:
            raw = prior.get("latex") if isinstance(prior, dict) else None
            pieces = _pm_lines(raw) or []
            if len(pieces) == 2:
                sources += [eq for piece in pieces if (eq := _read_line(piece, imaginary)) is not None]
        for piece in _given_pieces(prob):
            expanded = _pm_lines(piece) or []
            if len(expanded) == 2:
                sources += [eq for line in expanded if (eq := _read_line(line, imaginary)) is not None]
        found = _solved_values(prob, index, imaginary)
        proofs_of: Dict[int, List[Tuple[Equation, ...]]] = {}

        def proofs(j: int) -> List[Tuple[Equation, ...]]:
            if j not in proofs_of:
                proofs_of[j] = _step_proofs(prob, j, imaginary)
            return proofs_of[j]

        later = lambda: [eq for j in range(index + 1, len(steps)) for proof in proofs(j) for eq in proof]  # noqa: E731
        problems: List[str] = []
        for number, eq in read:
            if not any(_same_equation(eq.evaluated, src.evaluated) for src in sources):
                problems.append(f"line {number} is not a given or an earlier step result")
        for x, (na, a_eq) in enumerate(read):
            for nb, b_eq in read[x + 1 :]:
                if na != nb and _same_equation(a_eq.evaluated, b_eq.evaluated):
                    problems.append(f"lines {na} and {nb} are duplicates")
        for number, eq in read:
            own = _value_line(eq)
            is_value_line = own is not None and any(
                own[0] == var and _exact_equal(own[1], value) for var, values in found.items() for value in values
            )
            stale = [str(v) for v in found if any(v in side.free_symbols for side in eq.written)]
            if stale and not is_value_line:
                # A live equation stays only while a later step still uses it (proven source, any equivalent proof).
                # The line must be written like the equation the later step uses (no hidden cancelling terms).
                key = _line_key(eq)
                if not any(
                    _same_equation(eq.evaluated, used.evaluated) and key in (_line_key(used), _line_key(used)[::-1])
                    for used in later()
                ):
                    problems.append(
                        f"line {number} uses solved variable {', '.join(stale)} and no later step uses this equation"
                    )
            elif not is_value_line and (own_eval := _solved(eq.evaluated)) and own_eval[0] in found:
                problems.append(f"line {number} is not written as `{own_eval[0]} = <value>`")
        for var, values in found.items():
            for value in values:
                if not any(
                    (own := _value_line(eq)) and own[0] == var and _exact_equal(own[1], value) for _, eq in read
                ):
                    problems.append(f"the found value of {var} is missing")
        # Completeness: an equation the NEXT group still needs from this point must be in the box.
        next_end = next((i for i in sorted(last_steps) if i > index), None)
        if next_end is not None:
            at_box = [src for src in sources]
            needed: List[Tuple[int, List[Equation]]] = []
            for j in range(index + 1, next_end + 1):
                best: Optional[List[Equation]] = None
                for proof in proofs(j):
                    missing = [
                        eq
                        for eq in proof
                        if any(_same_equation(eq.evaluated, src.evaluated) for src in at_box)
                        and not any(_same_equation(eq.evaluated, line.evaluated) for _, line in read)
                    ]
                    if best is None or len(missing) < len(best):
                        best = missing
                if best:
                    needed.append((j, best))
            distinct: List[Equation] = []
            for _, eqs in needed:
                distinct += [eq for eq in eqs if not any(_same_equation(eq.evaluated, d.evaluated) for d in distinct)]
            extra = " (split the group)" if len(lines) + len(distinct) > MAX_STATE_LINES else ""
            for j, _ in needed:
                problems.append(f"line missing: equation used by step {j + 1}{extra}")
        if problems:
            errors.append(f"{label} rejected: {'; '.join(dict.fromkeys(problems))}.")
    return errors


def _solved(line: MathLine) -> Optional[Tuple[sp.Symbol, sp.Expr]]:
    if len(line) == 2:
        for var, value in (line, line[::-1]):
            if var.is_Symbol and not value.free_symbols and value.is_finite is not False:
                return var, value
    return None


def _selects_candidate(raw: Any, var: sp.Symbol, value: sp.Expr, imaginary: bool) -> bool:
    if not isinstance(raw, str):
        return False
    if match := re.fullmatch(r"(.*?)\s*\\in\s*(?:\\left)?\\\{(.*?)(?:\\right)?\\\}", raw):
        pieces = [f"{match[1]} = {part}" for part in match[2].split(",")]
    else:
        pieces = re.split(r",|\\text\{\s*or\s*\}", raw)
        if len(pieces) > 1 and "=" in pieces[0]:
            left = pieces[0].split("=")[0]
            pieces = [f"{left} = {piece}" if "=" not in piece else piece for piece in pieces]
    if len(pieces) == 1 and r"\pm" not in raw:
        return False
    for piece in pieces:
        for sign in ("+", "-"):
            line = _sides_to_exprs(piece.replace(r"\pm", sign), imaginary)
            solved = _solved(line) if line else None
            if solved and solved[0] == var and _exact_equal(solved[1], value):
                return True
    return False


def _traceable_result(
    solved: Tuple[sp.Symbol, sp.Expr],
    previous: Optional[Equation],
    known: List[Equation],
    source: Optional[StepSource],
    work: List[Equation],
    preceding: Any,
    imaginary: bool,
    givens: Dict[str, Any],
    prior_lines: List[str],
) -> bool:
    var, value = solved
    if source and source.applied is not None:
        return True
    if previous is not None:
        prior_solved = _solved(previous.evaluated)
        if prior_solved and prior_solved[0] == var and _exact_equal(prior_solved[1], value):
            return True
        if work and _symbols(previous.evaluated) == {var} and source and previous in source.source_eqs:
            return True
        if len(previous.written) == 2:
            for lhs, rhs in (previous.written, previous.written[::-1]):
                if (
                    lhs.is_Pow
                    and rhs.is_Pow
                    and lhs.base == rhs.base
                    and lhs.base.is_positive
                    and lhs.base != 1
                    and lhs.exp == var
                    and not rhs.exp.free_symbols
                    and _exact_equal(rhs.exp, value)
                ):
                    return True
        if imaginary and len(previous.evaluated) == 2 and any(side.has(sp.I) for side in previous.evaluated):
            real_symbols = {symbol: sp.Dummy(real=True) for symbol in _symbols(previous.evaluated)}
            for part in (sp.re, sp.im):
                component = tuple(
                    part(side.xreplace(real_symbols)).xreplace(
                        {real: original for original, real in real_symbols.items()}
                    )
                    for side in previous.evaluated
                )
                component_solution = _solved(component)
                if component_solution and component_solution[0] == var and _exact_equal(component_solution[1], value):
                    return True
    if _selects_candidate(preceding, var, value, imaginary):
        return True
    if previous is not None and not _symbols(previous.evaluated):
        for equation in known:
            if _symbols(equation.evaluated) != {var}:
                continue
            checked = tuple(side.subs(var, value.doit()) for side in equation.evaluated)
            if (
                _same_sides(checked, previous.evaluated)
                and _exact_equal(*checked)
                and any(_selects_candidate(raw, var, value, imaginary) for raw in prior_lines)
            ):
                return True
    defs = _definitions(known)
    constants = {symbol: [expr for expr, _ in options if not expr.free_symbols] for symbol, options in defs.items()}
    if str(var).startswith("conjbar"):
        base = sp.Symbol(str(var).removeprefix("conjbar"))
        if any(_exact_equal(sp.conjugate(expr), value) for expr in constants.get(base, [])):
            return True
    for formula, _ in defs.get(var, []):
        if value.args and formula.free_symbols:
            numeric_givens = {
                symbol: sp.sympify(givens[str(symbol)])
                for symbol in formula.free_symbols
                if type(givens.get(str(symbol))) in (int, float)
            }
            if numeric_givens.keys() == formula.free_symbols and _exact_equal(formula.xreplace(numeric_givens), value):
                return True
        inputs = sorted(formula.free_symbols, key=str)
        for values in itertools.islice(itertools.product(*(constants.get(v, []) for v in inputs)), 256):
            if _exact_equal(formula.xreplace(dict(zip(inputs, values))), value):
                return True
    return False


def _factor_keys(expr: sp.Expr) -> Counter:
    keys = Counter(map(_written_key, _factors(expr)))
    negative = (sp.S.NegativeOne,)
    if keys.get(negative, 0):
        keys[negative] %= 2
    return +keys


def _written_scaling(written: sp.Expr, original: sp.Expr, factor: sp.Expr) -> bool:
    """Match a visible factor separately from the original term's factors."""
    original_factors = _factor_keys(original)
    written_factors = _factor_keys(written)
    if (sp.S.NegativeOne,) in original_factors or (sp.S.NegativeOne,) in written_factors:
        # Subtraction can place the sign outside a multiplied term.
        sign = (-1 if (sp.S.NegativeOne,) in original_factors else 1) * (
            -1 if (sp.S.NegativeOne,) in written_factors else 1
        )
        original_factors.pop((sp.S.NegativeOne,), None)
        written_factors.pop((sp.S.NegativeOne,), None)
    else:
        sign = 1
    if original_factors - written_factors:
        return False
    remaining = written_factors - original_factors
    if not remaining:
        return factor == sign and sign == -1
    # Inspect actual factors (including a reciprocal written by / or \frac).
    pending = remaining.copy()
    extra = []
    for term in _factors(written):
        key = _written_key(term)
        if pending[key] and term != -1:
            pending[key] -= 1
            extra.append(term)
    return _exact_equal(sign * sp.Mul(*(term.doit() for term in extra)), factor)


def _distributed(written: sp.Expr, original: sp.Expr, factor: sp.Expr) -> bool:
    if not written.is_Add or len(written.args) != len(original.args):
        return False
    remaining = list(written.args)
    for term in original.args:
        for index, candidate in enumerate(remaining):
            if _written_scaling(candidate, term, factor):
                remaining.pop(index)
                break
        else:
            return False
    return True


def _scaling_error(source: StepSource, current: Equation, work: List[Equation]) -> Optional[str]:
    original = source.source_eqs[0]
    factor = source.factor
    if factor is None or factor.free_symbols or factor == 1:
        return None
    multi = [i for i, side in enumerate(original.written) if side.is_Add]
    if not multi or all(_written_scaling(current.written[i], original.written[i], factor) for i in multi):
        return None

    # Without an operation ghost, show the whole-side multiplication/division
    # before showing the distributed factors.
    whole_seen = source.kind == "op_scale"
    for line in work:
        if whole_seen and all(_distributed(line.written[i], original.written[i], factor) for i in multi):
            return None
        if all(_written_scaling(a, b, factor) for a, b in zip(line.written, original.written)):
            whole_seen = True
    return "show whole-side scaling and explicit term-by-term distribution before simplifying."


def _expanded_terms(expr: sp.Expr, *, signs_only: bool = False) -> List[sp.Expr]:
    """Expand additive factors while preserving the individual products."""
    if expr.is_Add:
        return [term for arg in expr.args for term in _expanded_terms(arg, signs_only=signs_only)]
    factors = _factors(expr)
    if expr.is_Mul and (not signs_only or (len(factors) == 2 and -1 in factors)):
        return [
            sp.Mul(*product, evaluate=False)
            for product in itertools.islice(
                itertools.product(*(_expanded_terms(factor, signs_only=signs_only) for factor in factors)), 256
            )
        ]
    return [expr]


def _evaluated_terms(terms) -> Counter:
    return Counter(sp.expand(term.doit()) for term in terms)


def _signed_block(side: sp.Expr) -> bool:
    return any(
        _factors(term).count(-1) == 1 and any(factor.is_Add for factor in _factors(term)) for term in _terms(side)
    )


def _elimination_error(source: StepSource, current: Equation, work: List[Equation]) -> Optional[str]:
    first, second = source.source_eqs
    terms = [
        _evaluated_terms((*_terms(a), *(sp.Mul(source.sign, term, evaluate=False) for term in _terms(b))))
        for a, b in zip(first.written, second.written)
    ]
    vanished = (_symbols(first.evaluated) | _symbols(second.evaluated)) - _symbols(current.evaluated)

    def retains_terms(line: Equation) -> bool:
        return vanished <= _symbols(line.written) and all(
            _evaluated_terms(_expanded_terms(side, signs_only=True)) == expected
            for side, expected in zip(line.written, terms)
        )

    def has_signed_block(line: Equation) -> bool:
        return source.sign == -1 and any(_signed_block(side) for side in line.written)

    if retains_terms(current) and not has_signed_block(current):
        return None
    if not work or not retains_terms(work[0]):
        return "show the contributions of both source equations before cancelling or combining terms."
    if has_signed_block(work[0]) and not any(retains_terms(line) and not has_signed_block(line) for line in work[1:]):
        return "distribute the subtraction sign before cancelling or combining terms."
    return None


_I_SQUARED_RE = re.compile(r"i\s*\^\s*(?:\{\s*2\s*\}|2\b)")


def _unexpanded_products(side: sp.Expr) -> set[tuple]:
    return {
        _written_key(node)
        for node in sp.preorder_traversal(side)
        if node.is_Mul and any(arg.is_Add and (arg.free_symbols or arg.has(sp.I)) for arg in _factors(node))
    }


def _expansion_error(previous: Equation, current: Equation, work: List[Equation]) -> Optional[str]:
    if not any(_unexpanded_products(a) - _unexpanded_products(b) for a, b in zip(previous.written, current.written)):
        return None
    dummy = sp.Dummy("imaginary_unit")
    raw = [[sp.expand(term.xreplace({sp.I: dummy})) for term in _expanded_terms(side)] for side in previous.written]
    needs_square = any(
        power.base == dummy and power.exp.is_Integer and power.exp >= 2 and power.exp.is_even
        for terms in raw
        for term in terms
        for power in term.atoms(sp.Pow)
    )
    if needs_square:

        def shows_square(line: Equation) -> bool:
            return bool(_I_SQUARED_RE.search(line.raw)) and all(
                _exact_equal(side.xreplace({sp.I: dummy}), sp.Add(*terms)) for side, terms in zip(line.written, raw)
            )

        if shows_square(current):
            return None
        for index, line in enumerate(work):
            if not shows_square(line):
                continue
            # Keep the contributions from the square line visible while replacing
            # its powers of i. Compare term by term before any regrouping.
            replaced = [_evaluated_terms(_terms(side)) for side in line.written]
            for following in [*work[index + 1 :], current]:
                if not _I_SQUARED_RE.search(following.raw) and all(
                    _evaluated_terms(_terms(side)) == terms for side, terms in zip(following.written, replaced)
                ):
                    return None
        return "show the expansion with i squared and its replacement by negative one before grouping."
    distributed = [_evaluated_terms(_expanded_terms(side)) for side in previous.written]
    if all(_evaluated_terms(_terms(side)) == terms for side, terms in zip(current.written, distributed)):
        return None
    if any(
        all(_evaluated_terms(_terms(side)) == terms for side, terms in zip(line.written, distributed)) for line in work
    ):
        return None
    return "show the expanded terms before grouping or combining them."


def _drops_conjugate(current: Equation, known: List[Equation]) -> bool:
    if len(current.evaluated) != 2:
        return False
    for first, second in itertools.combinations(reversed(known), 2):
        replacements = {
            var: sp.Symbol(str(var).removeprefix("conjbar"))
            for var in _symbols(first.evaluated) | _symbols(second.evaluated)
            if str(var).startswith("conjbar")
        }
        if replacements:
            for a, b, sign in ((first, second, 1), (first, second, -1), (second, first, -1)):
                combined = tuple((x + sign * y).xreplace(replacements) for x, y in zip(a.evaluated, b.evaluated))
                if _same_sides(combined, current.evaluated):
                    return True
    return False


def _complex_parts(side: sp.Expr) -> set[str]:
    """Identify written real and imaginary terms, treating coefficient symbols as real."""
    parts = set()
    real_symbols = {symbol: sp.Dummy(real=True) for symbol in side.free_symbols}
    for term in _terms(side):
        value = sp.expand(term.doit().xreplace(real_symbols))
        if value.is_zero:
            continue
        if value.is_real:
            parts.add("real")
        elif term.has(sp.I) and value.is_imaginary:
            parts.add("imaginary")
        else:
            parts.add("mixed")
    return parts


@lru_cache(maxsize=4096)
def _is_complex_split(side: sp.Expr) -> bool:
    if not side.has(sp.I):
        return False
    # A unit factor around a split does not turn it back into a single fraction.
    if side.is_Mul:
        factors = [factor for factor in _factors(side) if factor.doit() not in (1, -1)]
        if len(factors) == 1:
            side = factors[0]
    return side.is_Add and _complex_parts(side) == {"real", "imaginary"}


def _is_full_complex_fraction(line: Equation, index: int) -> bool:
    # The SymPy tree flattens multiplication and division. Read the syntax
    # tree to distinguish a whole fraction from a product of separate factors.
    plain = latex_to_plain(_line_sides(line.raw)[index])
    if any(_padding_counts(plain, True).values()):
        return False
    node = _syntax_tree(plain, True)
    if isinstance(node, ast.UnaryOp):
        node = node.operand
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Div):
        return False
    numerator = _to_expr(ast.unparse(node.left), True, evaluate=False)
    denominator = _to_expr(ast.unparse(node.right), True, evaluate=False)
    return (
        numerator is not None
        and denominator is not None
        and numerator.has(sp.I)
        and _complex_parts(denominator) == {"real"}
        and denominator.doit() not in (1, -1)
        and not any(
            _is_complex_split(node) and _exact_equal(node.doit(), line.evaluated[index])
            for node in sp.preorder_traversal(numerator)
        )
    )


def _quotient_lines(raw: Any, imaginary: bool) -> List[Equation]:
    if not isinstance(raw, str):
        return []
    wrapped = re.fullmatch(r"\\begin\{(aligned|gathered)\}(.*?)\\end\{\1\}", raw.strip(), re.DOTALL)
    if wrapped:
        rows = [row.replace("&", "").strip() for row in wrapped[2].split(r"\\")]
    else:
        rows = [raw]
    return [line for row in rows if (line := _read_line(row, imaginary)) is not None]


def _quotient_split_error(
    current: Equation, previous_rows: List[Equation], origins: List[Equation], work: List[Equation]
) -> Optional[str]:
    for position, side in enumerate(current.written):
        if not _is_complex_split(side):
            continue
        origin = next(
            (
                line
                for line in reversed(origins)
                if len(line.written) == len(current.written)
                and (
                    any(factor.is_Pow and factor.exp == -1 for factor in _factors(line.written[position]))
                    or _is_complex_split(line.written[position])
                )
                and _same_sides(line.evaluated, current.evaluated)
            ),
            None,
        )
        if origin is None or _is_complex_split(origin.written[position]):
            continue
        if (
            len(current.written) == 2
            and _exact_equal(*current.evaluated)
            and _is_full_complex_fraction(current, 1 - position)
        ):
            continue
        before_split = itertools.takewhile(lambda line: not _is_complex_split(line.written[position]), work)
        if any(
            _same_sides(line.evaluated, current.evaluated) and _is_full_complex_fraction(line, position)
            for line in itertools.chain(previous_rows, before_split)
        ):
            continue
        return "show the full complex quotient as one equivalent fraction before splitting its parts."
    return None


def _written_substitution(expr: sp.Expr, replacements: Dict[sp.Symbol, sp.Expr]) -> sp.Expr:
    if not expr.args:
        return replacements.get(expr, expr)
    if expr.free_symbols.isdisjoint(replacements):
        return expr
    args = [_written_substitution(arg, replacements) for arg in expr.args]
    if expr.is_Add:
        args = [term for arg in args for term in _terms(arg)]
    elif expr.is_Mul and not _has_outer_imaginary_sign(expr):
        args = [factor for arg in args for factor in _factors(arg)]
    return expr.func(*args, evaluate=False)


def _substitution_error(
    current: Equation,
    previous: Optional[Equation],
    known: List[Equation],
    prior: set[Equation],
    source: Optional[StepSource],
    work: List[Equation],
) -> Optional[str]:
    if not prior or (previous and _same_sides(previous.evaluated, current.evaluated)):
        return None
    if source and source.kind != "substitute_eq":
        return None

    def substitution_key(side: sp.Expr) -> tuple:
        # Keep subtraction distinct from adding an imaginary term with an explicit negative coefficient.
        return _written_key(side, preserve_imaginary_sign=True)

    visible = _line_key(work[0] if work else current, preserve_imaginary_sign=True)
    chain_sides = set()
    if len(current.written) == 2 and _exact_equal(*current.evaluated):
        chain_sides.update(visible)
        if previous:
            chain_sides.update(_line_key(previous, preserve_imaginary_sign=True))
    needs_work = False
    for formula, definitions in _substitutions(current.evaluated, known):
        if not any(
            eq in prior and any(side.args and var in side.free_symbols for side in formula.evaluated)
            for var, eq in definitions.items()
        ):
            continue
        needs_work = True
        replacements = {
            var: eq.written[1] if eq.evaluated[0] == var else eq.written[0] for var, eq in definitions.items()
        }
        expected = tuple(substitution_key(_written_substitution(side, replacements)) for side in formula.written)
        if expected == visible or chain_sides.issuperset(expected):
            return None
    if needs_work:
        return "show the substituted expression on its own line before simplifying."
    return None


def step_detail_errors(prob: Dict[str, Any]) -> List[str]:
    """Check visible derivations, including a full complex fraction before splitting and an explicit substitution."""
    steps = prob.get("steps")
    if not isinstance(steps, list):
        return []
    imaginary = _is_imaginary_problem(prob)
    errors = []
    prior = set()
    quotient_history = []
    previous_rows = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            previous_rows = []
            continue
        label = f"[{prob.get('variantId') or prob.get('id', '?')}] Step {index + 1}"
        current, previous, known, source = _step_context(prob, index, imaginary)
        work = []
        if "work" in step:
            if error := _work_error(step, current, previous, source, imaginary, f"{label} work"):
                errors.append(error)
            else:
                work = [_read_line(line, imaginary) for line in step["work"]]
        if imaginary:
            if not index and previous:
                previous_rows = [previous]
                quotient_history.append(previous)
            rows = [current] if current else _quotient_lines(step.get("latex"), imaginary)
            for row in rows:
                if error := _quotient_split_error(row, previous_rows, [*known, *quotient_history], work):
                    errors.append(f"{label} must {error}")
                quotient_history.append(row)
            previous_rows = rows
        if current is None:
            continue
        solved = _solved(current.written) or _solved(current.evaluated)
        if solved and not _traceable_result(
            solved,
            previous,
            known,
            source,
            work,
            _previous_latex(prob, index),
            imaginary,
            prob.get("givens") if isinstance(prob.get("givens"), dict) else {},
            [prior.get("latex") for prior in steps[:index] if isinstance(prior, dict)],
        ):
            errors.append(f"{label} is missing a derivation for the single-variable result.")
        if error := _substitution_error(current, previous, known, prior, source, work):
            errors.append(f"{label} must {error}")
        prior.add(current)
        if source is None:
            if _drops_conjugate(current, known):
                errors.append(f"{label} replaces a conjugate with its unconjugated variable.")
            continue
        error = None
        if source.kind in ("scale_eq", "op_scale"):
            error = _scaling_error(source, current, work)
        elif source.kind == "combine_eqs":
            error = _elimination_error(source, current, work)
        elif source.kind == "same_eq":
            error = _expansion_error(source.source_eqs[0], current, work)
        if error:
            errors.append(f"{label} must {error}")
    return errors
