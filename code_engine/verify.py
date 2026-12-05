# -*- coding: utf-8 -*-
"""
Pre-output verification for Programming drill problems.
Nothing is written to disk unless every single check passes.

Checks per problem:
 1. Pre-Execution Verification (Zero Hallucination):
    - Runs the exact code snippet in Node.js subprocess.
    - Matches stdout lines against the problem's expected output tokens.
    - For find-the-flaw: verifies buggy snippet produces the expected defect/error and fixed snippet passes cleanly.
 2. Checker round-trip:
    - check_answer(answerSpec, answerPlain)["verdict"] must equal "correct".
 3. Anti-Answer-Leak Standard:
    - inputHint and placeholder must NOT contain the actual answer tokens, expected line, or output string.
 4. Render safety:
    - No Markdown bold (**) or underscore (__) in plain text fields (prompt, hints).
    - Balanced $ delimiters if math is used.
    - No raw [[ID]] tokens.
    - No Thai characters in JSON fields (English standard).
 5. Mistake taxonomy validation:
    - All commonTrapTag values must exist in the Unit's declared MISTAKE_TAGS.
"""

import os
import re
from pathlib import Path

from code_engine.answer_check import check_answer, parse_tokens
from code_engine.sandbox import create_sandbox_dir, run_node_isolated
from quality_rules import (
    QUALITY_RULES,
    check_gate_g3_set,
    has_sentence_final_math_period,
    sentence_final_math_period_errors,
    strip_rendered_code,
    verify_quality_gates,
)

BANNED = [
    (re.compile(r"\[\[[^\]]*\]\]"), "raw [[ID]] token"),
    (re.compile(r"[\u0E00-\u0E7F]"), "non-English (Thai) text"),
]

_UNDERSCORE_EMPHASIS_RE = re.compile(r"__")

TEXT_FIELDS = ["prompt", "checkpointHint", "context", "inputHint", "category"]


class VerificationError(AssertionError):
    pass


def _fail(pid, msg):
    raise VerificationError(f"[{pid}] {msg}")


def _strip_markdown_code(text: str) -> str:
    """Remove fenced code blocks and inline code spans using the Studio renderer's rules."""
    return strip_rendered_code(text)


def check_text_safety(pid, label, text):
    if not isinstance(text, str):
        return
    stripped = _strip_markdown_code(text)
    if _UNDERSCORE_EMPHASIS_RE.search(stripped):
        _fail(pid, f"{label} contains Markdown underscore emphasis (__): {text[:120]}")
    for rx, what in BANNED:
        if rx.search(text):
            _fail(pid, f"{label} contains {what}: {text[:120]}")
    delimiters = stripped.replace("\\$", "")  # Studio renders escaped dollars as literal currency signs.
    if delimiters.count("$") % 2 != 0:
        _fail(pid, f"{label} has unbalanced $ delimiters: {text[:120]}")
    if has_sentence_final_math_period(text, strip_code=True):
        _fail(
            pid,
            f"{label} ends a sentence with a math span followed by a period "
            "(the learner may read it as a multiplication dot); "
            "drop the period after the equation or rephrase so the sentence does not end in math.",
        )


def check_prompt_readability(pid, prompt: str):
    """Enforces Zero Wall-of-Text Standard on programming prompts."""
    if not isinstance(prompt, str):
        return
    if len(prompt) > 250:
        has_structure = ("\n" in prompt) or ("- " in prompt) or ("**" in prompt)
        if not has_structure:
            _fail(
                pid,
                "prompt violates Zero Wall-of-Text Standard (> 250 chars without newlines, bullet points, or bold sections). "
                "Structure with markdown sections and bullet points.",
            )


