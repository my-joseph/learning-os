# -*- coding: utf-8 -*-
"""
Pre-output verification for Math drill problems. Nothing is written to disk unless every check passes.

Checks per problem:
 1. Mathematical correctness
    - every step `val` equals verify.source; every step `eq` pair is equal (SymPy)
    - answerSpec value equals verify.source (complex / number / expression), or verify.tuple (tuple)
    - find-the-flaw: lines before `firstWrong` equal the source, the flawed line does NOT
 2. Checker round-trip: check_answer(answerSpec, answerPlain) must return "correct"
 3. Render safety (Zero Unrendered Syntax): no Markdown (**, __, backticks), no [[ID]] tokens,
    no \\displaystyle, no Thai text, balanced $ delimiters, all references resolvable.
"""

import re

from math_engine.answer_check import _intervals_equal, check_answer, is_equal, is_omission_trap, parse_interval, to_expr
from math_engine.latex_guard import find_bare_words
from quality_rules import (
    HINT_FIELDS,
    QualityError,
    answer_targets,
    check_gate_g3_set,
    hint_has_token,
    verify_quality_gates,
)

BANNED = [
    (re.compile(r"\*\*"), "Markdown bold (**)"),
    (re.compile(r"__"), "Markdown underscore emphasis (__)"),
    (re.compile(r"`"), "Markdown code backtick"),
    (re.compile(r"\[\[[^\]]*\]\]"), "raw [[ID]] token"),
    (re.compile(r"\\displaystyle"), "\\displaystyle (block mode already uses display style)"),
    (re.compile(r"[\u0E00-\u0E7F]"), "non-English (Thai) text"),
]
TEXT_FIELDS = ["prompt", "checkpointHint", "context", "inputHint", "category"]
LATEX_FIELDS = ["display", "answerDisplay"]

_HYGIENE_TEXT_FIELDS = ("prompt", "context", "checkpointHint", "inputHint")
_HYGIENE_PROTECTED = ("text", "textrm", "textbf", "textit", "mathrm", "mbox", "hbox")
_HYGIENE_FRAC_COMMANDS = ("frac", "dfrac", "tfrac")


def _balanced_group(text: str, start: int) -> tuple[str | None, int]:
    """Return the contents and end offset of a TeX group beginning at ``start``."""
    if start >= len(text) or text[start] != "{":
        return None, start
    depth = 1
    i = start + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i], i + 1
        i += 1
    return None, len(text)


def _protected_tex_ranges(text: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for match in re.finditer(r"\\([A-Za-z]+)\s*\{", text):
        if match.group(1) not in _HYGIENE_PROTECTED:
            continue
        begin = match.end() - 1
        _, end = _balanced_group(text, begin)
        if end > begin and text[end - 1 : end] == "}":
            ranges.append((begin, end))
    return ranges


def _outside_protected(text: str) -> str:
    chars = list(text)
    for begin, end in _protected_tex_ranges(text):
        for i in range(begin, end):
            chars[i] = " "
    return "".join(chars)


def _inline_math_spans(text: str) -> list[str]:
    spans: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] != "$":
            i += 1
            continue
        start = i + 1
        i = start
        while i < len(text):
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == "$":
                spans.append(text[start:i])
                i += 1
                break
            i += 1
    return spans


