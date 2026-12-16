"""Central Quality Gate Configuration and Verification Logic.

All thresholds and structural rules for G1-G4 are defined in `QUALITY_RULES`
(and `INITIAL_PROPOSAL_RULES` for pre-calibration audit comparison).
Adjusting thresholds in `QUALITY_RULES` requires no changes to gate logic.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import tempfile
from collections import Counter
from typing import Any, Callable

from code_engine.answer_check import check_answer as code_check_answer
from math_engine.answer_check import check_answer as math_check_answer


def _dispatch_check_answer(spec: dict[str, Any], raw_val: str, is_code: bool = False) -> dict[str, Any]:
    spec_type = spec.get("type", "")
    if is_code or spec_type in {"sequence", "line_fix", "text", "choice", "code_output"}:
        return code_check_answer(spec, raw_val)
    return math_check_answer(spec, raw_val)


class QualityError(Exception):
    """Raised when a problem or drill set fails a Quality Gate (G1-G4).

    Kept separate from `VerificationError` (which checks mathematical/code
    answer correctness). The message always specifies:
      - Gate ID (G1, G2, G3, G4)
      - Problem ID (e.g. Q01, or SET)
      - Specific reason for failure
    """

    def __init__(
        self,
        gate: str,
        problem_id: str | None = None,
        reason: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        if reason is None and problem_id is not None:
            reason = problem_id
            problem_id = "SET"
        self.gate = gate
        self.problem_id = problem_id or "SET"
        self.reason = reason or ""
        self.details = details or {}
        super().__init__(f"[{self.gate}] ข้อ {self.problem_id}: {self.reason}")


# ---------------------------------------------------------------------------
# Central Quality Gate Rules Configuration
# ---------------------------------------------------------------------------

# Initial proposal from specification (used in G5 audit comparison before calibration)
INITIAL_PROPOSAL_RULES: dict[str, Any] = {
    "GENERATION": {
        "max_retries": 12,
    },
    "G1": {
        "allowed_archetypes": {
            "code-tracing": {
                "requires_executable_snippet": True,
                "disallowed_languages": {"plain text", "plaintext", "text", "markdown", "ascii"},
                "description": "Must have executable JS codeSnippet whose actual stdout matches answerSpec.",
            },
            "problem-solving": {
                "requires_executable_snippet": False,
                "required_any_fields": [("starterCode", "solutionCode"), ("answerSpec",)],
                "description": "Code implementation with test suite or math problem-solving.",
            },
            "debugging": {
                "requires_executable_snippet": False,
                "required_any_fields": [
                    ("starterCode", "solutionCode"),
                    ("codeSnippet", "flaw"),
                    ("codeSnippet", "correctLine"),
                ],
                "description": "Buggy code or flawed derivation that requires identifying/fixing a defect.",
            },
            "refactoring": {
                "requires_executable_snippet": False,
                "required_any_fields": [("starterCode", "solutionCode")],
                "description": "Legacy code restructuring while preserving behavior and adding features.",
            },
            "project-based": {
                "requires_executable_snippet": False,
                "required_any_fields": [("starterCode", "solutionCode", "visibleTests", "hiddenTests")],
                "description": "Multi-method class/subsystem implementation with visible and hidden tests.",
            },
            "recall": {
                "requires_executable_snippet": False,
                "forbid_code_tracing_label": True,
                "description": "Pure conceptual or protocol recall without executable code tracing.",
            },
            "concept": {
                "requires_executable_snippet": False,
                "forbid_code_tracing_label": True,
                "description": "Conceptual understanding question without executable code tracing.",
            },
        },
        "tracing_code_types": {"predict-output", "code-tracing"},
        "node_timeout_sec": 5,
    },
    "G2": {
        "levels": {
            1: {
                "min_steps": 1,
                "max_steps": 2,
                "require_trap_or_flaw": False,
                "min_concepts": 1,
            },
            2: {
                "min_steps": 2,
                "max_steps": 4,
                "require_trap_or_flaw": False,
                "min_concepts": 1,
            },
            3: {
                "min_steps": 1,
                "max_steps": 6,
                "require_trap_or_flaw": True,
                "allowed_l3_categories": {
                    "Trap & Edge Case",
                    "State Management & Concurrency",
                    "Refactoring & Clean Architecture",
                    "Core Skill",
                },
                "allowed_l3_archetypes": {"debugging", "refactoring", "code-tracing"},
                "min_concepts": 1,
            },
            4: {
                "min_steps": 2,
                "max_steps": 8,
                "require_trap_or_flaw": False,
                "min_concepts": 2,
                "allow_constraint_alternative": True,
            },
            5: {
                "min_steps": 3,
                "max_steps": 50,
                "require_trap_or_flaw": False,
                "min_concepts": 1,
                "allow_constraint_alternative": True,
            },
        },
    },
    "G3": {
        "default_form": "direct",
        "max_same_fingerprint_per_set": 1,
        "allow_form_pool_relaxation": True,
        "warn_single_form_template": True,
        "single_form_warning_msg": "template นี้ผลิตได้โครงเดียว",
    },
    "G4": {
        "require_trap_value_when_trap_tag_present": True,
        "choice_min_options": 2,
        "choice_min_provenance_distractors": 2,
    },
    "G6": {
        "disallowed_patterns": ["+ -", "- -", "+-", "--", "^1", "x^0", "*1", "1x"],
    },
}

# Calibrated rules after G5 Audit of existing Math & PRG drills:
# Existing Math Level 1 templates consistently write 3 pedagogical steps
# (Formula -> Substitution -> Evaluation), while Code katas write 2-3 steps.
QUALITY_RULES: dict[str, Any] = {
    "GENERATION": {
        "max_retries": 12,
    },
    "G1": {
        "allowed_archetypes": {
            "code-tracing": {
                "requires_executable_snippet": True,
                "disallowed_languages": {"plain text", "plaintext", "text", "markdown", "ascii"},
                "description": "Must have executable JS codeSnippet whose actual stdout matches answerSpec.",
            },
            "problem-solving": {
                "requires_executable_snippet": False,
                "required_any_fields": [("starterCode", "solutionCode"), ("answerSpec",)],
                "description": "Code implementation with test suite or math problem-solving.",
            },
            "debugging": {
                "requires_executable_snippet": False,
                "required_any_fields": [
                    ("starterCode", "solutionCode"),
                    ("codeSnippet", "flaw"),
                    ("codeSnippet", "correctLine"),
                ],
                "description": "Buggy code or flawed derivation that requires identifying/fixing a defect.",
            },
            "refactoring": {
                "requires_executable_snippet": False,
                "required_any_fields": [("starterCode", "solutionCode")],
                "description": "Legacy code restructuring while preserving behavior and adding features.",
            },
            "project-based": {
                "requires_executable_snippet": False,
                "required_any_fields": [("starterCode", "solutionCode", "visibleTests", "hiddenTests")],
                "description": "Multi-method class/subsystem implementation with visible and hidden tests.",
            },
            "recall": {
                "requires_executable_snippet": False,
                "forbid_code_tracing_label": True,
                "description": "Pure conceptual or protocol recall without executable code tracing.",
            },
            "concept": {
                "requires_executable_snippet": False,
                "forbid_code_tracing_label": True,
                "description": "Conceptual understanding question without executable code tracing.",
            },
        },
        "tracing_code_types": {"predict-output", "code-tracing"},
        "node_timeout_sec": 5,
    },
    "G2": {
        "levels": {
            1: {
                # Calibrated from (1, 2) -> (1, 10) to support granular line-by-line step derivations
                "min_steps": 1,
                "max_steps": 10,
                "require_trap_or_flaw": False,
                "min_concepts": 1,
            },
            2: {
                "min_steps": 2,
                "max_steps": 15,
                "require_trap_or_flaw": False,
                "min_concepts": 1,
            },
            3: {
                "min_steps": 2,
                "max_steps": 20,
                "require_trap_or_flaw": True,
                "allowed_l3_categories": {
                    "Trap & Edge Case",
                    "State Management & Concurrency",
                    "Refactoring & Clean Architecture",
                    "Core Skill",
                },
                "allowed_l3_archetypes": {"debugging", "refactoring", "code-tracing"},
                "min_concepts": 1,
            },
            4: {
                "min_steps": 2,
                "max_steps": 25,
                "require_trap_or_flaw": False,
                "min_concepts": 2,
                "allow_constraint_alternative": True,
            },
            5: {
                "min_steps": 3,
                "max_steps": 50,
                "require_trap_or_flaw": False,
                "min_concepts": 1,
                "allow_constraint_alternative": True,
            },
        },
    },
    "G3": {
        "default_form": "direct",
        "max_same_fingerprint_per_set": 1,
        "allow_form_pool_relaxation": True,
        "warn_single_form_template": True,
        "single_form_warning_msg": "template นี้ผลิตได้โครงเดียว",
    },
    "G4": {
        "require_trap_value_when_trap_tag_present": True,
        "choice_min_options": 2,
        "choice_min_provenance_distractors": 2,
    },
    "G6": {
        "disallowed_patterns": ["+ -", "- -", "+-", "--", "^1", "x^0", "*1", "1x"],
    },
}


# ---------------------------------------------------------------------------
# Gate G1: Type-Content Alignment
# ---------------------------------------------------------------------------


def _has_executable_js_code(snippet: str) -> bool:
    """Return True if snippet has non-comment, non-empty executable JS code."""
    if not snippet or not snippet.strip():
        return False
    lines = []
    in_block_comment = False
    for raw_line in snippet.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if in_block_comment:
            if "*/" in line:
                in_block_comment = False
                line = line.split("*/", 1)[1].strip()
            else:
                continue
        if line.startswith("/*"):
            if "*/" in line:
                line = line.split("*/", 1)[1].strip()
            else:
                in_block_comment = True
                continue
        if line.startswith("//"):
            continue
        if line:
            lines.append(line)
    if not lines:
        return False
    joined = "\n".join(lines)
    # Reject ASCII-art diagrams like "Client --- [ Packet 1 ] ---> Server"
    if re.search(r"---+\s*\[.*\]\s*--->", joined):
        return False
    return True


def _run_js_snippet(snippet: str, timeout_sec: int = 5) -> tuple[bool, str, str]:
    """Check syntax and execute JS snippet with Node.js, returning (ok, stdout, err)."""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(snippet)
        tmp_path = f.name

    try:
        chk = subprocess.run(
            ["node", "--check", tmp_path],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        if chk.returncode != 0:
            return False, "", f"JS SyntaxError: {chk.stderr.strip()}"

        res = subprocess.run(
            ["node", tmp_path],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        if res.returncode != 0:
            return False, "", f"JS Runtime error: {res.stderr.strip()}"
        return True, res.stdout.strip(), ""
    except subprocess.TimeoutExpired:
        return False, "", f"JS execution timed out after {timeout_sec}s"
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


HINT_FIELDS = ("inputHint", "checkpointHint", "placeholder")
_SCRIPT_GROUP_RE = re.compile(r"[\^_]\{[^{}]*\}")  # a braced exponent or subscript: x^{-1}, a_{i,2}
MATH_TYPED_ANSWER_TYPES = {"number", "complex", "expression", "solution_set", "interval", "tuple", "vector", "text"}
_GENERIC_MATH_HINT_RE = re.compile(
    r"^(?:enter\s+(?:the\s+)?(?:result|answer|value)|type\s+(?:your\s+)?answer|enter\s+your\s+answer|provide\s+your\s+answer)\s*(?:[.!…]|)$",
    re.IGNORECASE,
)
_FORMAT_EXAMPLE_RE = re.compile(r"(?:e\.g\.?|for\s+example|such\s+as|example\s*:|like\s*:)\s*(.+)", re.I)
_ORDERING_RE = re.compile(r"\b(?:rank|order|sort|arrange|list)\b", re.I)
_SCALAR_CUE_RE = re.compile(
    r"\b(?:a\s+single|one\s+(?:value|number|integer)|single\s+(?:value|number|integer|degree)|find\s+the\s+degree)\b",
    re.I,
)
_NUMBER_TOKEN_RE = re.compile(r"(?<![A-Za-z])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:\s*/\s*[-+]?\d+(?:\.\d+)?|[eE][-+]?\d+)?")
_FACTORED_PRODUCT_RE = re.compile(r"\([^()]*[A-Za-z][^()]*\)\s*(?:\*|\\cdot|)\s*\([^()]*[A-Za-z][^()]*\)")
_SCIENTIFIC_ANSWER_RE = re.compile(r"(?:\\times\s*10\^|\*\s*10\^|[eE]\+)")


def _math_problem(prob: dict[str, Any]) -> bool:
    spec = prob.get("answerSpec") or {}
    return (
        not any(
            prob.get(field) for field in ("codeType", "codeSnippet", "workspaceFile", "starterCode", "solutionCode")
        )
        and spec.get("type") in MATH_TYPED_ANSWER_TYPES
    )


def _math_secret_strings(prob: dict[str, Any]) -> list[str]:
    spec = prob.get("answerSpec") or {}
    values: list[Any] = []
    for key in ("value", "values", "components", "accepted"):
        val = spec.get(key)
        values.extend(val if isinstance(val, (list, tuple)) else [val])
    values.extend(prob.get(key) for key in ("answerPlain", "answerDisplay", "trapValue"))
    out: list[str] = []
    for value in values:
        if value is not None and str(value).strip():
            out.append(str(value).strip().lower())
    return list(dict.fromkeys(out))


def _math_number_tokens(text: str) -> set[str]:
    return {re.sub(r"\s+", "", match.group(0)).lower() for match in _NUMBER_TOKEN_RE.finditer(text)}


def _example_segments(text: str) -> list[str]:
    segments = [text]
    for match in _FORMAT_EXAMPLE_RE.finditer(text):
        segments.append(match.group(1).split(";")[0].strip())
    return list(dict.fromkeys(s for s in segments if s))


def _polynomial_shape(text: str) -> tuple[tuple[tuple[str, ...], tuple[tuple[str, int], ...], str], ...] | None:
    cleaned = re.sub(
        r"\\[(),{}]|[${}]", "", text.replace("−", "-").replace("**", "^").replace("*", "").replace(" ", "")
    )
    if not re.search(r"[A-Za-z]", cleaned) or "=" in cleaned or "/" in cleaned:
        return None
    terms = re.split(r"(?=[+-])", cleaned.lstrip("+"))
    parsed = []
    for term in terms:
        if not term:
            continue
        sign = "-" if term.startswith("-") else "+"
        body = term[1:] if term[:1] in "+-" else term
        vars_found = re.findall(r"([A-Za-z])(?:\^\{?(-?\d+)\}?)?", body)
        if not vars_found:
            continue
        exponents = tuple(sorted((var.lower(), int(exp or "1")) for var, exp in vars_found))
        # Coefficients are deliberately omitted: a format example with the same
        # variable/exponent/term/sign skeleton still gives away the polynomial's
        # structural answer even when every coefficient is changed.
        parsed.append((tuple(sorted(v for v, _ in exponents)), exponents, sign))
    return tuple(parsed) if parsed else None


def _scalar_number_tokens(value: Any) -> set[str]:
    """Return numeric tokens that are independently answer-bearing scalars."""
    if value is None:
        return set()
    text = str(value).strip()
    return _math_number_tokens(text) if re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text) else set()


def math_placeholder_prompt_errors(prob: dict[str, Any]) -> list[str]:
    """Return non-spoiling placeholder and answer-form errors for a typed Math item."""
    if not _math_problem(prob):
        return []
    pid = str(prob.get("id") or prob.get("variantId") or "?")
    spec = prob.get("answerSpec") or {}
    stype = str(spec.get("type") or "")
    hint = str(prob.get("inputHint") or prob.get("placeholder") or "").strip()
    errors: list[str] = []
    if not hint:
        errors.append(f"[{pid}] Math typed items require a non-empty inputHint or placeholder.")
    elif _GENERIC_MATH_HINT_RE.fullmatch(hint):
        errors.append(f"[{pid}] Math inputHint is generic boilerplate; provide a non-spoiling format example.")
    elif not _FORMAT_EXAMPLE_RE.search(hint):
        errors.append(f"[{pid}] Math inputHint must include a concrete format example (e.g. ... / For example: ...).")

    secrets = _math_secret_strings(prob)
    for field in ("inputHint", "placeholder"):
        value = prob.get(field)
        if not isinstance(value, str) or not value.strip():
            continue
        if any(hint_has_token(value, secret) for secret in secrets):
            errors.append(f"[{pid}] {field} leaks a canonical, accepted, or trap answer.")
        for segment in (s.lstrip(": ") for s in _example_segments(value)[1:]):
            if any(hint_has_token(segment, secret) for secret in secrets):
                errors.append(f"[{pid}] {field} example leaks a canonical, accepted, or trap answer.")
                break
            numeric_leaks = _scalar_number_tokens(spec.get("value")) | _scalar_number_tokens(prob.get("trapValue"))
            if _math_number_tokens(segment) & numeric_leaks:
                errors.append(f"[{pid}] {field} example leaks an answer-derived number (including one-digit values).")
                break
            answer_shape = _polynomial_shape(next((s for s in secrets if _polynomial_shape(s)), ""))
            candidate_shape = _polynomial_shape(segment)
            if answer_shape and candidate_shape:
                if candidate_shape == answer_shape:
                    errors.append(
                        f"[{pid}] {field} example exposes the answer polynomial's variables, exponents, term count, or signs."
                    )
                    break
            answer_text = next((s for s in secrets if _polynomial_shape(s)), "")
            if _FACTORED_PRODUCT_RE.search(answer_text) and _FACTORED_PRODUCT_RE.search(segment):
                answer_factors = re.findall(r"\(([^()]*)\)", answer_text)
                candidate_factors = re.findall(r"\(([^()]*)\)", segment)
                if len(answer_factors) >= 2 and len(candidate_factors) >= 2:
                    answer_signature = tuple(
                        (tuple(sorted(re.findall(r"[A-Za-z]", f))), "-" in f) for f in answer_factors[:2]
                    )
                    candidate_signature = tuple(
                        (tuple(sorted(re.findall(r"[A-Za-z]", f))), "-" in f) for f in candidate_factors[:2]
                    )
                    if answer_signature == candidate_signature:
                        errors.append(f"[{pid}] {field} example exposes the answer's factored binomial structure.")
                        break

    prompt = str(prob.get("prompt") or "")
    if (
        _ORDERING_RE.search(prompt)
        and stype in {"number", "complex", "expression", "text"}
        and not _SCALAR_CUE_RE.search(prompt)
    ):
        errors.append(
            f"[{pid}] Ordering/list wording is ambiguous for scalar answerSpec.type={stype}; state the single output form explicitly."
        )
    if re.search(r"\b(?:give|write|enter)\s+(?:a\s+)?fraction\b", prompt, re.I) and re.search(r"decimal", prompt, re.I):
        errors.append(f"[{pid}] Prompt contradicts fraction and decimal answer-form cues.")
    canonical_answer = " ".join(secrets)
    if _SCIENTIFIC_ANSWER_RE.search(canonical_answer) and not re.search(r"scientific\s+notation|10\^", prompt, re.I):
        errors.append(f"[{pid}] Prompt must explicitly request scientific notation for a scientific-notation answer.")
    if _FACTORED_PRODUCT_RE.search(canonical_answer) and not re.search(r"\bfactor(?:ed|ing)?\b", prompt, re.I):
        errors.append(f"[{pid}] Prompt must explicitly request factored form for a factored-product answer.")
    required_cues = {
        "complex": r"\b(?:a\s*\+\s*bi|complex|imaginary|rectangular)\b",
        "interval": r"\b(?:interval|union|set[- ]builder)\b|[\[\(].*[,;].*[\]\)]",
        "solution_set": r"\b(?:solution\s+set|set\s+of\s+solutions|roots?)\b",
    }
    cue = required_cues.get(stype)
    if cue and not re.search(cue, prompt, re.I):
        errors.append(f"[{pid}] Prompt must explicitly state the required {stype} answer form.")
    return list(dict.fromkeys(errors))


def answer_targets(prob: dict[str, Any]) -> list[tuple[str, str]]:
    """(kind, text) answer strings a hint must not contain; shared by both G1 hint checks.

    A choice answer is its correct option's own text; its letter or id is never a target (an article in prose is not a
    leak). Every other type uses `answerSpec.value`, `answerPlain`, `answerDisplay` and each `answerSpec.accepted`."""
    spec = prob.get("answerSpec") or {}
    out: list[tuple[str, str]] = []
    if spec.get("type") == "choice":
        correct = str(spec.get("correct") or prob.get("answerPlain") or "").strip()
        opt = next(
            (o for o in spec.get("options") or [] if isinstance(o, dict) and str(o.get("id", "")).strip() == correct),
            None,
        )
        for key in ("latex", "display", "label", "text", "value"):
            if opt and isinstance(opt.get(key), str):
                out.append(("correct option text", opt[key].strip()))
        return [(k, t) for k, t in out if t]
    for kind, val in (
        ("answerSpec.value", spec.get("value")),
        ("answerPlain", prob.get("answerPlain")),
        ("answerDisplay", prob.get("answerDisplay")),
    ):
        if val is not None:
            out.append((kind, str(val).strip()))
    accepted = spec.get("accepted")
    if isinstance(accepted, (list, tuple)):
        out += [("answerSpec.accepted", str(a).strip()) for a in accepted if a is not None]
    return [(k, t) for k, t in out if t and t != "choice"]


def hint_has_token(hint: str, token: str) -> bool:
    """True when `token` appears in `hint` as a whole token, ignoring case. The one boundary rule for both G1 checks.

    Not a whole token (so not a leak): inside a longer word or number, after `.` (`0.5`), directly after `^` or `_`
    (`x^2`, `a_2`, `x^-1`), or inside a braced exponent or subscript that is only the answer, its negative or an index
    list (`x^{2}`, `x^{-1}`, `a_{i,2}`). Every other
    position leaks, including braces that wrap the answer (`\\boxed{N}`, `\\text{N}`, `{N}`, `\\{N\\}`, `\\sqrt{N}`),
    `$N$`, `(N)` and a trailing period."""
    if not token or not hint:
        return False
    rx = re.compile(
        r"(?<![0-9a-zA-Z_.^])(?<![\^_]-)(?<![\^_]\{)" + re.escape(token) + r"(?![0-9a-zA-Z_])", re.IGNORECASE
    )
    scripts = [m.span() for m in _SCRIPT_GROUP_RE.finditer(hint)]
    wanted = token.strip().lower()
    for m in rx.finditer(hint):
        group = next((span for span in scripts if span[0] + 2 <= m.start() and m.end() <= span[1] - 1), None)
        if group is None:
            return True
        content = hint[group[0] + 2 : group[1] - 1]
        stripped = content.strip().lower()
        # Skipped only when the group is just the answer (`x^{2}`), its negative (`x^{-2}`) or a bare index list
        # (`a_{i,2}`); an operator expression holding it (`x_{n+2}`, `x^{ n + 2 }`) still leaks.
        if stripped in (wanted, "-" + wanted) or re.fullmatch(r"[a-z0-9,\s]+", stripped):
            continue
        return True
    return False


def check_gate_anti_leak(
    prob: dict[str, Any],
    is_code: bool = False,
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Anti-Leak Quality Gate (Rule 6 Zero-Leak Invariant).

    Verifies that inputHint, checkpointHint, and placeholder:
    1. Do not contain answerPlain or component answers as substrings.
    2. Any candidate examples provided (e.g. 'like ...', 'e.g. ...') do NOT evaluate
       to 'correct' when checked by check_answer.
    """
    pid = prob.get("id", "UNKNOWN")
    spec = prob.get("answerSpec") or {}
    ans_plain = str(prob.get("answerPlain") or "").strip()

    visible_hints: list[tuple[str, str]] = []
    for f in HINT_FIELDS:
        val = prob.get(f) or spec.get(f)
        if isinstance(val, str) and val.strip():
            visible_hints.append((f, val.strip()))

    if not visible_hints:
        return {"passed": True, "hintsChecked": 0}

    ans_comps: list[str] = []
    if spec.get("type") in ("vector", "tuple") and (spec.get("components") or spec.get("values")):
        for c in spec.get("components") or spec.get("values"):
            c_str = str(c).strip().lower()
            if len(c_str) >= 2 and c_str not in ("x", "y", "z", "i", "j", "k"):
                ans_comps.append(c_str)
    elif spec.get("type") == "complex":
        raw_val = str(spec.get("value") or ans_plain)
        nums = re.findall(r"-?\b\d+(?:/\d+)?\b", raw_val)
        for n in nums:
            n_clean = n.strip().lower()
            if len(n_clean) >= 2 and n_clean not in ("-1", "1", "0", "-2", "2"):
                ans_comps.append(n_clean)

    ans_norm = ans_plain.lower()

    for fname, hint in visible_hints:
        hint_lower = hint.lower()

        # 1. Direct answer leak (answerPlain, answerSpec.value, answerDisplay, accepted)
        # For choice questions, answerPlain is an option ID ('1', '2', '3', 'A', 'B');
        # do not flag standalone math digits or letters in hint expressions as answer leaks
        if spec.get("type") == "choice":
            direct = [ans_plain] if ans_norm and len(ans_norm) > 2 else []
        else:
            direct = [text for _, text in dict.fromkeys(answer_targets(prob))]
        for target in direct:
            if hint_has_token(hint, target):
                raise QualityError(
                    "G1",
                    pid,
                    f"คำใบ้รั่ว (Anti-Leak): พบเฉลย '{target}' ในฟิลด์ '{fname}' ({hint[:80]})",
                )

        # 1b. Choice question: hint must never reveal correct option label or value
        if spec.get("type") == "choice":
            correct_id = str(spec.get("correct") or ans_plain).strip()
            options = spec.get("options", [])
            correct_opt = next((o for o in options if str(o.get("id")).strip() == correct_id), None)
            if correct_opt:
                forbidden_targets = []
                for field in ("label", "text", "value"):
                    val = str(correct_opt.get(field) or "").strip()
                    if val and len(val) >= 3:
                        forbidden_targets.append(val.lower())
                if correct_id:
                    forbidden_targets.append(f"line {correct_id}".lower())
                    forbidden_targets.append(f"option {correct_id}".lower())

                for target in forbidden_targets:
                    if hint_has_token(hint, target):
                        raise QualityError(
                            "G1",
                            pid,
                            f"คำใบ้รั่ว (Anti-Leak): พบข้อความของตัวเลือกที่ถูก '{target}' ในฟิลด์ '{fname}' ({hint[:80]})",
                        )

        # 1c. Flaw / Diagnostic (L3): hint must be process-oriented and never spoil flaw type or position
        is_flaw = (
            prob.get("level") == 3
            or "flaw" in str(prob.get("form", "")).lower()
            or "flaw" in str(spec.get("commonTrapTag", "")).lower()
            or "flaw" in str(prob.get("commonTrapTag", "")).lower()
            or bool(prob.get("flawTag"))
        )
        if is_flaw and fname == "checkpointHint":
            # Check for position spoilers: e.g. "line 2", "second step"
            if re.search(r"\bline\s*\d+\b", hint_lower) or re.search(
                r"\b(?:first|second|third|fourth)\s+step\b", hint_lower
            ):
                raise QualityError(
                    "G1",
                    pid,
                    f"คำใบ้รั่ว (Flaw Anti-Leak): ห้ามระบุตำแหน่งบรรทัดหรือลำดับขั้นใน '{fname}' ({hint[:80]})",
                )
            # Check for specific flaw mechanism keywords
            forbidden_flaw_kws = [
                "distribute",
                "distributing",
                "inner derivative",
                "sign error",
                "sign slip",
                "sign-slip",
            ]
            for kw in forbidden_flaw_kws:
                if kw in hint_lower:
                    raise QualityError(
                        "G1",
                        pid,
                        f"คำใบ้รั่ว (Flaw Anti-Leak): ห้ามระบุชนิดข้อผิด '{kw}' ใน '{fname}' ({hint[:80]})",
                    )

        # 2. Vector/Tuple/Complex component leak
        for c in ans_comps:
            # Allow single digits like 0, 1, 2 or variables; check non-trivial components
            is_trivial_num = c.isdigit() and int(c) < 10
            if (
                len(c) >= 2
                and not is_trivial_num
                and c not in ("-1", "1", "0", "2", "-2", "x", "y", "z", "i", "j", "k")
            ):
                if hint_has_token(hint, c):
                    raise QualityError(
                        "G1",
                        pid,
                        f"คำใบ้รั่ว (Anti-Leak): พบองค์ประกอบเฉลย '{c}' ในฟิลด์ '{fname}' ({hint[:80]})",
                    )

        # 3. Candidate example evaluation against check_answer
        raw_candidates: list[str] = []
        raw_candidates.extend(re.findall(r"[<(\[][^>\])]+[>\])]", hint))
        for match in re.finditer(r"(?:like|e\.g\.|example|เช่น)\s*([^,;()]+(?:\s*,\s*[^,;()]+)*)", hint, re.IGNORECASE):
            raw_candidates.append(match.group(1).strip())
        for match in re.finditer(r"\((?:e\.g\.|like)\s*([^)]+)\)", hint, re.IGNORECASE):
            raw_candidates.append(match.group(1).strip())

        for rc in raw_candidates:
            for tok in re.split(r",|\bor\b", rc):
                tok_clean = tok.strip()
                if not tok_clean:
                    continue
                # Skip dummy structural placeholders
                if re.match(r"^[<(\[]\s*[xyz](?:\s*,\s*[xyz])*\s*[>\])]$", tok_clean, re.IGNORECASE):
                    continue
                if tok_clean.lower() in ("x", "y", "z", "<x, y, z>", "<x, y>"):
                    continue
                try:
                    res = _dispatch_check_answer(spec, tok_clean, is_code=is_code)
                    if res.get("verdict") == "correct":
                        raise QualityError(
                            "G1",
                            pid,
                            f"คำใบ้รั่ว (Anti-Leak): ตัวอย่าง '{tok_clean}' ในฟิลด์ '{fname}' ได้รับการตรวจว่าถูกต้อง (ห้ามใส่คำตอบที่ถูกต้องเป็นตัวอย่างใน hint)",
                        )
                except QualityError:
                    raise
                except Exception:
                    pass

    return {"passed": True, "hintsChecked": len(visible_hints)}


