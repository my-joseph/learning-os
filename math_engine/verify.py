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
from quality_rules import QualityError, check_gate_g3_set, verify_quality_gates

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


HINT_FIELDS = ("inputHint", "checkpointHint", "placeholder")


def _answer_targets(p: dict) -> list[tuple[str, str]]:
    """(kind, text) answer strings a hint must not contain. A choice answer is its correct option's own text;
    its letter or id is never matched (an article in prose is not a leak)."""
    spec = p.get("answerSpec") or {}
    out: list[tuple[str, str]] = []
    if spec.get("type") == "choice":
        correct = str(spec.get("correct") or p.get("answerPlain") or "").strip()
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
        ("answerPlain", p.get("answerPlain")),
        ("answerDisplay", p.get("answerDisplay")),
    ):
        if val is not None:
            out.append((kind, str(val).strip()))
    accepted = spec.get("accepted")
    if isinstance(accepted, (list, tuple)):
        out += [("answerSpec.accepted", str(a).strip()) for a in accepted if a is not None]
    return [(k, t) for k, t in out if t and t != "choice"]


def hint_leaks(p: dict) -> list[tuple[str, dict]]:
    """[(field, {"kind", "hint"})] for each hint field (`HINT_FIELDS`) that contains an answer as a whole token.
    There is no allowlist: 1, i, -1, -i and oo leak like any other answer. An answer is a whole token unless
    it sits inside a larger one: after a letter, digit, `_`, `.` or `^`, or in a script brace (`x^{2}`, `a_{2}`), or
    before a letter, digit or `_`. So `x^2`, `x^{-1}`, `a_2`, `0.5` pass; `\\boxed{2}`, `{2}`, `\\text{2}`, `$2$` leak."""
    targets = _answer_targets(p)
    spec = p.get("answerSpec") or {}
    found: list[tuple[str, dict]] = []
    for field in HINT_FIELDS:
        hint = p.get(field) or spec.get(field) or ""
        if not isinstance(hint, str) or not hint.strip():
            continue
        for kind, text in dict.fromkeys(targets):
            if re.search(r"(?<![0-9a-zA-Z_.^])(?<![\^_]\{)" + re.escape(text) + r"(?![0-9a-zA-Z_])", hint):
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