def _tex_hygiene_errors(text: str) -> list[str]:
    errors: list[str] = []
    # Braces and left/right are structural and include protected prose groups.
    stack: list[int] = []
    left_right = 0
    i = 0
    while i < len(text):
        if text[i] == "\\":
            command = re.match(r"\\([A-Za-z]+)", text[i:])
            if command:
                name = command.group(1)
                if name == "left":
                    left_right += 1
                elif name == "right":
                    left_right -= 1
                i += len(command.group(0))
                continue
            i += 2
            continue
        if text[i] == "{":
            stack.append(i)
        elif text[i] == "}":
            if stack:
                stack.pop()
            else:
                errors.append("unbalanced_braces")
        i += 1
    if stack:
        errors.append("unbalanced_braces")
    if left_right:
        errors.append("unbalanced_left_right")

    # Normalize protected unit labels for the unit allowlist while retaining the
    # protected masking used by the operator checks.
    unit_text = re.sub(r"\\(?:text|mathrm)\s*\{(m|km|cm|mm|ft|mi|rad|mol|g|kg|h|s|L)\}", r"\1", text)
    outside = _outside_protected(unit_text)
    # Locate fraction arguments structurally; this also catches unbraced/malformed args.
    for match in re.finditer(r"\\(frac|dfrac|tfrac)\b", outside):
        pos = match.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
        num, pos = _balanced_group(text, pos)
        if num is None:
            errors.append("frac_slash_arg")
            continue
        while pos < len(text) and text[pos].isspace():
            pos += 1
        den, _ = _balanced_group(text, pos)
        if den is None:
            errors.append("frac_slash_arg")
            continue
        for arg in (num, den):
            top = _outside_protected(arg)
            # Slashes in braced scripts are fractional exponents, not division.
            top = re.sub(r"\^\s*\{(?:[^{}]|\{[^{}]*\})*\}", "", top)
            top = re.sub(r"_\s*\{(?:[^{}]|\{[^{}]*\})*\}", "", top)
            if "/" in top:
                errors.append("frac_slash_arg")
                break

    # Remove allowed fractional exponents and recognized unit/rate spellings before
    # checking the two raw operator rules.
    operators = outside
    operators = re.sub(r"(?:\^|_)\s*\{(?:[^{}]|\{[^{}]*\})*\}", "", operators)
    operators = re.sub(r"(?:\\text|\\mathrm)\s*\{[^{}]*\}\s*/\s*(?:\\text|\\mathrm)\s*\{[^{}]*\}", "", operators)
    operators = re.sub(
        r"(?:\$|m|km|cm|mm|ft|mi|rad|mol|g|kg)/(?:h|s|L|cm|m|cm\^\{?3\}?|m\^\{?3\}?|s\^\{?2\}?)",
        "",
        operators,
    )
    if re.search(r"\^\s*\{\s*\*\s*\}", outside):
        operators = re.sub(r"\^\s*\{\s*\*\s*\}", "", operators)
    if re.search(r"\*", operators):
        errors.append("raw_asterisk")
    if re.search(r"/", operators):
        errors.append("raw_slash")
    if re.search(r"(?:\^|_)\s*(?:[+-]\s*[A-Za-z0-9]|\d{2,})", outside):
        errors.append("unbraced_script")
    return list(dict.fromkeys(errors))


def _latex_hygiene_fields(prob: dict):
    for field in _HYGIENE_TEXT_FIELDS:
        value = prob.get(field)
        if isinstance(value, str):
            for span in _inline_math_spans(value):
                yield field, span
    for field in ("display", "answerDisplay"):
        if isinstance(prob.get(field), str):
            yield field, prob[field]
    spec = prob.get("answerSpec") or {}
    if isinstance(spec.get("display"), str):
        yield "answerSpec.display", spec["display"]
    for idx, option in enumerate(spec.get("options") or []):
        if not isinstance(option, dict):
            continue
        if isinstance(option.get("label"), str):
            for span in _inline_math_spans(option["label"]):
                yield f"answerSpec.options[{idx}].label", span
        for key in ("latex", "display"):
            if isinstance(option.get(key), str):
                yield f"answerSpec.options[{idx}].{key}", option[key]
    for idx, step in enumerate(prob.get("steps") or []):
        if not isinstance(step, dict):
            continue
        if isinstance(step.get("explain"), str):
            for span in _inline_math_spans(step["explain"]):
                yield f"steps[{idx}].explain", span
        if isinstance(step.get("latex"), str):
            yield f"steps[{idx}].latex", step["latex"]
        work = step.get("work")
        if isinstance(work, list):
            for line_idx, line in enumerate(work):
                if isinstance(line, str) and line.strip():
                    yield f"steps[{idx}].work[{line_idx}]", line


def latex_hygiene_errors(prob: dict) -> list[str]:
    """Return deterministic ``field: rule`` errors for Math LaTeX notation."""
    if any(prob.get(f) for f in ("codeType", "codeSnippet", "workspaceFile", "starterCode", "solutionCode")):
        return []
    if (prob.get("answerSpec") or {}).get("type") in {"code_output", "predict_output", "line_number", "find_bug"}:
        return []
    found = []
    for field, text in _latex_hygiene_fields(prob):
        for rule in _tex_hygiene_errors(text):
            found.append(f"{field}: {rule}")
    return list(dict.fromkeys(found))