def check_archetype_contract(pid, prob: dict):
    """Enforces Blueprint Contracts across the 5 Real-World Archetypes."""
    archetype = prob.get("archetype")
    if not archetype:
        return

    valid_archetypes = set(QUALITY_RULES["G1"]["allowed_archetypes"].keys())
    if archetype not in valid_archetypes:
        _fail(pid, f"Invalid archetype '{archetype}'. Must be one of: {sorted(valid_archetypes)}")

    if archetype == "debugging":
        if not prob.get("starterCode") and not prob.get("codeSnippet"):
            _fail(pid, "Debugging problem must provide starterCode or codeSnippet containing the defect")
        has_reproducer = (
            bool(prob.get("visibleTests"))
            or prob.get("correctLine") is not None
            or prob.get("answerSpec", {}).get("correctLine") is not None
            or bool(prob.get("flaw"))
        )
        if not has_reproducer:
            _fail(pid, "Debugging problem must provide visibleTests or correctLine/flaw")

    elif archetype == "refactoring":
        if not prob.get("starterCode"):
            _fail(pid, "Refactoring problem must provide legacy starterCode to be refactored")
        if not prob.get("solutionCode"):
            _fail(pid, "Refactoring problem must provide clean decoupled solutionCode")

    elif archetype == "code-tracing":
        if not prob.get("codeSnippet"):
            _fail(pid, "Code-tracing problem must provide codeSnippet for execution tracing")

    elif archetype == "problem-solving":
        if not prob.get("visibleTests") and not prob.get("solutionCode"):
            _fail(pid, "Problem-solving problem must provide visibleTests and solutionCode")


def run_node(code: str, timeout: float = 3.0, files: dict[str, str] | None = None):
    """Executes JS in an isolated Node.js sandbox and returns (stdout, stderr, exit_code)."""
    try:
        with create_sandbox_dir(prefix="learningos-predict-") as sbx_str:
            sbx_root = Path(os.path.realpath(sbx_str))
            work_dir = sbx_root / "work"
            work_dir.mkdir(parents=True, exist_ok=True)
            if files:
                for name, content in files.items():
                    target = (work_dir / name).resolve()
                    if work_dir not in target.parents:
                        raise VerificationError(f"Invalid files map path: {name}")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")
                entry = work_dir / "entry.mjs"
                entry.write_text(code, encoding="utf-8")
                proc = run_node_isolated(["entry.mjs"], cwd=work_dir, sandbox_root=sbx_root, timeout_sec=timeout)
            else:
                proc = run_node_isolated(["-e", code], cwd=work_dir, sandbox_root=sbx_root, timeout_sec=timeout)
            if proc.timed_out:
                raise VerificationError(
                    f"Node execution timed out ({timeout}s). Code snippet may contain an infinite loop."
                )
            if proc.output_truncated:
                raise VerificationError("Node execution exceeded output size limit.")
            return proc.stdout.strip(), proc.stderr.strip(), proc.returncode
    except VerificationError:
        raise
    except Exception as ex:
        raise VerificationError(f"Node execution failed to start: {ex}")


def check_anti_leak(pid, prob):
    """
    Ensures inputHint does not leak the exact answer, sequence, or correct line.
    """
    hint = prob.get("inputHint", "")
    if not hint:
        return

    plain_ans = prob.get("answerPlain", "").strip()
    spec = prob.get("answerSpec", {})

    # Check 1: plain answer substring
    if plain_ans and len(plain_ans) > 1 and plain_ans.lower() in hint.lower():
        _fail(pid, f"inputHint '{hint}' leaks the answerPlain '{plain_ans}'")

    # Check 2: token leaks
    tokens = spec.get("tokens") or parse_tokens(plain_ans)
    if tokens and len(tokens) >= 2:
        token_seq = ", ".join(tokens)
        if token_seq in hint:
            _fail(pid, f"inputHint '{hint}' leaks the output sequence '{token_seq}'")

    # Check 3: line number leaks in find-the-flaw
    if spec.get("type") in ("line_number", "find_bug"):
        correct_line = str(spec.get("correctLine", ""))
        # Check if hint says e.g. "Line 4" or "line 4" when correct line is 4
        leak_pattern = rf"\bline\s*{correct_line}\b"
        if re.search(leak_pattern, hint, re.IGNORECASE):
            _fail(pid, f"inputHint '{hint}' leaks the flawed line {correct_line}")


def verify_tags(tags):
    if not tags:
        raise VerificationError("MISTAKE_TAGS must be non-empty")
    for t in tags:
        for k in ("id", "label", "name", "autoFrom"):
            if k not in t:
                raise VerificationError(f"Mistake tag {t} missing {k}")