def check_gate_g1(prob: dict[str, Any], is_code: bool = False, rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """G1: Verify that problem archetype/codeType matches actual content and anti-leak invariant."""
    check_gate_anti_leak(prob, is_code=is_code, rules=rules)
    cfg = (rules or QUALITY_RULES)["G1"]
    pid = prob.get("id", "UNKNOWN")
    archetype = prob.get("archetype")
    code_type = prob.get("codeType")
    allowed_archetypes = cfg["allowed_archetypes"]

    # If archetype is explicitly provided, it must be in allowed_archetypes
    if archetype is not None and archetype not in allowed_archetypes:
        raise QualityError(
            "G1",
            pid,
            f"archetype '{archetype}' ไม่อยู่ในรายการที่อนุญาต ({sorted(allowed_archetypes.keys())})",
        )

    is_tracing = archetype == "code-tracing" or code_type in cfg["tracing_code_types"]

    if is_tracing:
        snippet = prob.get("codeSnippet", "")
        lang = (prob.get("language") or "javascript").strip().lower()
        disallowed_langs = allowed_archetypes["code-tracing"]["disallowed_languages"]
        if lang in disallowed_langs:
            raise QualityError(
                "G1",
                pid,
                f"โจทย์ code-tracing/predict-output ใช้ language='{lang}' ซึ่งไม่ใช่โค้ดที่รันได้ (ควรใช้ archetype 'recall' หรือ 'concept')",
            )
        if not _has_executable_js_code(snippet):
            raise QualityError(
                "G1",
                pid,
                "โจทย์ระบุเป็น code-tracing/predict-output แต่ codeSnippet ไม่มีโค้ดที่รันได้จริง (มีแต่คอมเมนต์หรือแผนภาพข้อความ ควรใช้ archetype 'recall' หรือ 'concept')",
            )
        ok, actual_stdout, err_msg = _run_js_snippet(snippet, timeout_sec=cfg.get("node_timeout_sec", 5))
        if not ok:
            raise QualityError(
                "G1",
                pid,
                f"โจทย์ code-tracing รัน codeSnippet ด้วย Node.js ไม่ผ่าน: {err_msg}",
            )
        if not actual_stdout:
            raise QualityError(
                "G1",
                pid,
                "โจทย์ code-tracing รัน codeSnippet แล้วไม่มีเอาต์พุตออกมาทาง stdout (ต้องได้คำตอบจากการรันโค้ดจริง)",
            )
        spec = prob.get("answerSpec", {})
        # If choice question in code-tracing, verify that either the correct option label or id matches stdout
        if spec.get("type") == "choice":
            correct_id = str(spec.get("correct", "")).strip()
            options = spec.get("options", [])
            correct_opt = next((o for o in options if str(o.get("id")).strip() == correct_id), None)
            correct_label = str(correct_opt.get("label", "")).strip() if correct_opt else ""
            norm_out = " ".join(actual_stdout.split()).lower()
            if norm_out != correct_label.lower() and norm_out != correct_id.lower():
                raise QualityError(
                    "G1",
                    pid,
                    f"ผลรัน codeSnippet จริงได้ '{actual_stdout}' ไม่ตรงกับตัวเลือกที่ถูก '{correct_label}' (ห้ามตั้งคำตอบที่ไม่ตรงกับผลรันโค้ด)",
                )
        else:
            chk = _dispatch_check_answer(spec, actual_stdout, is_code=True)
            if chk.get("verdict") != "correct":
                raise QualityError(
                    "G1",
                    pid,
                    f"ผลรัน codeSnippet จริงได้ '{actual_stdout}' ซึ่งไม่ตรงกับ answerSpec ({spec})",
                )
        return {"passed": True, "archetype": archetype or code_type, "verifiedByExecution": True}

    # If code problem without archetype
    if is_code and not archetype and not code_type:
        raise QualityError("G1", pid, "โจทย์โปรแกรมมิ่งต้องระบุ archetype หรือ codeType ที่ชัดเจน")

    # Check required fields for other archetypes when archetype is specified
    if archetype in allowed_archetypes:
        arch_rule = allowed_archetypes[archetype]
        req_groups = arch_rule.get("required_any_fields", [])
        if req_groups:
            matched_group = False
            for group in req_groups:
                if all(bool(prob.get(field)) for field in group):
                    matched_group = True
                    break
            if not matched_group:
                raise QualityError(
                    "G1",
                    pid,
                    f"archetype '{archetype}' ขาดฟิลด์บังคับ ({req_groups})",
                )

    return {"passed": True, "archetype": archetype or "math-standard"}


# ---------------------------------------------------------------------------
# Gate G2: Level-Structure Alignment
# ---------------------------------------------------------------------------


def _has_verifiable_trap_or_flaw(prob: dict[str, Any]) -> bool:
    """Return True if problem has a verifiable flaw, debugging defect, or trap structure."""
    v = prob.get("verify") or {}
    # 1. Explicit flaw dict or divergedStep / wrongStep
    flaw = prob.get("flaw") or v.get("flaw")
    if isinstance(flaw, dict) and (
        flaw.get("wrongStep") is not None
        or flaw.get("divergedStep") is not None
        or flaw.get("flawed_value") is not None
        or flaw.get("correctLine") is not None
    ):
        return True
    if prob.get("divergedStep") is not None or prob.get("correctLine") is not None:
        return True
    if v.get("buggy_code") and v.get("fixed_code"):
        return True

    # 2. Code debugging / refactoring problem with starterCode != solutionCode and tests
    archetype = prob.get("archetype") or prob.get("codeType")
    if archetype in {"debugging", "refactoring"} and prob.get("starterCode") and prob.get("solutionCode"):
        if prob.get("starterCode", "").strip() != prob.get("solutionCode", "").strip():
            return True

    # 3. Trap category or trapValue explicitly verifiable
    trap_val = prob.get("trapValue") if "trapValue" in prob else v.get("trapValue")
    if trap_val is not None and prob.get("commonTrapTag"):
        return True

    if prob.get("category") == "Trap & Edge Case" and prob.get("commonTrapTag"):
        return True

    return False


def _count_concepts_or_constraints(prob: dict[str, Any]) -> tuple[int, bool]:
    """Return (concept_count, has_extra_constraint) for L4 verification."""
    refs = prob.get("references") or []
    comps = prob.get("competencies") or []
    concept_count = max(len(set(refs)), len(set(comps)), 1)

    has_constraint = (
        len(refs) >= 2
        or len(comps) >= 2
        or bool(prob.get("hiddenTests") and prob.get("visibleTests"))
        or prob.get("category") == "Interleaved Synthesis"
        or bool(prob.get("constraints"))
    )
    return concept_count, has_constraint


# Demand tags a blind solver reports instead of a level (06 §2.3). Values are ordered low -> high.
BLIND_SOLVE_TAGS: dict[str, tuple[str, ...]] = {
    "setup": ("given", "translate", "model"),
    "strategy": ("prescribed", "choose", "invent"),
    "check": ("none", "edge", "justify"),
    "task": ("compute", "diagnose"),
}


def demand_level(tags: dict[str, Any]) -> int:
    """Map blind-solve demand tags to a level (06 §2.3). The solver never picks the level itself."""
    if tags["strategy"] == "invent":
        return 5
    deeper = tags["strategy"] == "choose" or tags["check"] != "none"
    if tags["setup"] == "model" and deeper:
        return 4
    if tags["setup"] == "model" or deeper or tags["task"] == "diagnose":
        return 3
    if tags["setup"] == "translate" or tags["reverse"] or tags["steps"] >= 4:
        return 2
    return 1


def _blind_solve_demand(prob: dict[str, Any]) -> int | None:
    """Level from a well-formed `blindSolve` record, or None when there is none to judge."""
    bs = prob.get("blindSolve")
    if not isinstance(bs, dict):
        return None
    if any(bs.get(t) not in allowed for t, allowed in BLIND_SOLVE_TAGS.items()):
        return None
    if not isinstance(bs.get("reverse"), bool) or not isinstance(bs.get("steps"), int):
        return None
    return demand_level(bs)


_TAXONOMY_CACHE: dict[str, Any] | None = None


def load_skills_taxonomy(path: str = "skills_taxonomy.json") -> dict[str, Any]:
    global _TAXONOMY_CACHE
    if _TAXONOMY_CACHE is not None:
        return _TAXONOMY_CACHE
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                _TAXONOMY_CACHE = data.get("skills", data)
                return _TAXONOMY_CACHE
        except Exception:
            pass
    return {}


def check_gate_g2(prob: dict[str, Any], rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """G2: Verify that problem difficulty `level` aligns with its actual structure."""
    cfg = (rules or QUALITY_RULES)["G2"]
    pid = prob.get("id", "UNKNOWN")
    level = prob.get("level")
    if level not in cfg["levels"]:
        raise QualityError("G2", pid, f"ไม่พบเกณฑ์สำหรับระดับความยาก level={level}")

    l_rule = cfg["levels"][level]
    steps = prob.get("steps") or []
    step_count = len(steps)

    # Check skill-specific g2_profile if available, else default to calibrated levels
    skill_id = prob.get("skill")
    taxonomy = load_skills_taxonomy()
    skill_entry = taxonomy.get(skill_id) if skill_id else None

    if skill_entry and "g2_profile" in skill_entry:
        prof = skill_entry["g2_profile"].get(str(level)) or skill_entry["g2_profile"].get(level)
        if prof:
            min_s = prof["min_steps"]
            max_s = prof["max_steps"]
        else:
            min_s = l_rule["min_steps"]
            max_s = l_rule["max_steps"]
    else:
        min_s = l_rule["min_steps"]
        max_s = l_rule["max_steps"]

    # Check L3 trap/flaw requirement first if level == 3 so error message is comprehensive
    has_trap_flaw = _has_verifiable_trap_or_flaw(prob)
    if l_rule.get("require_trap_or_flaw") and not has_trap_flaw:
        raise QualityError(
            "G2",
            pid,
            f"ติดป้าย L{level} แต่โครงสร้างจริงไม่มี trap/flaw/debug หรือจุดผิดที่ตรวจได้ (steps={step_count}, has_trap=False)",
        )

    effective_max_s = (
        max(max_s, 25) if prob.get("archetype") in ("problem-solving", None) or not prob.get("starterCode") else max_s
    )
    if not (min_s <= step_count <= effective_max_s):
        source_note = f" (skill '{skill_id}')" if (skill_entry and "g2_profile" in skill_entry) else ""
        raise QualityError(
            "G2",
            pid,
            f"ติดป้าย L{level} แต่มี {step_count} steps ซึ่งไม่อยู่ในเกณฑ์ L{level}{source_note} ({min_s}-{effective_max_s} steps)",
        )

    if level in (4, 5):
        concept_count, has_constraint = _count_concepts_or_constraints(prob)
        min_c = l_rule.get("min_concepts", 1)
        allow_alt = l_rule.get("allow_constraint_alternative", True)
        # An AI-written problem proves its demand with a blind solve (06 §2.3), which the vault gate
        # judges; counting concepts here would only invite padding with `constraints` or a category.
        judged_by_blind_solve = _blind_solve_demand(prob) is not None
        if not judged_by_blind_solve and concept_count < min_c and not (allow_alt and has_constraint):
            raise QualityError(
                "G2",
                pid,
                f"ติดป้าย L{level} แต่ใช้เพียง {concept_count} concept และไม่มี constraint เพิ่มเติม (ต้องใช้ >= {min_c} concepts หรือมี constraint เพิ่ม)",
            )

    return {
        "passed": True,
        "level": level,
        "stepCount": step_count,
        "hasTrapOrFlaw": has_trap_flaw,
        "skill": skill_id,
        "stepRange": (min_s, max_s),
    }


# ---------------------------------------------------------------------------
# Gate G3: Anti-Skeleton Duplication (Set-Level)
# ---------------------------------------------------------------------------


def normalize_skeleton_text(text: str) -> str:
    """Replace all numbers (integers, decimals) with '#' and normalize whitespace."""
    if not text:
        return ""
    # Replace floating point and integer numbers with '#'
    s = re.sub(r"\d+(?:\.\d+)?", "#", text)
    # Collapse multiple '#' separated only by spaces if any, and normalize whitespace
    s = re.sub(r"\s+", " ", s).strip()
    return s


def compute_fingerprint(prob: dict[str, Any], template_key: str | None = None, default_form: str = "direct") -> str:
    """Compute structural fingerprint = templateKey + form + normalized skeleton.

    Ensures problems from the same template/trap and form that only change numbers
    (e.g. `90 - 37` and `180 - 124` in DRL-MTH-T01-C12-04.json) produce the exact
    same fingerprint.
    """
    tpl_key = (
        template_key or prob.get("templateKey") or prob.get("commonTrapTag") or prob.get("category") or "unknown_tpl"
    )
    form = str(prob.get("form") or default_form).strip()

    # For math problems with `plainText`, `plainText` represents the mathematical expression skeleton
    # (e.g. "90 - 37" -> "# - #", "180 - 124" -> "# - #").
    # If `plainText` is missing, fall back to `codeSnippet` or `prompt`.
    raw_skeleton_source = (
        prob.get("plainText") or prob.get("codeSnippet") or prob.get("entryPoint") or prob.get("prompt") or ""
    )
    norm_skeleton = normalize_skeleton_text(str(raw_skeleton_source))
    return f"{tpl_key}|{form}|{norm_skeleton}"


def check_gate_g3_set(
    problems: list[dict[str, Any]],
    available_forms_count: int | None = None,
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """G3: Verify that no fingerprint repeats beyond the allowed quota within a single set."""
    cfg = (rules or QUALITY_RULES)["G3"]
    default_form = cfg.get("default_form", "direct")
    max_allowed = cfg.get("max_same_fingerprint_per_set", 1)

    if (
        cfg.get("allow_form_pool_relaxation", True)
        and available_forms_count is not None
        and available_forms_count > 0
        and len(problems) > available_forms_count
    ):
        max_allowed = max(max_allowed, math.ceil(len(problems) / available_forms_count))

    seen: dict[str, list[str]] = {}
    duplicates: list[tuple[str, str, str]] = []

    for prob in problems:
        pid = prob.get("id", "UNKNOWN")
        if not prob.get("form"):
            prob["form"] = default_form
        fp = prob.get("fingerprint") or compute_fingerprint(prob, default_form=default_form)
        prob["fingerprint"] = fp
        seen.setdefault(fp, []).append(pid)
        if len(seen[fp]) > max_allowed:
            first_pid = seen[fp][0]
            duplicates.append((pid, first_pid, fp))

    if duplicates:
        dup_pid, first_pid, dup_fp = duplicates[0]
        raise QualityError(
            "G3",
            dup_pid,
            f"โครงสร้างโจทย์ซ้ำกับข้อ {first_pid} ในชุดเดียวกัน (fingerprint='{dup_fp}' เกินโควตาสูงสุด {max_allowed} ครั้ง/ชุด)",
            details={"duplicates": duplicates, "maxAllowed": max_allowed},
        )

    return {
        "passed": True,
        "uniqueFingerprints": len(seen),
        "totalProblems": len(problems),
        "maxAllowedPerFingerprint": max_allowed,
    }


# ---------------------------------------------------------------------------
# Gate G4: Distractor / Trap Provenance
# ---------------------------------------------------------------------------


def _extract_correct_display_or_value(spec: dict[str, Any], prob: dict[str, Any]) -> str:
    t = spec.get("type")
    if t == "choice":
        return str(spec.get("correct", "")).strip()
    if t == "number":
        return str(spec.get("value", ""))
    if t == "pair":
        return f"{spec.get('re')},{spec.get('im')}"
    if t == "expression":
        return str(spec.get("value", ""))
    if t == "text":
        acc = spec.get("accepted") or []
        return str(acc[0]) if acc else str(prob.get("answerPlain", ""))
    if t == "vector":
        comps = spec.get("components") or spec.get("values")
        if comps:
            return f"<{', '.join(str(c) for c in comps)}>"
        return str(prob.get("answerPlain", ""))
    return str(prob.get("answerPlain", ""))


def check_gate_g4(prob: dict[str, Any], is_code: bool = False, rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """G4: Verify that trapTags have real computed trapValues != correct answer, and MCQ distractors have provenance."""
    cfg = (rules or QUALITY_RULES)["G4"]
    pid = prob.get("id", "UNKNOWN")
    spec = prob.get("answerSpec") or {}
    v = prob.get("verify") or {}
    trap_tag = prob.get("commonTrapTag") or spec.get("commonTrapTag")

    weak_distractors = 0
    provenance_distractors = 0

    # 1. Multiple-Choice option checks
    if spec.get("type") == "choice":
        options = spec.get("options") or []
        if len(options) < cfg.get("choice_min_options", 2):
            raise QualityError("G4", pid, f"โจทย์ปรนัยต้องมีตัวเลือกอย่างน้อย {cfg.get('choice_min_options', 2)} ตัวเลือก")

        correct_id = str(spec.get("correct", "")).strip()
        seen_labels: dict[str, str] = {}
        correct_opt = next((o for o in options if str(o.get("id")).strip() == correct_id), None)
        if not correct_opt:
            raise QualityError("G4", pid, f"ไม่พบตัวเลือกที่ถูก '{correct_id}' ใน options")

        correct_label = str(correct_opt.get("label", "")).strip().lower()

        for opt in options:
            oid = str(opt.get("id", "")).strip()
            label = str(opt.get("label", "")).strip()
            norm_lbl = label.lower()
            if not label:
                raise QualityError("G4", pid, f"ตัวเลือก {oid} ไม่มีข้อความ label")
            if norm_lbl in seen_labels:
                raise QualityError(
                    "G4",
                    pid,
                    f"ตัวเลือก {oid} ซ้ำกับตัวเลือก {seen_labels[norm_lbl]} ('{label}')",
                )
            seen_labels[norm_lbl] = oid

            if oid != correct_id:
                if norm_lbl == correct_label:
                    raise QualityError(
                        "G4",
                        pid,
                        f"ตัวหลอก {oid} มีค่าตรงกับคำตอบที่ถูก ('{label}')",
                    )
                if opt.get("trapTag") or opt.get("mistakeTag") or opt.get("provenance"):
                    provenance_distractors += 1
                else:
                    weak_distractors += 1

        min_prov = cfg.get("choice_min_provenance_distractors", 2)
        if provenance_distractors < min_prov:
            raise QualityError(
                "G4",
                pid,
                f"โจทย์ปรนัยมีตัวหลอกที่ผูกกับ trapTag/ที่มาเพียง {provenance_distractors} ตัว (เกณฑ์กำหนดอย่างน้อย {min_prov} ตัว; weakDistractors={weak_distractors})",
                details={"weakDistractors": weak_distractors, "provenanceDistractors": provenance_distractors},
            )

    # 2. Trap Tag -> Trap Value provenance check
    is_code_suite = is_code and bool(prob.get("solutionCode") or prob.get("visibleTests"))
    trap_val = prob.get("trapValue") if "trapValue" in prob else v.get("trapValue")
    if is_code_suite:
        # Code Suite Gate G4 Realignment:
        # Debugging requires defective starterCode that fails tests (verified in pre-execution)
        # Problem solving / refactoring requires boundary/hidden test coverage
        archetype = prob.get("archetype") or prob.get("codeType", "problem-solving")
        if archetype == "debugging":
            if not prob.get("starterCode"):
                raise QualityError("G4", pid, "โจทย์ Code Debugging ต้องมี starterCode ที่มีจุดบกพร่องจริง")
        elif archetype in ("problem-solving", "refactoring", "project-based"):
            has_boundary = bool(prob.get("hiddenTests")) or len(prob.get("visibleTests", [])) >= 2
            if not has_boundary:
                raise QualityError("G4", pid, "โจทย์ Code ต้องมีอย่างน้อย 1 Boundary/Trap test หรือ hiddenTests")
    elif trap_tag and cfg.get("require_trap_value_when_trap_tag_present", True):
        if spec.get("type") == "code_output":
            if trap_val is None and not v.get("trapCode"):
                raise QualityError(
                    "G4",
                    pid,
                    f"ระบุ commonTrapTag='{trap_tag}' แต่ไม่ได้ส่ง trapValue หรือ trapCode ที่คำนวณจากความผิดพลาดจริงมาให้ตรวจ",
                )
        else:
            if trap_val is None:
                raise QualityError(
                    "G4",
                    pid,
                    f"ระบุ commonTrapTag='{trap_tag}' แต่ไม่มี trapValue ที่คำนวณจากสูตรผิดพลาดของ trap นั้น",
                )

    if trap_val is not None:
        trap_str = str(trap_val).strip()
        correct_str = _extract_correct_display_or_value(spec, prob).strip()
        if trap_str.lower() == correct_str.lower():
            raise QualityError(
                "G4",
                pid,
                f"ค่า trapValue ('{trap_val}') ของ trap '{trap_tag or 'trap'}' เท่ากับคำตอบที่ถูก ('{correct_str}')",
            )
        chk = _dispatch_check_answer(spec, trap_str, is_code=is_code)
        if chk.get("verdict") == "correct":
            raise QualityError(
                "G4",
                pid,
                f"ค่า trapValue ('{trap_val}') ของ trap '{trap_tag or 'trap'}' ถูกตรวจด้วย check_answer แล้วได้ผลว่า 'correct' (ซ้ำกับคำตอบที่ถูก)",
            )

    return {
        "passed": True,
        "trapTag": trap_tag,
        "trapValueVerified": trap_val is not None,
        "weakDistractors": weak_distractors,
        "provenanceDistractors": provenance_distractors,
    }


# ---------------------------------------------------------------------------
# Gate G6: Presentation Formatting Quality (No Sloppy Signs or Unsimplified Exponents)
# ---------------------------------------------------------------------------

_SCI_TEN_TO_ONE_RE = re.compile(
    r"(?<![0-9a-zA-Z_.^])(?:\d+(?:\.\d+)?)\s*(?:\\times|\\cdot|×|\*)\s*10\^(?:\{\s*1\s*\}|1)(?![0-9a-zA-Z_/^])"
)
_SCI_TEN_TO_ONE_PARTIAL_RE = re.compile(
    r"(?<![0-9a-zA-Z_.^])(?:\d+(?:\.\d+)?)\s*(?:\\times|\\cdot|×|\*)\s*10\^(?:\{\s*\+?1\s*(?=$|[$\)\],;])|\+?1(?=_))"
)


def check_gate_g6(
    prob: dict[str, Any],
    is_code: bool = False,
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """G6: Verify that learner-visible fields contain no sloppy math or unsimplified expressions.

    Checked fields:
      - prompt
      - display, plainText, answerDisplay, answerPlain, inputHint, checkpointHint
      - answerSpec.display
      - step.latex, step.explain (all steps)
      - opt.label, opt.latex, opt.display (all options)

    Disallowed formatting patterns:
      - "+ -", "+-" (unless parenthesized like + (-3))
      - "- -", "--" (unless parenthesized, markdown rules '---', or code decrement 'i--')
      - "^1" (unsimplified degree 1 exponent like x^1, i^1; complete syntactic scientific-notation spans such as a \\times 10^1 or a \\times 10^{1} are exempt)
      - "x^0" (unsimplified degree 0 exponent)
      - "*1" (unsimplified multiplication by 1, e.g. x*1, excluding markdown bolding **1)
      - "1x" (unsimplified coefficient 1 on variable x, e.g. 1x, -1x)
    """
    pid = prob.get("id", "UNKNOWN")
    visible_fields: list[tuple[str, str]] = []

    def _add_field(name: str, val: Any) -> None:
        if isinstance(val, str) and val.strip():
            visible_fields.append((name, val))

    _add_field("prompt", prob.get("prompt"))
    _add_field("display", prob.get("display"))
    _add_field("plainText", prob.get("plainText"))
    _add_field("answerDisplay", prob.get("answerDisplay"))
    _add_field("answerPlain", prob.get("answerPlain"))
    _add_field("inputHint", prob.get("inputHint"))
    _add_field("checkpointHint", prob.get("checkpointHint"))

    spec = prob.get("answerSpec") or {}
    _add_field("answerSpec.display", spec.get("display"))

    for idx, st in enumerate(prob.get("steps") or []):
        _add_field(f"steps[{idx}].latex", st.get("latex"))
        _add_field(f"steps[{idx}].explain", st.get("explain"))

    for idx, opt in enumerate(spec.get("options") or []):
        _add_field(f"options[{idx}].label", opt.get("label"))
        _add_field(f"options[{idx}].latex", opt.get("latex"))
        _add_field(f"options[{idx}].display", opt.get("display"))

    defects: list[dict[str, str]] = []

    for fname, raw_text in visible_fields:
        # Pre-clean allowed symbols:
        # 1. Markdown tables / horizontal rules (3 or more dashes)
        s_clean = re.sub(r"-{3,}", " ", raw_text)

        # 2. In code, allowed decrement operators e.g. i--, count--, --i
        if is_code:
            s_clean = re.sub(r"\b[a-zA-Z_$][a-zA-Z0-9_$]*--", " ", s_clean)
            s_clean = re.sub(r"--[a-zA-Z_$][a-zA-Z0-9_$]*\b", " ", s_clean)

        # 3. Strip parenthesized subexpressions for +/- checks (e.g. + (-3), (- -))
        clean_paren = s_clean
        while "(" in clean_paren and ")" in clean_paren:
            new_s = re.sub(r"\([^()]*\)", "(PAREN)", clean_paren)
            if new_s == clean_paren:
                break
            clean_paren = new_s

        # Pattern 1: "+ -" or "+-"
        m = re.search(r"\+\s*-", clean_paren)
        if m:
            defects.append({"field": fname, "pattern": "+ -", "snippet": raw_text[:80]})
            continue

        # Pattern 2: "- -" or "--"
        m = re.search(r"-\s*-", clean_paren)
        if m:
            defects.append({"field": fname, "pattern": "- -", "snippet": raw_text[:80]})
            continue

        # Pattern 3: "^1" (unsimplified exponent 1: braced ^{1} or unbraced ^1 not followed by digit or letter).
        # Mask only complete syntactic scientific-notation spans; any remaining ^1 still fails.
        masked_for_exp1 = _SCI_TEN_TO_ONE_RE.sub(lambda m: " " * len(m.group(0)), raw_text)
        m = re.search(r"(\^\{\s*\+?1\s*\}|\^\+?1(?![0-9a-zA-Z_]))", masked_for_exp1)
        if not m:
            m = _SCI_TEN_TO_ONE_PARTIAL_RE.search(raw_text)
        if m:
            defects.append({"field": fname, "pattern": "^1", "snippet": raw_text[:80]})
            continue

        # Pattern 4: "x^0" (unsimplified exponent 0 on x)
        m = re.search(r"(x\^\{\s*0\s*\}|x\^0(?![0-9a-zA-Z]))", raw_text)
        if m:
            defects.append({"field": fname, "pattern": "x^0", "snippet": raw_text[:80]})
            continue

        # Pattern 5: "*1" (multiplying by 1, excluding markdown bolding **1 and decimals like 2*1.5)
        m = re.search(r"(?<!\*)\*\s*1(?![0-9a-zA-Z]|\.\d)", raw_text)
        if m:
            defects.append({"field": fname, "pattern": "*1", "snippet": raw_text[:80]})
            continue

        # Pattern 6: "1x" (unsimplified coefficient 1 on x, excluding decimals like 0.1x)
        m = re.search(r"(?<![0-9a-zA-Z_.])1x(?![a-zA-Z0-9_])", raw_text)
        if m:
            defects.append({"field": fname, "pattern": "1x", "snippet": raw_text[:80]})
            continue

    if defects:
        first_d = defects[0]
        raise QualityError(
            "G6",
            pid,
            f"รูปแบบข้อความไม่ผ่านเกณฑ์: พบรูปแบบ '{first_d['pattern']}' ในฟิลด์ '{first_d['field']}' ({first_d['snippet']})",
            details={"defects": defects, "totalDefects": len(defects)},
        )

    return {
        "passed": True,
        "fieldsChecked": len(visible_fields),
    }


# ---------------------------------------------------------------------------
# Sentence-Final Math Period Detector (rules/03_stem.md §2, learner 2026-11-29)
# ---------------------------------------------------------------------------

_CODE_SPAN_RE = re.compile(r"```[\s\S]*?```|`[^`\n]*`")
_RENDERER_INLINE_TOKEN_RE = re.compile(
    r"("
    r"(?<!\\)\$\$(?:\\\$|[^$])+?(?<!\\)\$\$"
    r"|(?<!\\)\$(?:\\\$|[^$])+?(?<!\\)\$"
    r"|\*\*[^*]+\*\*"
    r"|`[^`]+`"
    r"|\[\[[A-Za-z0-9_-]+\]\]"
    r"|(?:(?<=^)|(?<=[\s(,;]))'[A-Za-z0-9_$][A-Za-z0-9_$.():\s,\-=><\[\]]*?'(?=[\s),;.:!?]|$)"
    r")"
)
_LIST_MARKER_RE = re.compile(r"^([ \t]*)(?:[-*+]|(\d{1,9})[.)])[ \t]+(.+)$")
_RULE_LINE_RE = re.compile(r"^(?:-(?: *-){2,}|\*(?: *\*){2,}|_(?: *_){2,})$")
_HEADING_LINE_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_BOLD_LABEL_RE = re.compile(r"^\*\*([^*]+)\*\*(:?)$")
_PLAIN_LABEL_RE = re.compile(r"^[A-Z][A-Za-z0-9_-]*(?: (?:[A-Z][A-Za-z0-9_-]*|and|of|the|for))*:$")
_QUOTE_LINE_RE = re.compile(r"^>(?:\s|$)")
_TABLE_DIVIDER_CELL_RE = re.compile(r":?-{3,}:?")

_SENTENCE_MATH_SPAN_RE = re.compile(
    r"(?:"
    r"(?<!\\)\$\$(?:\\\$|[^$])+?(?<!\\)\$\$"
    r"|(?<!\\)\$(?:\\\$|[^$\r\n])+?(?<!\\)\$"
    r"|(?<!\\)\\\([\s\S]+?\\\)"
    r"|(?<!\\)\\\[[\s\S]+?\\\]"
    r")"
)
# Contiguous emphasis markers can close on either side of the period.
_SENTENCE_END_PERIOD_RE = re.compile(r'[*_]*[ \t]*\.(?!\.|\d)["\'\u2019\u201d)\]}*_]*(?:[ \t]*(?:\r?\n|$)|[ \t]+)')
_TOP_LEVEL_TEXT_FIELDS = ("prompt", "context", "checkpointHint", "inputHint", "placeholder", "category")


def _list_marker(line: str) -> tuple[int, bool, str, int] | None:
    match = _LIST_MARKER_RE.match(line)
    if not match:
        return None
    content = match.group(3)
    return (len(match.group(1)), match.group(2) is not None, content, len(line) - len(content))


def _table_cells(line: str) -> list[str] | None:
    if not re.search(r"(?<!\\)\|", line):
        return None
    trimmed = re.sub(r"^\||(?<!\\)\|$", "", line.strip())
    return [cell.replace(r"\|", "|").strip() for cell in re.split(r"(?<!\\)\|", trimmed)]


def _block_at(lines: list[str], start: int) -> tuple[tuple[str, Any], int] | None:
    line = lines[start].strip()
    next_line = lines[start + 1].strip() if start + 1 < len(lines) else ""

    if line.startswith("```"):
        end = start + 1
        while end < len(lines) and not lines[end].strip().startswith("```"):
            end += 1
        return ("code", None), min(end + 1, len(lines))

    display = next((tok for tok in ("$$", r"\[") if line.startswith(tok)), None)
    if display:
        close = "$$" if display == "$$" else r"\]"
        if len(line) > 4 and line.endswith(close):
            return ("math", [lines[start]]), start + 1
        if line == display:
            end = start + 1
            while end < len(lines) and lines[end].strip() != close:
                end += 1
            if end < len(lines):
                return ("math", lines[start : end + 1]), end + 1

    heading = _HEADING_LINE_RE.match(line)
    if heading:
        return ("heading", heading.group(2)), start + 1

    bold_label = _BOLD_LABEL_RE.match(line)
    plain_label = _PLAIN_LABEL_RE.match(line)
    if (bold_label or plain_label) and (
        _list_marker(next_line) is not None
        or (not next_line and start + 2 < len(lines) and _list_marker(lines[start + 2]) is not None)
    ):
        text = bold_label.group(1) + bold_label.group(2) if bold_label else line
        return ("heading", text), start + 1

    if _RULE_LINE_RE.match(line):
        return ("rule", None), start + 1

    if _QUOTE_LINE_RE.match(line):
        end = start
        quoted: list[str] = []
        while end < len(lines) and _QUOTE_LINE_RE.match(lines[end].lstrip()):
            quoted.append(re.sub(r"^> ?", "", lines[end].lstrip(), count=1))
            end += 1
        return ("quote", _parse_rendered_blocks(quoted)), end

    marker = _list_marker(lines[start])
    if marker is not None:
        depth, ordered, _, _ = marker
        items: list[list[tuple[str, Any]]] = []
        end = start
        while end < len(lines):
            item = _list_marker(lines[end])
            if item is None or item[0] != depth or item[1] != ordered:
                break
            content = [item[2]]
            content_offset = item[3]
            end += 1
            while end < len(lines):
                if not lines[end].strip():
                    following = end + 1
                    while following < len(lines) and not lines[following].strip():
                        following += 1
                    if following == len(lines):
                        break
                    following_indent = len(lines[following]) - len(lines[following].lstrip())
                    if following_indent <= depth and _list_marker(lines[following]) is None:
                        break
                    content.append("")
                    end = following
                indent = len(lines[end]) - len(lines[end].lstrip())
                if indent <= depth:
                    break
                content.append(lines[end][min(indent, content_offset) :])
                end += 1
            items.append(_parse_rendered_blocks(content))
        return ("list", items), end

    header = _table_cells(line)
    divider = _table_cells(next_line)
    if (
        header is not None
        and divider is not None
        and len(divider) == len(header)
        and all(_TABLE_DIVIDER_CELL_RE.fullmatch(cell) for cell in divider)
    ):
        cells = [header]
        end = start + 2
        while end < len(lines):
            row = _table_cells(lines[end])
            if row is None or len(row) != len(header):
                break
            cells.append(row)
            end += 1
        return ("table", cells), end

    return None


def _parse_rendered_blocks(lines: list[str]) -> list[tuple[str, Any]]:
    blocks: list[tuple[str, Any]] = []
    paragraph: list[str] = []

    def _flush() -> None:
        if paragraph:
            blocks.append(("paragraph", paragraph.copy()))
            paragraph.clear()

    index = 0
    while index < len(lines):
        if not lines[index].strip():
            _flush()
            index += 1
            continue
        result = _block_at(lines, index)
        if result is not None:
            _flush()
            block, index = result
            blocks.append(block)
        else:
            paragraph.append(lines[index])
            index += 1
    _flush()
    return blocks


def _strip_inline_code(text: str) -> str:
    parts: list[str] = []
    pos = 0
    for match in _RENDERER_INLINE_TOKEN_RE.finditer(text):
        if match.start() > pos:
            parts.append(text[pos : match.start()])
        tok = match.group(0)
        if tok.startswith("$"):
            parts.append(tok)
        elif tok.startswith("**") and tok.endswith("**") and len(tok) >= 4:
            parts.append(f"**{_strip_inline_code(tok[2:-2])}**")
        elif (tok.startswith("`") and tok.endswith("`")) or (tok.startswith("'") and tok.endswith("'")):
            parts.append(" CODE ")
        else:
            parts.append(tok)
        pos = match.end()
    if pos < len(text):
        parts.append(text[pos:])
    return "".join(parts)


def _render_blocks_without_code(blocks: list[tuple[str, Any]]) -> str:
    rendered: list[str] = []
    for kind, payload in blocks:
        if kind == "code":
            rendered.append(" CODE ")
        elif kind == "rule":
            rendered.append("")
        elif kind == "math":
            rendered.append("\n".join(payload))
        elif kind == "heading":
            rendered.append(_strip_inline_code(payload))
        elif kind == "paragraph":
            rendered.append("\n".join(_strip_inline_code(ln) for ln in payload))
        elif kind == "table":
            rendered.append("\n".join(_strip_inline_code(cell) for row in payload for cell in row))
        elif kind == "quote":
            rendered.append(_render_blocks_without_code(payload))
        elif kind == "list":
            rendered.append("\n".join(_render_blocks_without_code(item) for item in payload))
    return "\n".join(rendered)


def strip_rendered_code(text: str) -> str:
    """Strip fenced code blocks and inline code spans using Practice Studio's exact rules."""
    if not isinstance(text, str) or not text:
        return text
    blocks = _parse_rendered_blocks(re.split(r"\r?\n", text))
    return _render_blocks_without_code(blocks)


def iter_learner_visible_text_fields(prob: dict[str, Any]) -> list[tuple[str, str]]:
    """Return ``(field_path, text)`` for every non-empty learner-visible prose/math field."""
    fields: list[tuple[str, str]] = []

    def _add(name: str, value: Any) -> None:
        if isinstance(value, str) and value.strip():
            fields.append((name, value))

    for key in _TOP_LEVEL_TEXT_FIELDS:
        _add(key, prob.get(key))

    for idx, step in enumerate(prob.get("steps") or []):
        if isinstance(step, dict):
            _add(f"steps[{idx}].explain", step.get("explain"))
            _add(f"steps[{idx}].group", step.get("group"))

    spec = prob.get("answerSpec") or {}
    if isinstance(spec, dict):
        for idx, opt in enumerate(spec.get("options") or []):
            if isinstance(opt, dict):
                _add(f"options[{idx}].label", opt.get("label"))
                _add(f"options[{idx}].text", opt.get("text"))

    for idx, ex in enumerate(prob.get("examples") or []):
        if isinstance(ex, dict):
            _add(f"examples[{idx}].explanation", ex.get("explanation"))

    for idx, constraint in enumerate(prob.get("constraints") or []):
        _add(f"constraints[{idx}]", constraint)

    for idx, test in enumerate(prob.get("visibleTests") or []):
        if isinstance(test, dict):
            _add(f"visibleTests[{idx}].name", test.get("name"))

    fig = prob.get("figure")
    if isinstance(fig, dict):
        for key in ("title", "note", "caption"):
            _add(f"figure.{key}", fig.get(key))
        for idx, lbl in enumerate(fig.get("labels") or []):
            if isinstance(lbl, dict):
                _add(f"figure.labels[{idx}].text", lbl.get("text"))
        for idx, mrk in enumerate(fig.get("markers") or []):
            if isinstance(mrk, dict):
                _add(f"figure.markers[{idx}].label", mrk.get("label"))
        for idx, plt in enumerate(fig.get("plots") or []):
            if isinstance(plt, dict):
                for key in ("text", "label", "expression"):
                    _add(f"figure.plots[{idx}].{key}", plt.get(key))

    return fields


def has_sentence_final_math_period(text: str, *, strip_code: bool = True) -> bool:
    """Detect a period after sentence-final math, including across closing emphasis."""
    if not isinstance(text, str) or not text.strip():
        return False
    cleaned = strip_rendered_code(text) if strip_code else text
    for match in _SENTENCE_MATH_SPAN_RE.finditer(cleaned):
        if _SENTENCE_END_PERIOD_RE.match(cleaned, match.end()):
            return True
    return False


def sentence_final_math_period_errors(
    prob: dict[str, Any],
    *,
    pid: str | None = None,
    strip_code: bool = True,
) -> list[str]:
    """Return actionable errors for learner-visible fields ending a sentence with math + period."""
    item_id = pid or str(prob.get("variantId") or prob.get("id") or "?")
    errors: list[str] = []
    for field, text in iter_learner_visible_text_fields(prob):
        if has_sentence_final_math_period(text, strip_code=strip_code):
            errors.append(
                f"[{item_id}] {field} ends a sentence with a math span followed by a period "
                "(the learner may read it as a multiplication dot); "
                "drop the period after the equation or rephrase so the sentence does not end in math."
            )
    return errors


# ---------------------------------------------------------------------------
# Choice Prompt Option Duplication Detector (07 §4)
# ---------------------------------------------------------------------------

_CHOICE_FLAW_LINE_RE = re.compile(r"^\s*Line \d+:.*$", re.MULTILINE)
_INLINE_DOLLAR_RE = re.compile(r"(?<!\\)\$[^$\n]+\$")
_CHOICE_ENUM_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?:^|[\s:;(\n])A,\s+(?!(?:and|or)\b)\S[^;\n]{0,120}?;\s*B,\s+\S"),
        "lettered option list 'A, ...; B, ...'",
    ),
    (
        re.compile(r":\s*A,\s+(?!(?:and|or)\b)\S[^,\n]{0,120}?,\s*B,\s+\S"),
        "lettered option list 'A, ..., B, ...'",
    ),
    (
        re.compile(r"(?<!\w)\(A\)\s*\S.{0,160}?(?<!\w)\(B\)\s*\S"),
        "lettered option list '(A) ... (B) ...'",
    ),
    (
        re.compile(r"(?<!\w)\(a\)\s*\S.{0,160}?(?<!\w)\(b\)\s*\S"),
        "lettered option list '(a) ... (b) ...'",
    ),
    (
        re.compile(r"(?<!\w)A\)\s+\S.{0,160}?(?<!\w)B\)\s+\S"),
        "lettered option list 'A) ... B) ...'",
    ),
    (
        re.compile(r"(?<!\w)a\)\s+\S.{0,160}?(?<!\w)b\)\s+\S"),
        "lettered option list 'a) ... b) ...'",
    ),
    (
        re.compile(r"(?:^|[\s:;(\n])A\.\s+\S.{1,160}?(?:^|[\s;.\n])B\.\s+\S"),
        "lettered option list 'A. ... B. ...'",
    ),
    (
        re.compile(r"\bOption\s+A:\s+\S.{0,160}?\bOption\s+B:\s+\S"),
        "lettered option list 'Option A: ... Option B: ...'",
    ),
    (
        re.compile(r"(?:^|[\n:;])\s*A:\s+\S.{0,160}?[\n;]\s*B:\s+\S"),
        "lettered option list 'A: ... B: ...'",
    ),
)
_CHOICE_CUE_RE = re.compile(
    r"(?:"
    r"\b(?:choose|select|pick)\s+(?:one|from|among)\s*:\s*\S"
    r"|\boptions\s*:\s*\S"
    r"|\b(?:choose|select|pick)\s+(?:the\s+)?(?:[a-z]+\s+){1,4}:\s*"
    r"(?:(?:[A-Da-d1-4][,.)\]:]|\([A-Da-d1-4]\))\s*\S|[^.;\n]+(?:;|,\s*(?:or\s+)?[^.;\n]+))"
    r")",
    re.IGNORECASE,
)


def find_choice_prompt_option_duplicates(prob: dict[str, Any]) -> list[str]:
    """Return reasons a choice problem's prompt duplicates its options (empty = clean)."""
    spec = prob.get("answerSpec") or {}
    if spec.get("type") != "choice":
        return []
    prompt = prob.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return []

    is_flaw = isinstance((prob.get("verify") or {}).get("flaw"), dict)
    prompt_body = _CHOICE_FLAW_LINE_RE.sub("", prompt) if is_flaw else prompt

    reasons: list[str] = []

    # 1. Option labels' text repeated in prompt
    prompt_norm = re.sub(r"\s+", " ", prompt_body).strip().lower()
    matched_labels: list[str] = []
    for opt in spec.get("options") or []:
        if not isinstance(opt, dict):
            continue
        label = str(opt.get("label") or "").strip()
        norm_label = re.sub(r"\s+", " ", label).lower()
        if not norm_label:
            continue
        if re.fullmatch(r"\$?\s*[-+]?\d+(?:\.\d+)?\s*\$?", norm_label):
            continue
        if " " not in norm_label and len(norm_label) < 4:
            continue
        pattern = re.escape(norm_label)
        if re.match(r"^\w", norm_label):
            pattern = r"(?<!\w)" + pattern
        if re.search(r"\w$", norm_label):
            pattern = pattern + r"(?!\w)"
        if re.search(pattern, prompt_norm):
            matched_labels.append(label)
    if len(matched_labels) >= 2:
        reasons.append(f"prompt repeats option labels {matched_labels[:3]}")

    # 2. Lettered enumeration and choice-cue patterns (outside math/code spans)
    masked = _CODE_SPAN_RE.sub(" CODE ", prompt_body)
    masked = _INLINE_DOLLAR_RE.sub(" MATH ", masked)
    for rx, desc in _CHOICE_ENUM_PATTERNS:
        if rx.search(masked):
            reasons.append(desc)
            break

    cue_match = _CHOICE_CUE_RE.search(masked)
    if cue_match:
        snippet = cue_match.group(0).strip()[:50]
        reasons.append(f"prompt lists choices after '{snippet}'")

    return list(dict.fromkeys(reasons))


# ---------------------------------------------------------------------------
# Unified Problem & Set Quality Gate Runner
# ---------------------------------------------------------------------------


def verify_quality_gates(
    prob: dict[str, Any],
    is_code: bool = False,
    rules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run G1, G2, G4, G6 on a single problem and attach `form`, `fingerprint`, and `qualityGates`."""
    active_rules = rules or QUALITY_RULES
    default_form = active_rules["G3"].get("default_form", "direct")
    if not prob.get("form"):
        prob["form"] = default_form
    prob["fingerprint"] = compute_fingerprint(prob, default_form=default_form)

    # Verification level (defaults to machine-verified)
    verif_level = prob.get("verificationLevel", "machine-verified")
    prob["verificationLevel"] = verif_level

    g1_res = check_gate_g1(prob, is_code=is_code, rules=active_rules)
    g2_res = check_gate_g2(prob, rules=active_rules)
    g4_res = check_gate_g4(prob, is_code=is_code, rules=active_rules)
    g6_res = check_gate_g6(prob, is_code=is_code, rules=active_rules)

    gates_report = {
        "G1": g1_res,
        "G2": g2_res,
        "G4": g4_res,
        "G6": g6_res,
        "antiLeak": check_gate_anti_leak(prob, is_code=is_code, rules=active_rules),
        "verificationLevel": verif_level,
        "weakDistractors": g4_res.get("weakDistractors", 0),
    }
    prob["qualityGates"] = gates_report
    return gates_report


def generate_with_quality_retries(
    build_set_fn: Callable[[int], tuple[list[dict[str, Any]], int | None]],
    base_seed: int,
    rules: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Execute `build_set_fn(seed)` with up to `max_retries` (12) on QualityError.

    If all retries fail, raises QualityError reporting which gate failed most often.
    Never silently lowers quality thresholds.
    """
    active_rules = rules or QUALITY_RULES
    max_retries = active_rules.get("GENERATION", {}).get("max_retries", 12)
    gate_failures: Counter[str] = Counter()
    last_error: QualityError | None = None

    for attempt in range(max_retries):
        current_seed = base_seed + attempt * 9973
        try:
            problems, available_forms_count = build_set_fn(current_seed)
            g3_res = check_gate_g3_set(
                problems,
                available_forms_count=available_forms_count,
                rules=active_rules,
            )
            for p in problems:
                p.setdefault("qualityGates", {})["G3"] = {
                    "passed": True,
                    "fingerprint": p.get("fingerprint"),
                    "maxAllowedPerFingerprint": g3_res["maxAllowedPerFingerprint"],
                }
            return problems
        except QualityError as exc:
            gate_failures[exc.gate] += 1
            last_error = exc

    most_common_gate, most_common_count = gate_failures.most_common(1)[0]
    breakdown = ", ".join(f"{g}: {c} ครั้ง" for g, c in gate_failures.most_common())
    raise QualityError(
        most_common_gate,
        last_error.problem_id if last_error else "SET",
        f"ลองสุ่ม seed ใหม่ครบ {max_retries} ครั้งแล้วยังไม่ผ่าน Quality Gate "
        f"(ด่านที่ตกบ่อยสุดคือ {most_common_gate} [{most_common_count}/{max_retries} ครั้ง]; สถิติรวม: {breakdown}) — "
        f"สาเหตุล่าสุด: {last_error.reason if last_error else 'Unknown'}",
        details={"gateFailures": dict(gate_failures), "maxRetries": max_retries},
    )