def check_latex_hygiene(prob: dict, pid: str | None = None) -> None:
    errors = latex_hygiene_errors(prob)
    if errors:
        prefix = f"[{pid or prob.get('id', '?')}] "
        raise VerificationError(prefix + "; ".join(errors))


class VerificationError(AssertionError):
    pass


def _number_tokens(text: str) -> set[float]:
    """Every integer or decimal literal in `text` (2, 2.5, .5), as floats."""
    return {float(t) for t in re.findall(r"(?<![\w.])\d*\.?\d+(?![\w.])", text)}


def _has_number(value, numbers: set[float]) -> bool:
    try:
        target = float(value)
    except (TypeError, ValueError):
        return False
    return any(abs(target - n) < 1e-9 for n in numbers)


def hint_leaks(p: dict) -> list[tuple[str, dict]]:
    """[(field, {"kind", "hint"})] for each hint field (`HINT_FIELDS`) that contains an answer as a whole token.
    There is no allowlist: 1, i, -1, -i and oo leak like any other answer. Targets and token boundaries are the shared
    `quality_rules.answer_targets` and `quality_rules.hint_has_token`, the same ones `check_gate_anti_leak` uses."""
    targets = answer_targets(p)
    spec = p.get("answerSpec") or {}
    found: list[tuple[str, dict]] = []
    for field in HINT_FIELDS:
        hint = p.get(field) or spec.get(field) or ""
        if not isinstance(hint, str) or not hint.strip():
            continue
        for kind, text in dict.fromkeys(targets):
            if hint_has_token(hint, text):
                found.append((field, {"kind": kind, "hint": hint}))
                break
    return found


def _fail(pid, msg):
    raise VerificationError(f"[{pid}] {msg}")


def check_text_safety(pid, label, text, is_latex=False):
    if not isinstance(text, str):
        return
    for rx, what in BANNED:
        if is_latex and what.startswith("Markdown underscore"):
            continue  # LaTeX subscripts may legitimately contain __ only in odd cases; skip
        if rx.search(text):
            _fail(pid, f"{label} contains {what}: {text[:120]}")
    delimiters = text.replace("\\$", "")  # an escaped \$ is a currency sign, not a math delimiter
    if not is_latex:
        if delimiters.count("$") % 2 != 0:
            _fail(pid, f"{label} has unbalanced $ delimiters: {text[:120]}")
    else:
        if "$" in delimiters:
            _fail(pid, f"{label} is a LaTeX field and must not contain $ delimiters: {text[:120]}")
        bare = find_bare_words(text)
        if bare:
            _fail(
                pid,
                f"{label} contains bare English words {bare} inside LaTeX; wrap prose in \\text{{...}}: {text[:120]}",
            )