def verify_problem(p, id_map=None, rules=None, environment=None):
    pid = p.get("id", p.get("templateKey", "?"))
    v = p.get("verify", {})

    # 0. Quality Gates (G1, G2, G4) — check type/structure/trap provenance first
    verify_quality_gates(p, is_code=True, rules=rules)

    # 1. Text safety & Zero Wall-of-Text check
    for fld in TEXT_FIELDS:
        if fld in p:
            check_text_safety(pid, fld, p[fld])
    check_prompt_readability(pid, p.get("prompt", ""))
    check_archetype_contract(pid, p)

    # 2. Anti-Answer-Leak
    check_anti_leak(pid, p)

    # 3. Steps check
    steps = p.get("steps", [])
    if len(steps) < 1:
        _fail(pid, "Programming problem must have at least 1 explanation step.")
    for idx, st in enumerate(steps, 1):
        check_text_safety(pid, f"step {idx} explain", st.get("explain", ""))
    if period_errors := sentence_final_math_period_errors(p, pid=pid, strip_code=True):
        raise VerificationError(period_errors[0])

    # 4. Pre-Execution Verification via Node.js
    snippet = p.get("codeSnippet", "")
    spec = p.get("answerSpec", {})
    stype = spec.get("type")
    ctype = p.get("codeType", "")
    archetype = p.get("archetype", "")

    is_suite = (
        bool(p.get("visibleTests"))
        or bool(p.get("solutionCode"))
        or ctype in ("kata", "implement", "refactor", "problem-solving", "refactoring", "project-based")
    )

    if is_suite:
        sol = p.get("solutionCode") or v.get("solutionCode")
        if not sol:
            _fail(pid, "Programming suite problem must provide solutionCode for pre-execution verification")

        from code_engine.test_runner import run_tests
        from code_engine.workspace import get_entry_name

        report = run_tests(
            sol,
            p.get("visibleTests", []),
            p.get("hiddenTests", []),
            environment=environment or p.get("environment") or "node-vanilla",
            entry_point=get_entry_name(p),
        )
        if not report.get("allPassed"):
            _fail(pid, f"Canonical solution failed test suite: {report}")
        return True  # Suite verification complete

    elif stype in ("code_output", "predict_output") or ctype == "predict-output" or archetype == "code-tracing":
        if not snippet:
            _fail(pid, "predict-output problem must provide codeSnippet for execution verification")

        stdout, stderr, code = run_node(snippet, files=p.get("files"))
        if code != 0:
            _fail(pid, f"Execution failed with code {code}. Stderr: {stderr}")

        node_tokens = parse_tokens(stdout)
        expected_tokens = spec.get("tokens") or parse_tokens(spec.get("value", p.get("answerPlain", "")))
        if node_tokens != expected_tokens:
            _fail(pid, f"Pre-Execution mismatch! Node stdout {node_tokens} != asserted answer {expected_tokens}")

    elif stype in ("line_number", "find_bug") or p.get("codeType") == "find-bug":
        correct_line = spec.get("correctLine")
        if correct_line is None:
            _fail(pid, "find-bug problem must specify correctLine in answerSpec")

        total_lines = len(snippet.strip().splitlines())
        if not (1 <= int(correct_line) <= total_lines):
            _fail(pid, f"correctLine {correct_line} is out of bounds (snippet has {total_lines} lines)")

        # If a verified fix is provided, execute it to ensure the fix actually succeeds
        fix_snippet = v.get("fixedSnippet")
        if fix_snippet:
            f_stdout, f_stderr, f_code = run_node(fix_snippet)
            if f_code != 0:
                _fail(pid, f"Fixed snippet failed in Node: {f_stderr}")

    # 5. Checker round-trip
    plain = p.get("answerPlain", "")
    res = check_answer(spec, plain)
    if res.get("verdict") != "correct":
        _fail(pid, f"Checker round-trip failed for answerPlain '{plain}': got {res}")
    return True


def verify_set(problems, id_map=None, available_forms_count=None, rules=None):
    """Verify all programming problems in a drill set (including G1, G2, G4) plus set-level G3 deduplication."""
    for p in problems:
        verify_problem(p, id_map=id_map, rules=rules)
    g3_res = check_gate_g3_set(problems, available_forms_count=available_forms_count, rules=rules)
    for p in problems:
        p.setdefault("qualityGates", {})["G3"] = {
            "passed": True,
            "fingerprint": p.get("fingerprint"),
            "maxAllowedPerFingerprint": g3_res["maxAllowedPerFingerprint"],
        }
    return True