def verify_problem(p, id_map=None, rules=None):
    pid = p.get("id", p.get("templateKey", "?"))
    v = p.get("verify", {})
    spec = p["answerSpec"]
    t = spec["type"]
    vars_list = spec.get("variables") or p.get("variables") or ["x"]
    interval_src = None
    src = None
    if "source" in v:
        if t == "interval":
            try:
                interval_src = parse_interval(str(v["source"]), variables=spec.get("variables"))
            except (TypeError, ValueError) as exc:
                _fail(pid, f"invalid interval verify.source: {exc}")
        else:
            src = to_expr(v["source"], variables=vars_list)

    # 1. Steps
    if not p.get("steps"):
        _fail(pid, "no solution steps")
    checked = 0
    has_machine_tags = any(("val" in st or "eq" in st) for st in p["steps"])
    for i, st in enumerate(p["steps"], 1):
        if "val" in st:
            if interval_src is not None:
                try:
                    step_set = parse_interval(str(st["val"]), variables=spec.get("variables"))
                except (TypeError, ValueError) as exc:
                    _fail(pid, f"step {i} has invalid interval value {st['val']!r}: {exc}")
                if not _intervals_equal(step_set, interval_src):
                    _fail(pid, f"step {i} interval {st['val']} != source {v['source']}")
                checked += 1
            else:
                if src is None:
                    _fail(pid, f"step {i} has val but problem has no verify.source")
                if not is_equal(to_expr(st["val"], variables=vars_list), src, variables=vars_list):
                    _fail(pid, f"step {i} value {st['val']} != source {v['source']}")
                checked += 1
        if "eq" in st:
            lhs, rhs = st["eq"]
            if not is_equal(to_expr(lhs, variables=vars_list), to_expr(rhs, variables=vars_list), variables=vars_list):
                _fail(pid, f"step {i} equality fails: {lhs} != {rhs}")
            checked += 1
        check_text_safety(pid, f"step {i} explain", st["explain"])
        check_text_safety(pid, f"step {i} latex", st["latex"], is_latex=True)
    if ("source" in v or has_machine_tags) and checked == 0:
        _fail(pid, "no step carries a machine check (val / eq)")

    # 2. Answer vs source
    if t in ("complex", "number", "expression") and src is not None:
        if not is_equal(
            to_expr(spec["value"], spec.get("variables")), src, spec.get("variables") if t == "expression" else None
        ):
            _fail(pid, f"answer {spec['value']} != source {v['source']}")
    elif t == "interval" and interval_src is not None:
        try:
            answer_set = parse_interval(str(spec["value"]), variables=spec.get("variables"))
        except (TypeError, ValueError) as exc:
            _fail(pid, f"invalid interval answer: {exc}")
        if not _intervals_equal(answer_set, interval_src):
            _fail(pid, f"interval answer {spec['value']} != source {v['source']}")
    elif t == "tuple":
        exprs = [to_expr(e, variables=vars_list) for e in v["tuple"]]
        for got, want in zip(spec["values"], exprs):
            if not is_equal(to_expr(got, variables=vars_list), want, variables=vars_list):
                _fail(pid, f"tuple component {got} != {want}")
    elif t == "vector":
        expected_comps = spec.get("components") or spec.get("values") or []
        if "vector" in v:
            v_comps = [to_expr(e, variables=vars_list) for e in v["vector"]]
            for got, want in zip(expected_comps, v_comps):
                if not is_equal(to_expr(got, variables=vars_list), want, variables=vars_list):
                    _fail(pid, f"vector component {got} != {want}")
        elif src is not None:
            v_mat = to_expr(src)
            for i, got in enumerate(expected_comps):
                if not is_equal(to_expr(got, variables=vars_list), v_mat[i], variables=vars_list):
                    _fail(pid, f"vector component {got} != {v_mat[i]}")
    elif t == "choice" and "flaw" in v:
        fl = v["flaw"]
        k = fl["firstWrong"]
        for idx, val in enumerate(fl["values"], 1):
            if val is None:
                continue
            same = is_equal(to_expr(val, variables=vars_list), src, variables=vars_list)
            if idx < k and not same:
                _fail(pid, f"flaw line {idx} should be correct")
            if idx == k and same:
                _fail(pid, f"flaw line {idx} is supposed to be wrong but equals the source")
        if str(k) != str(spec["correct"]):
            _fail(pid, "choice answer does not match firstWrong")

    # 3. Checker round-trip
    res = check_answer(spec, p["answerPlain"])
    if res["verdict"] != "correct":
        _fail(pid, f"checker rejects canonical answer {p['answerPlain']!r}: {res}")

    # 4. Render safety
    for f in TEXT_FIELDS:
        check_text_safety(pid, f, p.get(f))
    for f in LATEX_FIELDS:
        check_text_safety(pid, f, p.get(f), is_latex=True)
    if spec.get("display"):
        check_text_safety(pid, "answerSpec.display", spec.get("display"), is_latex=True)
    for o_idx, opt in enumerate(spec.get("options") or [], 1):
        if isinstance(opt, dict):
            if opt.get("latex"):
                check_text_safety(pid, f"option {o_idx} latex", opt.get("latex"), is_latex=True)
            if opt.get("display"):
                check_text_safety(pid, f"option {o_idx} display", opt.get("display"), is_latex=True)
    for ref in p.get("references", []):
        if id_map is not None and ref not in id_map:
            _fail(pid, f"reference {ref} not found in id_map.json")

    # 5. Anti-leakage: no learner-visible hint may contain the answer
    for field, leaked in hint_leaks(p):
        _fail(pid, f"{field} leaks the answer ({leaked['kind']}): {leaked['hint']!r}")

    # 6. Trap derivation verification
    trap_kind = p.get("trapKind")
    if trap_kind == "selection":
        # Form selects an option or line number; derivation is exempt
        pass
    elif "trapDerivation" in p and p["trapDerivation"] is not None:
        td = str(p["trapDerivation"]).strip()
        # Trap derivation must express an operational misconception, not a raw numeric literal
        if re.match(r"^-?\d+(\.\d+)?$", td):
            raise QualityError(
                "G4",
                pid,
                f"trapDerivation '{td}' is purely numeric. It must express an operational derivation of student error, or set trapKind='selection'.",
            )
        tv = v.get("trapValue")
        if tv is None:
            raise QualityError("G4", pid, f"trapDerivation '{td}' present but verify.trapValue is missing")
        if spec.get("type") == "interval":
            td_set = parse_interval(td, variables=spec.get("variables"))
            tv_set = parse_interval(str(tv), variables=spec.get("variables"))
            if not _intervals_equal(td_set, tv_set):
                raise QualityError(
                    "G4", pid, f"trapDerivation '{td}' evaluates to {td_set} != trapValue '{tv}' ({tv_set})"
                )
        else:
            td_expr = to_expr(td, variables=vars_list, trusted=True)
            tv_expr = to_expr(tv, variables=vars_list, trusted=True)
            if not is_equal(td_expr, tv_expr, variables=vars_list):
                raise QualityError(
                    "G4", pid, f"trapDerivation '{td}' evaluates to {td_expr} != trapValue '{tv}' ({tv_expr})"
                )

        # Gate: trapDerivation must not consist purely of numbers absent from prompt.
        # Template sends trapGivens (numbers in prompt used in derivation), and gate verifies
        # that derivation contains at least 2 distinct givens. trapKind="selection" is exempt.
        if p.get("trapKind") != "selection":
            if "trapGivens" in p and p["trapGivens"] is not None:
                givens = p["trapGivens"]
                prompt_text = str(p.get("prompt", ""))
                # Formula constants (07 §4 `constants`) are part of the method and need not be stated.
                constant_strs = {str(v) for v in (p.get("constants") or {}).values()}
                # Compare by value so decimals count: `\b\d+\b` split 2.5 into 2 and 5, and "3.0" != "3".
                prompt_nums = _number_tokens(re.sub(r"(?<=\d),(?=\d{3}\b)", "", prompt_text))
                constant_nums = _number_tokens(" ".join(constant_strs))
                for g in givens:
                    if str(g) in prompt_text or str(g) in constant_strs:
                        continue
                    if not _has_number(g, prompt_nums | constant_nums):
                        raise QualityError("G4", pid, f"trapGiven '{g}' does not appear in prompt: {prompt_text}")
                td_nums = _number_tokens(td)
                matched_givens = {str(g) for g in givens if _has_number(g, td_nums)}
                # An omission trap (only some of the solution_set values) is a strict subset of the answer, so it
                # need not combine 2 givens (same exemption as validate_ai_problem_contract).
                if len(matched_givens) < 2 and not is_omission_trap(p.get("answerSpec") or {}, tv):
                    raise QualityError(
                        "G4",
                        pid,
                        f"trapDerivation '{td}' must contain at least 2 distinct givens from trapGivens ({givens}), found {len(matched_givens)}: {matched_givens}",
                    )
            else:
                is_c01_or_c12 = any(
                    isinstance(ref, str) and (ref.startswith("MTH-T01-C01") or ref.startswith("MTH-T01-C12"))
                    for ref in p.get("references", [])
                )
                if is_c01_or_c12:
                    raise QualityError("G4", pid, "Templates in C01 and C12 must provide 'trapGivens'")
    else:
        import logging

        logging.getLogger("math_engine.verify").warning(f"[{pid}] Template form has no trapDerivation field")

    # 7. Quality Gates (G1, G2, G4)
    verify_quality_gates(p, is_code=False, rules=rules)
    return True


def verify_set(problems, id_map=None, available_forms_count=None, rules=None):
    """Verify all problems in a drill set (including G1, G2, G4) plus set-level G3 deduplication."""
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


def verify_tags(tags):
    for t in tags:
        check_text_safety("mistakeTags", t["id"], t["label"])
        if "," in t["name"]:
            raise VerificationError(f"Notion multi-select name cannot contain commas: {t['name']}")
        check_text_safety("mistakeTags", t["id"] + ".name", t["name"])
