# -*- coding: utf-8 -*-
"""Math Variant Bank: gated AI variant bank storage, uniqueness checks, and coverage reporting.

Bank files live at ``drills/variants/<UNIT_CODE>.json`` (override with ``VARIANTS_DIR``):

    {
      "unitCode": "MTH-T01-C04",
      "variants": [
        {
          "variantId": "VAR-MTH-T01-C04-<archetypeKey>-01",
          "sourceArchetype": "<archetypeKey>",
          "parentDrillId": "<DRILL_ID>",
          "parentProblemId": "<QID>",
          ...full math problem schema (content only, never learner state)...
        }
      ]
    }

Every variant passes all single-problem gates from ``math_engine.ai_drill_ingest``
plus a non-copy uniqueness gate against existing drills and other variants of the
same archetype.
"""

from __future__ import annotations

import argparse
import copy
import glob
import json
import os
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from code_engine.sandbox import JSON_SUFFIXES, assert_safe_contained_path
from math_engine.ai_drill_ingest import (
    AiContractError,
    _run_problem_gates,
    check_distractor_provenance,
    load_l2_step_floor_baseline,
    load_latex_hygiene_baseline,
    load_math_period_baseline,
    load_prompt_placeholder_baseline,
    load_scope_archetypes,
    load_step_detail_baseline,
    normalize_prompt_numbers,
    story_text,
    validate_context_check,
    validate_l2_step_floor,
    validate_latex_hygiene,
    validate_math_period,
    validate_prompt_placeholder_contract,
    validate_review,
    validate_step_detail,
)
from math_engine.ai_drill_ingest import autofill_problem_figure as autofill_problem_figure
from math_engine.ai_drill_ingest import has_diagnose_form as has_diagnose_form
from math_engine.ai_drill_ingest import require_figure_decision as require_figure_decision
from math_engine.ai_drill_ingest import require_figure_if_declared as require_figure_if_declared
from math_engine.ai_drill_ingest import validate_against_vault as validate_against_vault
from math_engine.ai_drill_ingest import validate_ai_problem_contract as validate_ai_problem_contract
from math_engine.answer_check import check_answer
from math_engine.figure_autofill import collect_figure_title_warnings
from math_engine.fmt import LEVEL_LABELS
from math_engine.source_cores import index_dir, main_checkout_root, resolve_sources_dir
from math_engine.source_cores.originality import check_document_originality
from math_engine.variant_instances import (
    FAMILY,
    PARAMETER_KEYS,
    PARENT_METADATA,
    certify_instance,
    render_radical_problem,
)
from math_engine.verify import verify_problem as verify_problem
from progress_store import find_repo_root, strip_progress
from quality_rules import (
    QUALITY_RULES,
    compute_fingerprint,
    normalize_skeleton_text,
)


class VariantBankError(Exception):
    """Raised when a variant bank draft or operation fails validation gates."""


def variants_root(repo_root: Optional[str] = None) -> str:
    """Return ``VARIANTS_DIR`` if set, else ``<repo_root>/drills/variants``."""
    if os.environ.get("VARIANTS_DIR"):
        return os.environ["VARIANTS_DIR"]
    return os.path.join(repo_root or find_repo_root(), "drills", "variants")


def _bank_root(variants_dir: Optional[str] = None) -> Path:
    configured = variants_dir or os.environ.get("VARIANTS_DIR")
    repo = Path(find_repo_root())
    root = Path(configured) if configured else repo / "drills" / "variants"
    boundary = repo if root.absolute().is_relative_to(repo) else root
    return assert_safe_contained_path(root, boundary, expect_file=False, allow_missing=True)


def bank_path(unit_code: str, variants_dir: Optional[str] = None) -> str:
    """Return the JSON path for ``unit_code``'s variant bank."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", unit_code):
        raise ValueError("Invalid variant bank unit code")
    return str(
        assert_safe_contained_path(
            f"{unit_code}.json", _bank_root(variants_dir), relative=True, allow_missing=True, suffixes=JSON_SUFFIXES
        )
    )


def load_bank(unit_code_or_path: str, variants_dir: Optional[str] = None) -> Dict[str, Any]:
    """Load a variant bank from an explicit local file or a unit code."""
    requested = Path(unit_code_or_path)
    if requested.suffix == ".json":
        path = assert_safe_contained_path(requested, requested.parent, suffixes=JSON_SUFFIXES)
    else:
        path = Path(bank_path(unit_code_or_path, variants_dir=variants_dir))
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def save_bank(unit_code: str, bank_doc: Dict[str, Any], variants_dir: Optional[str] = None) -> str:
    """Atomically write ``bank_doc`` to ``drills/variants/<unit_code>.json`` (content only)."""
    clean_doc: Dict[str, Any] = {
        "unitCode": unit_code,
        "variants": copy.deepcopy(bank_doc.get("variants") or []),
    }
    if is_quarantined_variant(None, bank_doc):
        clean_doc.update({key: bank_doc[key] for key in ("status", "quarantineReason", "since") if key in bank_doc})
    for var in clean_doc["variants"]:
        if isinstance(var, dict) and not is_quarantined_variant(var, clean_doc):
            var.pop("state", None)
            var.pop("variantsSeen", None)
            var.pop("variantsAttempted", None)
            if (var.get("answerSpec") or {}).get("type") == "choice":
                var.pop("plainText", None)

    path = bank_path(unit_code, variants_dir=variants_dir)
    _write_json(Path(path), clean_doc)
    return path


def _write_json(path: Path, doc: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=f".{path.stem}_", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


QUARANTINED_STATUS = "quarantined"


def is_quarantined_variant(variant: Any, bank_doc: Optional[Dict[str, Any]] = None) -> bool:
    """True when ``variant`` (or its enclosing ``bank_doc``) is quarantined and must not be served."""
    if isinstance(bank_doc, dict) and bank_doc.get("status") == QUARANTINED_STATUS:
        return True
    return isinstance(variant, dict) and variant.get("status") == QUARANTINED_STATUS


def active_variant_document(bank_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Project a bank to the variants eligible for ordinary quality checks."""
    variants = bank_doc.get("variants")
    return {
        "unitCode": bank_doc.get("unitCode"),
        "variants": [v for v in variants if isinstance(v, dict) and not is_quarantined_variant(v, bank_doc)]
        if isinstance(variants, list)
        else [],
    }


def find_variant(
    variant_id: str,
    variants_dir: Optional[str] = None,
    *,
    include_quarantined: bool = False,
) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """Locate ``(bank_doc, variant)`` for ``variant_id`` under ``variants_dir``."""
    if not isinstance(variant_id, str) or not variant_id.strip():
        return None
    try:
        base = _bank_root(variants_dir)
    except (OSError, ValueError):
        return None
    if not base.is_dir():
        return None

    files = sorted(glob.glob(os.path.join(base, "*.json")))
    # Prefer bank files whose unitCode matches the prefix after "VAR-".
    if variant_id.startswith("VAR-"):
        tail = variant_id[4:]
        files.sort(key=lambda p: (0 if tail.startswith(os.path.basename(p)[:-5] + "-") else 1, p))

    for path in files:
        try:
            bank = assert_safe_contained_path(path, base, suffixes=JSON_SUFFIXES)
            with bank.open("r", encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            continue
        for var in doc.get("variants") or []:
            if isinstance(var, dict) and var.get("variantId") == variant_id:
                if not include_quarantined and is_quarantined_variant(var, doc):
                    return None
                return doc, var
    return None


def _drills_data_root(data_root: Optional[str] = None) -> str:
    if data_root is not None:
        return data_root
    if os.environ.get("DRILLS_DATA_DIR"):
        return os.environ["DRILLS_DATA_DIR"]
    repo = Path(find_repo_root())
    return str(assert_safe_contained_path("drills/data", repo, relative=True, expect_file=False, allow_missing=True))


def load_scope_drill_problems(
    unit_code: str,
    data_root: Optional[str] = None,
) -> List[Tuple[str, Dict[str, Any]]]:
    """Load existing drill problems in scope for ``unit_code`` (exact unit, child units, or parent chapter)."""
    root = _drills_data_root(data_root)
    if not os.path.isdir(root):
        return []

    candidate_dirs: List[str] = []
    exact = os.path.join(root, unit_code)
    if os.path.isdir(exact):
        candidate_dirs.append(exact)

    # Chapter code -> include child unit directories (<CHAPTER>-U*).
    for entry in sorted(os.listdir(root)):
        full = os.path.join(root, entry)
        if os.path.isdir(full) and entry.startswith(unit_code + "-U") and full not in candidate_dirs:
            candidate_dirs.append(full)

    # Unit code (<CHAPTER>-Uxx) -> include parent chapter drills as well.
    m_unit = re.match(r"^(.+)-U\d+$", unit_code)
    if m_unit:
        parent_dir = os.path.join(root, m_unit.group(1))
        if os.path.isdir(parent_dir) and parent_dir not in candidate_dirs:
            candidate_dirs.append(parent_dir)

    items: List[Tuple[str, Dict[str, Any]]] = []
    for d in candidate_dirs:
        for path in sorted(glob.glob(os.path.join(d, "*.json"))):
            try:
                file = assert_safe_contained_path(path, Path(root), suffixes=JSON_SUFFIXES)
                with file.open("r", encoding="utf-8") as fh:
                    doc = json.load(fh)
            except (OSError, ValueError):
                continue
            drill_id = doc.get("drillId") or file.stem
            if _is_prg(doc) or not _is_safe_id(drill_id):
                continue
            for prob in doc.get("problems") or []:
                if isinstance(prob, dict) and _is_safe_id(prob.get("id")):
                    items.append((f"{drill_id}/{prob['id']}", prob))
    return items


def validate_variant_id(variant_id: Any, unit_code: str, archetype_key: str) -> Optional[str]:
    """Return an error string if ``variant_id`` violates ``VAR-<UNIT>-<archetypeKey>-NN``, else None."""
    if not isinstance(variant_id, str) or not variant_id.strip():
        return "Missing 'variantId' (expected 'VAR-<UNIT>-<archetypeKey>-NN')."
    pattern = rf"^VAR-{re.escape(unit_code)}-{re.escape(archetype_key)}-\d{{2,}}$"
    if not re.match(pattern, variant_id):
        return (
            f"Invalid variantId '{variant_id}': expected format "
            f"'VAR-{unit_code}-{archetype_key}-NN' (two or more digits)."
        )
    return None


def _norm_text(val: Any) -> str:
    return re.sub(r"\s+", " ", str(val or "")).strip().lower()


def _sorted_prompt_numbers(prob: Dict[str, Any]) -> List[float]:
    nums = normalize_prompt_numbers(story_text(prob), keep_exponents=True)
    return sorted(round(n, 6) for n in nums)


def _choice_correct_label(prob: Dict[str, Any]) -> str:
    spec = prob.get("answerSpec") or {}
    correct_id = str(spec.get("correct") or prob.get("answerPlain") or "").strip()
    for opt in spec.get("options") or []:
        if isinstance(opt, dict) and str(opt.get("id", "")).strip() == correct_id:
            return _norm_text(opt.get("label") or opt.get("text") or correct_id)
    return _norm_text(correct_id)


def answers_equivalent(prob_a: Dict[str, Any], prob_b: Dict[str, Any]) -> bool:
    """True when two problems share an equivalent canonical answer."""
    spec_a = prob_a.get("answerSpec") or {}
    spec_b = prob_b.get("answerSpec") or {}
    type_a = spec_a.get("type")
    type_b = spec_b.get("type")

    if type_a == "choice" or type_b == "choice":
        # For find-the-flaw choice problems, compare the underlying mathematical source & trap value.
        src_a = _norm_text((prob_a.get("verify") or {}).get("source"))
        src_b = _norm_text((prob_b.get("verify") or {}).get("source"))
        trap_a = _norm_text(prob_a.get("trapValue") or (prob_a.get("verify") or {}).get("trapValue"))
        trap_b = _norm_text(prob_b.get("trapValue") or (prob_b.get("verify") or {}).get("trapValue"))
        if src_a and src_b and src_a == src_b and trap_a == trap_b:
            return True
        if type_a == "choice" and type_b == "choice":
            label_a = _choice_correct_label(prob_a)
            label_b = _choice_correct_label(prob_b)
            # Non-flaw choices with identical option label and identical numbers are equivalent.
            if not (prob_a.get("verify") or {}).get("flaw") and not (prob_b.get("verify") or {}).get("flaw"):
                return bool(label_a and label_a == label_b)
        return False

    plain_a = str(prob_a.get("answerPlain") or spec_a.get("value") or "").strip()
    plain_b = str(prob_b.get("answerPlain") or spec_b.get("value") or "").strip()
    if not plain_a or not plain_b:
        return False
    if _norm_text(plain_a) == _norm_text(plain_b):
        return True

    try:
        if spec_b.get("type") and check_answer(spec_b, plain_a).get("verdict") == "correct":
            return True
    except Exception:
        pass
    try:
        if spec_a.get("type") and check_answer(spec_a, plain_b).get("verdict") == "correct":
            return True
    except Exception:
        pass
    return False


def check_variant_uniqueness(
    variant: Dict[str, Any],
    existing_items: List[Tuple[str, Dict[str, Any]]],
) -> List[str]:
    """Ensure ``variant`` differs from every drill problem and other variant of the same archetype."""
    vid = variant.get("variantId") or variant.get("id") or "?"
    arch = variant.get("archetypeKey") or variant.get("sourceArchetype") or ""
    v_prompt = _norm_text(variant.get("prompt"))
    v_plain = _norm_text(variant.get("plainText"))
    v_ctx = _norm_text(variant.get("context"))
    v_nums = _sorted_prompt_numbers(variant)
    v_fp = variant.get("fingerprint") or compute_fingerprint(variant)
    v_skel = normalize_skeleton_text(str(variant.get("prompt") or ""))

    errors: List[str] = []
    for label, other in existing_items:
        o_arch = other.get("archetypeKey") or other.get("sourceArchetype") or other.get("templateKey") or ""
        if arch and o_arch and o_arch != arch:
            continue

        o_prompt = _norm_text(other.get("prompt"))
        if v_prompt and o_prompt and v_prompt == o_prompt:
            errors.append(f"[{vid}] Prompt duplicates {label}; variants must not copy existing problems.")
            continue

        o_plain = _norm_text(other.get("plainText"))
        if v_plain and o_plain and v_plain == o_plain:
            errors.append(f"[{vid}] plainText duplicates {label}; variants must use different numbers/expressions.")
            continue

        o_fp = other.get("fingerprint") or compute_fingerprint(other)
        o_skel = normalize_skeleton_text(str(other.get("prompt") or ""))
        o_ctx = _norm_text(other.get("context"))
        o_nums = _sorted_prompt_numbers(other)
        same_structure = (v_fp == o_fp) or (v_skel and v_skel == o_skel)

        if same_structure and v_ctx == o_ctx and v_nums and v_nums == o_nums:
            errors.append(
                f"[{vid}] Uses the same numbers ({v_nums}) and structure as {label}; "
                "variants must change numbers or context."
            )
            continue

        if answers_equivalent(variant, other):
            errors.append(
                f"[{vid}] Has the same answer ('{variant.get('answerPlain')}') as {label}; "
                "variants of the same archetype must have a different answer."
            )

    return errors


def _is_safe_id(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value) is not None


def _is_prg(drill: Dict[str, Any]) -> bool:
    return drill.get("subject") == "PRG" or str(drill.get("unitCode") or "").startswith("PRG-")


def _parent_fields(locator: Any) -> Dict[str, str]:
    parts = locator.split("/") if isinstance(locator, str) else []
    if len(parts) != 2 or not all(_is_safe_id(part) for part in parts):
        raise AiContractError("A parent must identify one active, in-scope drill problem.")
    return dict(zip(("parentDrillId", "parentProblemId"), parts, strict=True))


def _parent_locator(variant: Dict[str, Any]) -> Optional[str]:
    drill = variant.get("parentDrillId")
    problem = variant.get("parentProblemId")
    if not _is_safe_id(drill) or not isinstance(problem, str):
        return None
    prefix = f"{drill}/"
    problem = problem.removeprefix(prefix)
    return f"{prefix}{problem}" if _is_safe_id(problem) else None


def _pair(problem: Dict[str, Any], *, variant: bool = False) -> Tuple[str, Optional[int]]:
    for key in ("archetypeKey", "sourceArchetype" if variant else "templateKey"):
        value = problem.get(key)
        if isinstance(value, str) and value.strip():
            break
    else:
        value = ""
    level = problem.get("level")
    valid_level = type(level) is int or (isinstance(level, float) and level.is_integer())
    return value.strip(), int(level) if valid_level else None


def _resolve_parent(parent_id: Any, parents: List[Tuple[str, Dict[str, Any]]]) -> Dict[str, Any]:
    matches = [parent for label, parent in parents if label == parent_id]
    if not isinstance(parent_id, str) or len(matches) != 1:
        raise AiContractError("A parent must identify one active, in-scope drill problem or variant in this bank.")
    return matches[0]


def _generate_instance(request: Any, parents: List[Tuple[str, Dict[str, Any]]]) -> Dict[str, Any]:
    if not isinstance(request, dict) or not {"parent", "parameters"} <= request.keys():
        raise AiContractError("Expected parameterInstance with parent and parameters.")
    parent_id = request["parent"]
    parent = _resolve_parent(parent_id, parents)
    problem = certify_instance(parent, request["parameters"])
    # A reviewed bank variant is the certification source. Its drill problem is the serving parent.
    locator = _parent_locator(parent) if "/" not in parent_id else parent_id
    problem.update(_parent_fields(locator))
    problem["parameterInstance"] = {
        "parent": parent_id,
        "parameters": problem["givens"].copy(),
        "family": FAMILY,
        "note": f"parameter instance of {parent_id}, invariants certified",
    }
    return problem


def _full_path_error(message: str) -> str:
    return f"{message} Use the full path with independent blind solve and review, including the context check when applicable."


def _linked_drill_problem(variant: Dict[str, Any], drill_items: List[Tuple[str, Dict[str, Any]]]) -> Dict[str, Any]:
    locator = _parent_locator(variant)
    if locator is None:
        raise AiContractError("New Similar variants need both 'parentDrillId' and 'parentProblemId'.")
    if "parentProblem" in variant and variant["parentProblem"] != locator:
        raise AiContractError("'parentProblem' disagrees with the explicit parent link.")
    matches = [p for label, p in drill_items if label == locator and _pair(p) == _pair(variant, variant=True)]
    if len(matches) != 1:
        raise AiContractError(
            "The parent link must identify one in-scope drill problem at the same archetype and level."
        )
    parent = matches[0]
    parent_type = (parent.get("answerSpec") or {}).get("type")
    variant_type = (variant.get("answerSpec") or {}).get("type")
    if parent_type and variant_type and parent_type != variant_type:
        raise AiContractError(
            f"Similar answerSpec.type '{variant_type}' must match parent answerSpec.type '{parent_type}'."
        )
    return parent


def _validate_variant_context(prob: Dict[str, Any], parent: Dict[str, Any]) -> None:
    if (prob.get("context") or "") == (parent.get("context") or ""):
        return
    validate_context_check(prob, changed=True)
    validate_review(prob)
    if any(prob[key] == parent.get(key) for key in ("contextCheck", "review")):
        raise AiContractError("A changed story needs its own independent context check and review.")


def check_variant_bank(
    bank_doc: Dict[str, Any],
    data_root: Optional[str] = None,
    vault_dir: Optional[str] = None,
    rules: Optional[Dict[str, Any]] = None,
    check_originality: bool = False,
    sources_dir: Optional[str] = None,
    *,
    allow_l2_baseline: bool = True,
    allow_step_detail_baseline: bool = False,
    allow_math_period_baseline: bool = False,
    allow_prompt_placeholder_baseline: bool = False,
    allow_latex_hygiene_baseline: bool = False,
    variants_dir: Optional[str] = None,
    stored_variants: Optional[List[Dict[str, Any]]] = None,
    prepare_readings_for_save: bool = False,
) -> List[str]:
    """Check a bank; the add path may mark reading-ready items in its candidate copy."""
    errors: List[str] = []
    if not isinstance(bank_doc, dict):
        return ["Variant bank document must be a JSON object."]

    unit_code = bank_doc.get("unitCode")
    if not isinstance(unit_code, str) or not unit_code.strip():
        return ["Variant bank document must specify a non-empty 'unitCode'."]

    if "sessionSummary" in bank_doc or "progress" in bank_doc:
        errors.append("Variant bank document must hold content only (found learner state field).")

    variants = bank_doc.get("variants")
    if not isinstance(variants, list) or len(variants) == 0:
        errors.append("Variant bank document must contain a non-empty 'variants' list.")
        return errors

    vault_archs = load_scope_archetypes(unit_code, vault_dir=vault_dir)
    drill_items = load_scope_drill_problems(unit_code, data_root=data_root)
    if stored_variants is None:
        try:
            stored_variants = load_bank(unit_code, variants_dir=variants_dir).get("variants")
        except (OSError, ValueError):
            pass
    if not isinstance(stored_variants, list):
        stored_variants = []
    active_rules = rules or QUALITY_RULES
    l2_baseline = load_l2_step_floor_baseline() if allow_l2_baseline else None
    step_baseline = load_step_detail_baseline() if allow_step_detail_baseline else None
    math_period_baseline = load_math_period_baseline() if allow_math_period_baseline else None
    prompt_placeholder_baseline = load_prompt_placeholder_baseline() if allow_prompt_placeholder_baseline else None
    latex_hygiene_baseline = load_latex_hygiene_baseline() if allow_latex_hygiene_baseline else None

    stored_ids = {
        v.get("variantId") for v in stored_variants if isinstance(v, dict) and _is_safe_id(v.get("variantId"))
    }
    seen_ids: set[str] = set()
    accepted: List[Tuple[str, Dict[str, Any]]] = []
    parents = drill_items + [
        (v.get("variantId"), v)
        for v in variants
        if isinstance(v, dict) and isinstance(v.get("variantId"), str) and not is_quarantined_variant(v, bank_doc)
    ]

    for idx, original in enumerate(variants, 1):
        if not isinstance(original, dict):
            errors.append(f"[#{idx}] Variant entry must be a JSON object.")
            continue

        vid = original.get("variantId") or f"#{idx}"

        # Content-only invariant: never learner state
        for forbidden in ("state", "variantsSeen", "variantsAttempted", "sessionSummary"):
            if forbidden in original:
                errors.append(f"[{vid}] Variant must hold content only (found learner state key '{forbidden}').")

        arch_key = original.get("archetypeKey")
        src_arch = original.get("sourceArchetype")
        if not isinstance(arch_key, str) or not arch_key.strip():
            errors.append(f"[{vid}] Variant must specify 'archetypeKey'.")
        if not isinstance(src_arch, str) or not src_arch.strip():
            errors.append(f"[{vid}] Variant must specify 'sourceArchetype'.")
        elif isinstance(arch_key, str) and src_arch != arch_key:
            errors.append(f"[{vid}] 'sourceArchetype' ('{src_arch}') must match 'archetypeKey' ('{arch_key}').")

        if isinstance(arch_key, str) and arch_key.strip():
            vid_err = validate_variant_id(original.get("variantId"), unit_code, arch_key)
            if vid_err:
                errors.append(f"[{vid}] {vid_err}")

        if isinstance(original.get("variantId"), str):
            if original["variantId"] in seen_ids:
                errors.append(f"[{vid}] Duplicate variantId '{original['variantId']}' in bank.")
            seen_ids.add(original["variantId"])

        if is_quarantined_variant(original, bank_doc):
            if (not isinstance(vid, str) or vid not in stored_ids) and _parent_locator(original) is None:
                errors.append(f"[{vid}] New Similar variants need both 'parentDrillId' and 'parentProblemId'.")
            continue

        # 2026-11-19 rule: choice problems omit plainText
        if (original.get("answerSpec") or {}).get("type") == "choice" and "plainText" in original:
            errors.append(f"[{vid}] Choice variant must omit 'plainText' (2026-11-19 rule).")

        prob = copy.deepcopy(original)
        prob["id"] = str(original.get("variantId") or original.get("id") or f"V{idx:02d}")
        prob.setdefault("verificationLevel", "partial")
        pid = prob["id"]
        certified = "parameterInstance" in prob
        try:
            unchanged = original in stored_variants
            if not unchanged or {"parentDrillId", "parentProblemId"} & prob.keys():
                parent = _linked_drill_problem(prob, drill_items)
                legacy_content = {k: v for k, v in original.items() if k not in ("parentDrillId", "parentProblemId")}
                if not unchanged and not certified and legacy_content not in stored_variants:
                    _validate_variant_context(prob, parent)
            if certified:
                expected = _generate_instance(prob["parameterInstance"], parents)
                if _parent_locator(prob) != _parent_locator(expected):
                    raise AiContractError("The saved instance does not have the certified drill parent.")
                content = {k: v for k, v in prob.items() if k not in PARENT_METADATA}
                expected_content = {k: v for k, v in expected.items() if k not in PARENT_METADATA}
                if content != expected_content or any(k in prob for k in ("blindSolve", "review")):
                    raise AiContractError(
                        "The saved instance differs from its certified numbers-only content or provenance."
                    )
                if prob["verificationLevel"] != "partial":
                    raise AiContractError("A parameter instance must carry its own verification status.")
                prov_errors, prov_warnings = check_distractor_provenance(prob, vault_archs)
                if prov_errors or prov_warnings:
                    raise AiContractError("; ".join(prov_errors + prov_warnings))
        except AiContractError as exc:
            if certified:
                errors.append(f"[{pid}] {_full_path_error(str(exc))}")
                continue
            message = str(exc)
            errors.append(message if message.startswith(f"[{pid}]") else f"[{pid}] {message}")

        _run_problem_gates(
            prob,
            vault_archs,
            unit_code,
            active_rules,
            errors=errors,
            enforce_l2_step_floor=True,
            bank_unit=unit_code,
            step_detail_baseline=step_baseline,
            math_period_baseline=math_period_baseline,
            prompt_placeholder_baseline=prompt_placeholder_baseline,
            latex_hygiene_baseline=latex_hygiene_baseline,
            l2_baseline=l2_baseline,
            certified_instance=certified,
            check_answer_reading=not unchanged,
        )
        if prepare_readings_for_save and not unchanged and "readingPractice" in prob:
            original["readingPractice"] = prob["readingPractice"]
        errors.extend(check_variant_uniqueness(prob, drill_items + accepted))
        # Include failed variants when checking later entries for duplicates.
        accepted.append((pid, prob))

    if check_originality:
        active_doc = active_variant_document(bank_doc)
        if active_doc["variants"]:
            orig_errors, _ = check_document_originality(active_doc, unit_code=unit_code, sources_dir=sources_dir)
            errors.extend(orig_errors)

    return errors


def _next_variant_seq(existing_variants: List[Dict[str, Any]], unit_code: str, archetype_key: str) -> int:
    prefix = f"VAR-{unit_code}-{archetype_key}-"
    max_n = 0
    for var in existing_variants:
        vid = var.get("variantId")
        if isinstance(vid, str) and vid.startswith(prefix):
            tail = vid[len(prefix) :]
            if tail.isdigit():
                max_n = max(max_n, int(tail))
    return max_n + 1


def _prepare_variant_for_bank(
    raw: Dict[str, Any],
    unit_code: str,
    existing_variants: List[Dict[str, Any]],
    vault_archs: List[Dict[str, Any]],
) -> Dict[str, Any]:
    prob = copy.deepcopy(raw)
    prob.pop("state", None)
    prob.pop("variantsSeen", None)
    prob.pop("variantsAttempted", None)
    prob.pop("sessionSummary", None)

    arch_key = prob.get("archetypeKey") or prob.get("sourceArchetype") or ""
    if arch_key:
        prob["archetypeKey"] = arch_key
        prob["sourceArchetype"] = arch_key

    if not prob.get("variantId") and arch_key:
        seq = _next_variant_seq(existing_variants, unit_code, arch_key)
        prob["variantId"] = f"VAR-{unit_code}-{arch_key}-{seq:02d}"

    if prob.get("variantId"):
        prob["id"] = prob["variantId"]

    prob.setdefault("verificationLevel", "partial")
    if not prob.get("levelLabel") and prob.get("level") in LEVEL_LABELS:
        prob["levelLabel"] = LEVEL_LABELS[prob["level"]]

    if (prob.get("answerSpec") or {}).get("type") == "choice":
        prob.pop("plainText", None)

    autofill_problem_figure(prob, vault_archs)
    prob["fingerprint"] = compute_fingerprint(prob)
    return prob


def add_variants(
    draft_doc: Dict[str, Any],
    unit_code: Optional[str] = None,
    variants_dir: Optional[str] = None,
    data_root: Optional[str] = None,
    vault_dir: Optional[str] = None,
    rules: Optional[Dict[str, Any]] = None,
    *,
    sources_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Gate and append variants from ``draft_doc`` into ``drills/variants/<UNIT>.json``."""
    resolved_unit = unit_code or draft_doc.get("unitCode")
    if not isinstance(resolved_unit, str) or not resolved_unit.strip():
        raise VariantBankError("Draft document must specify 'unitCode' (or pass --unit).")

    raw_items = draft_doc.get("variants")
    if raw_items is None:
        raw_items = draft_doc.get("problems")
    if not isinstance(raw_items, list) or len(raw_items) == 0:
        raise VariantBankError("Draft document must provide a non-empty 'variants' or 'problems' list.")

    path = bank_path(resolved_unit, variants_dir=variants_dir)
    if os.path.exists(path):
        existing_doc = load_bank(path, variants_dir=variants_dir)
        combined_variants = copy.deepcopy(existing_doc.get("variants") or [])
        if is_quarantined_variant(None, existing_doc):
            for variant in combined_variants:
                if isinstance(variant, dict):
                    variant["status"] = QUARANTINED_STATUS
                    for key in ("quarantineReason", "since"):
                        if key in existing_doc:
                            variant.setdefault(key, existing_doc[key])
    else:
        combined_variants = []

    vault_archs = load_scope_archetypes(resolved_unit, vault_dir=vault_dir)
    instance_parents = None
    newly_added: List[Dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            raise VariantBankError("Every variant draft must be a JSON object.")
        if is_quarantined_variant(item):
            raise VariantBankError("New Similar variants must pass the active variant gates.")
        if "parameterInstance" in item:
            request = item["parameterInstance"]
            if (
                set(item) != {"parameterInstance"}
                or not isinstance(request, dict)
                or set(request) != {"parent", "parameters"}
            ):
                raise VariantBankError(
                    _full_path_error("A parameter request may supply only its parent and parameters.")
                )
            if instance_parents is None:
                instance_parents = load_scope_drill_problems(resolved_unit, data_root=data_root) + [
                    (v["variantId"], v)
                    for v in combined_variants
                    if isinstance(v, dict) and isinstance(v.get("variantId"), str) and not is_quarantined_variant(v)
                ]
            try:
                item = _generate_instance(request, instance_parents)
            except AiContractError as exc:
                raise VariantBankError(_full_path_error(str(exc))) from exc
        prepared = _prepare_variant_for_bank(item, resolved_unit, combined_variants, vault_archs)
        if "parentProblem" in prepared:
            try:
                fields = _parent_fields(prepared["parentProblem"])
                if not ({"parentDrillId", "parentProblemId"} & prepared.keys()):
                    prepared.update(fields)
                if _parent_locator(prepared) != prepared["parentProblem"]:
                    raise AiContractError("'parentProblem' disagrees with the explicit parent link.")
                del prepared["parentProblem"]
            except AiContractError as exc:
                raise VariantBankError(str(exc)) from exc
        combined_variants.append(prepared)
        newly_added.append(prepared)

    candidate_doc = {"unitCode": resolved_unit, "variants": combined_variants}
    strip_progress({"problems": candidate_doc["variants"]})
    errs = check_variant_bank(
        candidate_doc,
        data_root=data_root,
        vault_dir=vault_dir,
        rules=rules,
        variants_dir=variants_dir,
        allow_step_detail_baseline=True,
        allow_math_period_baseline=True,
        allow_prompt_placeholder_baseline=True,
        allow_latex_hygiene_baseline=False,
        prepare_readings_for_save=True,
    )
    instances = [p for p in newly_added if "parameterInstance" in p]
    for prepared in newly_added:
        if "review" not in prepared and "parameterInstance" not in prepared:
            try:
                validate_review(prepared)
            except AiContractError as exc:
                errs.append(str(exc))
        try:
            validate_l2_step_floor(prepared)
            validate_step_detail(prepared)
            validate_math_period(prepared)
            validate_prompt_placeholder_contract(prepared)
            validate_latex_hygiene(prepared)
        except AiContractError as exc:
            if str(exc) not in errs:
                errs.append(str(exc))
    if instances and not errs:
        orig_errors, notice = check_document_originality(
            {"unitCode": resolved_unit, "variants": instances}, sources_dir=sources_dir
        )
        errs.extend(orig_errors)
        if notice:
            errs.append(notice)
    if errs:
        heading = _full_path_error("Parameter instance gates failed.") if instances else "Variant bank gates failed:"
        raise VariantBankError(heading + "\n" + "\n".join(f"  - {e}" for e in errs))

    save_bank(resolved_unit, candidate_doc, variants_dir=variants_dir)
    for warn in check_variant_bank_warnings(candidate_doc, vault_dir=vault_dir):
        print(f"WARNING: {warn}")
    return candidate_doc


DEFAULT_MIN_VARIANTS = 1


def _candidate_bank_codes_for_scope(codes: Iterable[str], variants_dir: Optional[str] = None) -> List[str]:
    """Resolve bank file stems (exact unit/chapter, parent chapter, child units for chapter)."""
    base = variants_dir or variants_root()
    ordered: List[str] = []
    seen: set[str] = set()

    def _add(code: str) -> None:
        c = code.strip()
        if c and c not in seen:
            seen.add(c)
            ordered.append(c)

    for raw in codes:
        if not isinstance(raw, str) or not raw.strip():
            continue
        code = raw.strip()
        _add(code)
        m_unit = re.match(r"^(.+)-U\d+$", code)
        if m_unit:
            _add(m_unit.group(1))
        elif os.path.isdir(base):
            prefix = f"{code}-U"
            for path in sorted(glob.glob(os.path.join(base, "*.json"))):
                stem = os.path.basename(path)[:-5]
                if stem.startswith(prefix):
                    _add(stem)
    return ordered


def count_quarantined_variants(scope: str, variants_dir: Optional[str] = None) -> int:
    """Count quarantined variants stored across candidate bank files for ``scope``."""
    if not isinstance(scope, str) or not scope.strip() or scope.startswith("PRG-"):
        return 0
    seen_ids: set[str] = set()
    count = 0
    for code in _candidate_bank_codes_for_scope([scope], variants_dir=variants_dir):
        path = bank_path(code, variants_dir=variants_dir)
        if not os.path.isfile(path):
            continue
        try:
            doc = load_bank(path, variants_dir=variants_dir)
        except (OSError, ValueError):
            continue
        for idx, var in enumerate(doc.get("variants") or []):
            if not isinstance(var, dict):
                continue
            if not is_quarantined_variant(var, doc):
                continue
            vid = str(var.get("variantId") or f"{code}#{idx}")
            if vid in seen_ids:
                continue
            seen_ids.add(vid)
            count += 1
    return count


def reverify_quarantined_variants(
    unit_code: str,
    *,
    variants_dir: Optional[str] = None,
    data_root: Optional[str] = None,
    vault_dir: Optional[str] = None,
    rules: Optional[Dict[str, Any]] = None,
    check_originality: bool = True,
    sources_dir: Optional[str] = None,
    apply: bool = False,
) -> Dict[str, Any]:
    """Run all current gates (distractor provenance, L2 step floor, review, answer check, originality)
    on quarantined variants in ``unit_code``. When ``apply=True``, un-quarantines only variants that pass.
    """
    if apply and not check_originality:
        raise VariantBankError("--reverify --apply requires originality and cannot use --no-originality.")
    path = bank_path(unit_code, variants_dir=variants_dir)
    if not os.path.isfile(path):
        return {
            "unitCode": unit_code,
            "quarantinedTotal": 0,
            "passing": [],
            "failing": [],
            "unquarantined": [],
            "originalityNotice": None,
            "applied": False,
        }
    doc = load_bank(path, variants_dir=variants_dir)
    variants = doc.get("variants") or []
    id_counts = Counter(v["variantId"] for v in variants if isinstance(v, dict) and isinstance(v.get("variantId"), str))
    duplicates = sorted(vid for vid, count in id_counts.items() if count > 1)
    if duplicates:
        raise VariantBankError(f"Duplicate variantId in bank: {', '.join(duplicates)}.")
    bank_level_quarantined = doc.get("status") == QUARANTINED_STATUS
    vault_archs = load_scope_archetypes(unit_code, vault_dir=vault_dir)
    drill_items = load_scope_drill_problems(unit_code, data_root=data_root)
    active_rules = rules or QUALITY_RULES

    active_items: List[Tuple[str, Dict[str, Any]]] = [
        (str(v.get("variantId") or f"active#{i}"), v)
        for i, v in enumerate(variants, 1)
        if isinstance(v, dict) and not is_quarantined_variant(v, doc)
    ]

    resolved_sources = resolve_sources_dir(sources_dir=sources_dir) if check_originality else ""
    orig_notice: Optional[str] = None
    run_orig = False
    if check_originality:
        if not os.path.isdir(resolved_sources):
            orig_notice = f"Originality gate skipped: sources directory not found ({resolved_sources})."
        elif not Path(index_dir(resolved_sources), f"located_{unit_code}.json").is_file():
            orig_notice = f"Originality gate skipped: located_{unit_code}.json is missing from the source index."
        else:
            run_orig = True
        if apply and orig_notice:
            raise VariantBankError(orig_notice)
    else:
        orig_notice = "Originality gate skipped: disabled by --no-originality."

    passing: List[Dict[str, Any]] = []
    failing: List[Dict[str, Any]] = []
    passed_ids: set[str] = set()
    checked_peer_items: List[Tuple[str, Dict[str, Any]]] = list(active_items)

    for idx, original in enumerate(variants, 1):
        if not isinstance(original, dict) or not is_quarantined_variant(original, doc):
            continue
        vid = str(original.get("variantId") or f"#{idx}")
        item_errors: List[str] = []

        for forbidden in ("state", "variantsSeen", "variantsAttempted", "sessionSummary"):
            if forbidden in original:
                item_errors.append(f"[{vid}] Variant must hold content only (found learner state key '{forbidden}').")

        arch_key = original.get("archetypeKey")
        src_arch = original.get("sourceArchetype")
        if not isinstance(arch_key, str) or not arch_key.strip():
            item_errors.append(f"[{vid}] Variant must specify 'archetypeKey'.")
        if not isinstance(src_arch, str) or not src_arch.strip():
            item_errors.append(f"[{vid}] Variant must specify 'sourceArchetype'.")
        elif isinstance(arch_key, str) and src_arch != arch_key:
            item_errors.append(f"[{vid}] 'sourceArchetype' ('{src_arch}') must match 'archetypeKey' ('{arch_key}').")
        if isinstance(arch_key, str) and arch_key.strip():
            vid_err = validate_variant_id(original.get("variantId"), unit_code, arch_key)
            if vid_err:
                item_errors.append(f"[{vid}] {vid_err}")
        if (original.get("answerSpec") or {}).get("type") == "choice" and "plainText" in original:
            item_errors.append(f"[{vid}] Choice variant must omit 'plainText' (2026-11-19 rule).")

        prob = copy.deepcopy(original)
        prob["id"] = vid
        prob.setdefault("verificationLevel", "partial")
        _run_problem_gates(prob, vault_archs, unit_code, active_rules, errors=item_errors)
        if has_diagnose_form(prob):
            # Frozen legacy diagnose items may stay in the bank, but restoring one would serve it as a new Similar.
            item_errors.append(
                f"[{vid}] Diagnose-form variants stay quarantined: --reverify cannot restore them (rules/06 §2.3)."
            )
        if "review" not in prob:
            try:
                validate_review(prob)
            except AiContractError as exc:
                item_errors.append(str(exc))
        item_errors.extend(check_variant_uniqueness(prob, drill_items + checked_peer_items))

        if run_orig:
            o_errs, o_note = check_document_originality(
                {"unitCode": unit_code, "variants": [prob]},
                unit_code=unit_code,
                sources_dir=resolved_sources,
            )
            if o_note and not orig_notice:
                orig_notice = o_note
            if apply and o_note:
                raise VariantBankError(o_note)
            item_errors.extend(o_errs)

        dedup_errs = list(dict.fromkeys(item_errors))
        entry = {
            "variantId": vid,
            "archetypeKey": arch_key,
            "level": original.get("level"),
            "quarantineReason": original.get("quarantineReason") or doc.get("quarantineReason"),
            "since": original.get("since") or doc.get("since"),
            "errors": dedup_errs,
        }
        if dedup_errs:
            failing.append(entry)
        else:
            passing.append(entry)
            passed_ids.add(vid)
            checked_peer_items.append((vid, prob))

    unquarantined: List[str] = []
    if apply and passed_ids:
        updated = copy.deepcopy(doc)
        if bank_level_quarantined:
            updated.pop("status", None)
            updated.pop("quarantineReason", None)
            updated.pop("since", None)
        for v in updated.get("variants") or []:
            if not isinstance(v, dict):
                continue
            vid = str(v.get("variantId") or "")
            if vid in passed_ids:
                v.pop("status", None)
                v.pop("quarantineReason", None)
                v.pop("since", None)
                unquarantined.append(vid)
            elif bank_level_quarantined:
                v["status"] = QUARANTINED_STATUS
                if doc.get("quarantineReason"):
                    v.setdefault("quarantineReason", doc["quarantineReason"])
                if doc.get("since"):
                    v.setdefault("since", doc["since"])
        save_bank(unit_code, updated, variants_dir=variants_dir)

    return {
        "unitCode": unit_code,
        "quarantinedTotal": len(passing) + len(failing),
        "passing": passing,
        "failing": failing,
        "unquarantined": unquarantined,
        "originalityNotice": orig_notice,
        "applied": bool(apply and unquarantined),
    }


def format_reverify_report(report: Dict[str, Any]) -> str:
    """Format ``reverify_quarantined_variants`` output (zero-leak: IDs and gate statuses only)."""
    unit = report["unitCode"]
    total = report["quarantinedTotal"]
    if total == 0:
        return f"Reverify {unit}: 0 quarantined variant(s)."
    gate_label = "checked gates" if report.get("originalityNotice") else "current gates"
    lines = [
        f"Reverify {unit}: {len(report['passing'])}/{total} quarantined variant(s) pass {gate_label}, "
        f"{len(report['failing'])} failing."
    ]
    if report.get("originalityNotice"):
        lines.append(f"NOTE: {report['originalityNotice']}")
    for item in report["passing"]:
        tag = "UNQUARANTINED" if item["variantId"] in report.get("unquarantined", []) else "PASS"
        lines.append(f"  {tag} {item['variantId']} ({item['archetypeKey']} @ L{item['level']})")
    for item in report["failing"]:
        lines.append(
            f"  FAIL {item['variantId']} ({item['archetypeKey']} @ L{item['level']}): "
            f"{len(item['errors'])} gate error(s)"
        )
        for err in item["errors"]:
            lines.append(f"       - {err}")
    return "\n".join(lines)


def _problem_bank_codes(drill: Dict[str, Any], problem: Dict[str, Any]) -> Tuple[str, ...]:
    codes = {}
    for value in (problem.get("unitCode"), drill.get("unitCode"), drill.get("chapterCode")):
        if isinstance(value, str) and _is_safe_id(value.strip()):
            code = value.strip()
            codes[code] = None
            chapter = re.sub(r"-U[0-9]+$", "", code)
            codes[chapter] = None
    return tuple(codes)


def find_variants_for_problem(
    drill: Dict[str, Any],
    problem: Dict[str, Any],
    *,
    variants_dir: Optional[str] = None,
    bank_cache: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> List[Dict[str, Any]]:
    """Find variants eligible for Studio Similar and Worked Example serving."""
    drill_id, problem_id = drill.get("drillId"), problem.get("id")
    arch, level = _pair(problem)
    if _is_prg(drill) or not _is_safe_id(drill_id) or not _is_safe_id(problem_id) or not arch or level is None:
        return []

    locator = f"{drill_id}/{problem_id}"
    original_prompt = _norm_text(problem.get("prompt"))
    seen = set()
    matches = []
    cache = {} if bank_cache is None else bank_cache
    for code in _problem_bank_codes(drill, problem):
        if code not in cache:
            try:
                bank = load_bank(code, variants_dir=variants_dir)
            except (OSError, ValueError):
                bank = {}
            cache[code] = active_variant_document(bank)["variants"]
        for variant in cache[code]:
            vid = variant.get("variantId")
            if (
                is_quarantined_variant(variant)
                or not _is_safe_id(vid)
                or vid == problem_id
                or vid in seen
                or _parent_locator(variant) != locator
                or _pair(variant, variant=True) != (arch, level)
                or (original_prompt and _norm_text(variant.get("prompt")) == original_prompt)
            ):
                continue
            if "review" in variant:
                try:
                    validate_review(variant)
                except AiContractError:
                    continue
            seen.add(vid)
            matches.append(variant)
    return matches


def _summarize_coverage(
    target: str,
    unit_code: str,
    drills: List[Dict[str, Any]],
    *,
    variants_dir: Optional[str] = None,
    min_variants: int = DEFAULT_MIN_VARIANTS,
) -> Dict[str, Any]:
    entries = []
    bank_cache: Dict[str, List[Dict[str, Any]]] = {}
    for drill in drills:
        if _is_prg(drill):
            continue
        for prob in drill.get("problems") or []:
            if not isinstance(prob, dict):
                continue
            arch, level = _pair(prob)
            count = len(find_variants_for_problem(drill, prob, variants_dir=variants_dir, bank_cache=bank_cache))
            entries.append(
                {
                    "drillId": drill.get("drillId"),
                    "problemId": prob.get("id"),
                    "archetypeKey": arch,
                    "level": level,
                    "variantCount": count,
                    "covered": count >= min_variants,
                    "needed": max(0, min_variants - count),
                }
            )

    uncovered = [entry for entry in entries if not entry["covered"]]
    return {
        "target": target,
        "unitCode": unit_code,
        "minVariants": min_variants,
        "drillCount": len(drills),
        "problemCount": len(entries),
        "coveredProblems": len(entries) - len(uncovered),
        "uncoveredProblems": uncovered,
        "problems": entries,
    }


def compute_drill_coverage(
    drill_doc: Dict[str, Any],
    *,
    variants_dir: Optional[str] = None,
    min_variants: int = DEFAULT_MIN_VARIANTS,
    target_label: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute eligible Similar coverage for each parent problem in a drill."""
    unit_code = str(drill_doc.get("unitCode") or "").strip()
    label = target_label or str(drill_doc.get("drillId") or unit_code or "<drill>")
    return _summarize_coverage(label, unit_code, [drill_doc], variants_dir=variants_dir, min_variants=min_variants)


def check_variant_bank_warnings(
    bank_doc: Dict[str, Any],
    vault_dir: Optional[str] = None,
) -> List[str]:
    """Return non-blocking warnings (figure titles + distractor provenance) for a variant bank."""
    unit_code = bank_doc.get("unitCode")
    variants = [v for v in (bank_doc.get("variants") or []) if isinstance(v, dict)]
    if not unit_code or not variants:
        return []
    vault_archs = load_scope_archetypes(str(unit_code), vault_dir=vault_dir)
    checked: List[Dict[str, Any]] = []
    prov_warnings: List[str] = []
    for idx, original in enumerate(variants, 1):
        if is_quarantined_variant(original, bank_doc):
            continue
        prob = copy.deepcopy(original)
        prob["id"] = str(original.get("variantId") or original.get("id") or f"V{idx:02d}")
        autofill_problem_figure(prob, vault_archs)
        checked.append(prob)
        _, p_warns = check_distractor_provenance(prob, vault_archs)
        prov_warnings.extend(p_warns)
    return list(dict.fromkeys([*collect_figure_title_warnings(checked), *prov_warnings]))


def check_variant_bank_report(
    bank_doc: Dict[str, Any],
    data_root: Optional[str] = None,
    vault_dir: Optional[str] = None,
    rules: Optional[Dict[str, Any]] = None,
    check_originality: bool = True,
    sources_dir: Optional[str] = None,
    originality_unit: Optional[str] = None,
    stored_variants: Optional[List[Dict[str, Any]]] = None,
    allow_step_detail_baseline: bool = False,
    allow_math_period_baseline: bool = False,
    allow_prompt_placeholder_baseline: bool = False,
    allow_latex_hygiene_baseline: bool = False,
) -> Dict[str, Any]:
    """Run all variant bank gates and return structured errors, warnings, and originality skip status."""
    errors = check_variant_bank(
        bank_doc,
        data_root=data_root,
        vault_dir=vault_dir,
        rules=rules,
        check_originality=False,
        stored_variants=stored_variants,
        allow_step_detail_baseline=allow_step_detail_baseline,
        allow_math_period_baseline=allow_math_period_baseline,
        allow_prompt_placeholder_baseline=allow_prompt_placeholder_baseline,
        allow_latex_hygiene_baseline=allow_latex_hygiene_baseline,
    )
    doc = bank_doc if isinstance(bank_doc, dict) else {}
    warnings = check_variant_bank_warnings(doc, vault_dir=vault_dir)
    active_doc = active_variant_document(doc)
    n = len(active_doc["variants"])
    raw_variants = doc.get("variants")
    quarantined = (
        sum(isinstance(v, dict) and is_quarantined_variant(v, doc) for v in raw_variants)
        if isinstance(raw_variants, list)
        else 0
    )
    unit_code = str(doc.get("unitCode") or "")
    if not n:
        orig = {"status": "not-applicable", "checkedVariants": 0, "skippedVariants": 0, "reason": None, "errors": []}
    elif not check_originality:
        orig = {
            "status": "skipped",
            "checkedVariants": 0,
            "skippedVariants": n,
            "reason": "disabled by --no-originality",
            "errors": [],
        }
    else:
        resolved_sources = resolve_sources_dir(sources_dir=sources_dir)
        if not os.path.isdir(resolved_sources):
            orig = {
                "status": "skipped",
                "checkedVariants": 0,
                "skippedVariants": n,
                "reason": f"sources directory not found ({resolved_sources})",
                "errors": [],
            }
        else:
            orig_errors, orig_notice = check_document_originality(
                active_doc,
                unit_code=originality_unit or unit_code,
                sources_dir=resolved_sources,
            )
            if orig_notice:
                orig = {
                    "status": "skipped",
                    "checkedVariants": 0,
                    "skippedVariants": n,
                    "reason": orig_notice,
                    "errors": orig_errors,
                }
            else:
                orig = {
                    "status": "checked",
                    "checkedVariants": n,
                    "skippedVariants": 0,
                    "reason": None,
                    "errors": orig_errors,
                }
            errors = list(dict.fromkeys([*errors, *orig_errors]))
    return {
        "unitCode": unit_code,
        "variantCount": n,
        "quarantinedCount": quarantined,
        "errors": errors,
        "warnings": warnings,
        "originality": orig,
    }


def find_orphaned_variant_banks(
    repo_root: Optional[Path] = None,
    *,
    variants_dir: Optional[str] = None,
    data_root: Optional[str] = None,
) -> Dict[str, Any]:
    """Read-only listing of math variant banks with zero matching active drill (archetypeKey, level) pairs."""
    root = repo_root or Path(find_repo_root())
    droot = Path(data_root) if data_root else (root / "drills" / "data")
    vroot = Path(variants_dir) if variants_dir else (root / "drills" / "variants")

    active_pairs: set[Tuple[str, int]] = set()
    if droot.is_dir():
        for scope in sorted(droot.iterdir()):
            if not scope.is_dir() or not scope.name.startswith("MTH-"):
                continue
            for path in sorted(scope.glob("*.json")):
                drill_file = assert_safe_contained_path(path, droot, suffixes=JSON_SUFFIXES)
                doc = json.loads(drill_file.read_text(encoding="utf-8"))
                for prob in doc.get("problems") or []:
                    if not isinstance(prob, dict):
                        continue
                    key, lv = prob.get("archetypeKey"), prob.get("level")
                    if isinstance(key, str) and key.strip() and isinstance(lv, int):
                        active_pairs.add((key.strip(), lv))

    orphaned: List[Dict[str, Any]] = []
    total_variants = 0
    total_quarantined = 0
    if vroot.is_dir():
        for path in sorted(vroot.glob("MTH-*.json")):
            bank_file = assert_safe_contained_path(path, vroot, suffixes=JSON_SUFFIXES)
            doc = json.loads(bank_file.read_text(encoding="utf-8"))
            unit_code = str(doc.get("unitCode") or path.stem)
            variants = [v for v in (doc.get("variants") or []) if isinstance(v, dict)]
            active = active_variant_document(doc)["variants"]
            quarantined = len(variants) - len(active)
            bank_pairs = {
                (str(v.get("archetypeKey")).strip(), v.get("level"))
                for v in active
                if isinstance(v.get("archetypeKey"), str)
                and str(v.get("archetypeKey")).strip()
                and isinstance(v.get("level"), int)
            }
            if not (bank_pairs & active_pairs):
                rel_path = str(bank_file.relative_to(root)) if bank_file.is_relative_to(root) else str(bank_file)
                arch_keys = sorted({k for k, _ in bank_pairs})
                orphaned.append(
                    {
                        "unitCode": unit_code,
                        "path": rel_path,
                        "variantCount": len(variants),
                        "quarantinedVariantCount": quarantined,
                        "archetypeKeys": arch_keys,
                        "reason": "no matching active drill pair",
                    }
                )
                total_variants += len(variants)
                total_quarantined += quarantined

    return {
        "bankCount": len(orphaned),
        "variantCount": total_variants,
        "quarantinedVariantCount": total_quarantined,
        "orphanedBanks": orphaned,
    }


def format_orphaned_banks_report(report: Dict[str, Any]) -> str:
    """Format ``find_orphaned_variant_banks`` output as a read-only CLI listing (no deletions)."""
    banks = report.get("orphanedBanks") or []
    if not banks:
        return "Orphaned variant banks (read-only): 0 bank(s), 0 variant(s)."
    lines = [
        f"Orphaned variant banks (read-only; no files deleted): "
        f"{report['bankCount']} bank(s), {report['variantCount']} variant(s) "
        f"({report['quarantinedVariantCount']} quarantined)."
    ]
    for entry in banks:
        lines.append(
            f"  ORPHAN {entry['unitCode']}: {entry['variantCount']} variant(s), "
            f"{entry['quarantinedVariantCount']} quarantined ({entry['path']}) — {entry['reason']}"
        )
    return "\n".join(lines)


def link_variant_parents(
    scope: str,
    *,
    apply: bool = False,
    variants_dir: Optional[str] = None,
    data_root: Optional[str] = None,
    report_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Plan links for active unlinked variants and apply only unique in-scope links."""
    root = _bank_root(variants_dir)
    codes = sorted(path.stem for path in root.glob("*.json")) if scope == "all" else [scope]
    counts = []
    ambiguous = {}
    updates = []
    for code in codes:
        path = Path(bank_path(code, variants_dir=variants_dir))
        bank = load_bank(str(path))
        candidates = defaultdict(set)
        for locator, problem in load_scope_drill_problems(code, data_root=data_root):
            arch, level = _pair(problem)
            if arch and level is not None:
                candidates[arch, level].add(locator)

        row = {"bank": code, "linked": 0, "ambiguous": 0, "orphan": 0, "orphanIds": []}
        ambiguous[code] = []
        for variant in active_variant_document(bank)["variants"]:
            if _parent_locator(variant):
                continue
            vid = variant["variantId"]
            parents = sorted(candidates.get(_pair(variant, variant=True), []))
            if len(parents) == 1:
                variant.update(_parent_fields(parents[0]))
                row["linked"] += 1
            elif parents:
                ambiguous[code].append({"variantId": vid, "candidateProblemIds": parents})
                row["ambiguous"] += 1
            else:
                row["orphan"] += 1
                row["orphanIds"].append(vid)

        counts.append(row)
        if row["linked"]:
            updates.append((path, bank))

    if apply:
        report = report_path or Path(main_checkout_root(find_repo_root()), "pilot/jobs/similar-ambiguous.json")
        if scope != "all" and report.is_file():
            previous = json.loads(report.read_text(encoding="utf-8"))
            ambiguous = previous["banks"] | ambiguous
        _write_json(report, {"banks": {code: rows for code, rows in sorted(ambiguous.items()) if rows}})
        for path, bank in updates:
            _write_json(path, bank)
    return counts


def _git_output(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Could not read the Git comparison base.")
    return result.stdout


def _comparison_tree(root: Path, base_ref: str) -> Optional[str]:
    if not base_ref.strip("0"):
        return None
    return _git_output(root, "rev-parse", "--verify", "--end-of-options", f"{base_ref}^{{tree}}").strip()


def _canonical_bank_base_variants(request: str, base_ref: Optional[str]) -> List[Dict[str, Any]]:
    root = Path(find_repo_root())
    requested = Path(request)
    path = requested.resolve() if requested.suffix == ".json" else Path(bank_path(request)).resolve()
    if path.parent != root / "drills" / "variants" or not (root / ".git").exists():
        return []

    if base_ref is None:
        try:
            base_ref = _git_output(root, "merge-base", "HEAD", "origin/main").strip()
        except ValueError:
            base_ref = "HEAD"
    tree = _comparison_tree(root, base_ref)
    if tree is None:
        return []
    relative = path.relative_to(root).as_posix()
    if not _git_output(root, "ls-tree", "--name-only", tree, "--", relative):
        return []
    return json.loads(_git_output(root, "show", f"{tree}:{relative}"))["variants"]


def check_coverage_gate(repo_root: Optional[Path] = None, *, base_ref: Optional[str] = None) -> Tuple[bool, str]:
    """Report Similar coverage for every math drill. Informational only: Similars are optional (learner, 2026-12-04).

    The first return value is always True; missing coverage never fails CI. Only the unrelated checks (variant
    ``--check`` gates, quarantine, uniqueness) can block a PR.
    """
    root = repo_root or Path(find_repo_root())
    base = _git_output(root, "merge-base", "HEAD", "origin/main").strip() if base_ref is None else base_ref
    tree = _comparison_tree(root, base)
    base_paths = (
        set(_git_output(root, "ls-tree", "-r", "-z", "--name-only", tree, "--", "drills/data/").split("\0"))
        if tree
        else set()
    )

    variants_dir = str(root / "drills" / "variants")
    data_root = root / "drills" / "data"
    lines = []
    new_gaps = existing_gaps = 0
    for path in sorted(data_root.glob("MTH-*/*.json")):
        drill_file = assert_safe_contained_path(path, data_root, suffixes=JSON_SUFFIXES)
        drill = json.loads(drill_file.read_text(encoding="utf-8"))
        drill.setdefault("drillId", path.stem)
        gaps = compute_drill_coverage(drill, variants_dir=variants_dir)["uncoveredProblems"]
        existing = path.relative_to(root).as_posix() in base_paths
        for entry in gaps:
            if existing:
                existing_gaps += 1
            else:
                new_gaps += 1
            status = "WARNING Existing drill" if existing else "NOTE New drill"
            lines.append(
                f"{status}: {entry['drillId']}/{entry['problemId']} {entry['archetypeKey']} @ L{entry['level']} "
                f"(have {entry['variantCount']}; optional target {DEFAULT_MIN_VARIANTS})."
            )
    lines.insert(
        0,
        (
            "PASS Similar variant coverage report "
            f"(informational; Similars are optional, target: {DEFAULT_MIN_VARIANTS} eligible variant per parent "
            f"problem; {new_gaps} new-drill and {existing_gaps} existing-drill problem(s) have fewer)."
        ),
    )
    orphans = find_orphaned_variant_banks(root)
    if orphans["bankCount"]:
        summary = ", ".join(f"{b['unitCode']} ({b['variantCount']})" for b in orphans["orphanedBanks"])
        lines.append(
            f"Orphaned variant banks (read-only): {orphans['bankCount']} bank(s), "
            f"{orphans['variantCount']} variant(s): {summary}."
        )
    return True, "\n".join(lines)


def compute_coverage(
    target: str,
    *,
    variants_dir: Optional[str] = None,
    data_root: Optional[str] = None,
    min_variants: int = DEFAULT_MIN_VARIANTS,
) -> Dict[str, Any]:
    """Compute Similar-bank variant coverage for a unit/chapter code or a drill JSON file."""
    if target.endswith(".json") and os.path.isfile(target):
        with open(target, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        return compute_drill_coverage(
            doc,
            variants_dir=variants_dir,
            min_variants=min_variants,
            target_label=target,
        )

    root = _drills_data_root(data_root)
    candidate_dirs: List[str] = []
    exact = os.path.join(root, target)
    if os.path.isdir(exact):
        candidate_dirs.append(exact)
    if os.path.isdir(root):
        for entry in sorted(os.listdir(root)):
            full = os.path.join(root, entry)
            if os.path.isdir(full) and entry.startswith(target + "-U") and full not in candidate_dirs:
                candidate_dirs.append(full)

    drills = []
    for directory in candidate_dirs:
        for path in sorted(Path(directory).glob("*.json")):
            try:
                file = assert_safe_contained_path(path, Path(root), suffixes=JSON_SUFFIXES)
                doc = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            doc.setdefault("drillId", file.stem)
            drills.append(doc)

    return _summarize_coverage(target, target, drills, variants_dir=variants_dir, min_variants=min_variants)


def format_coverage_report(report: Dict[str, Any]) -> str:
    """Format ``compute_coverage`` output as a readable CLI report."""
    min_v = report["minVariants"]
    lines = [
        f"Similar variant coverage for {report['target']} "
        f"({report['drillCount']} drill(s), {report['problemCount']} parent problem(s), min={min_v})",
    ]
    for entry in report["problems"]:
        status = "OK " if entry["covered"] else "LOW"
        shortage = "" if entry["covered"] else f" (need {entry['needed']} more)"
        lines.append(
            f"  {status}  {entry['drillId']}/{entry['problemId']} {entry['archetypeKey']} @ L{entry['level']}: "
            f"{entry['variantCount']} variant(s){shortage}"
        )

    lines.append(
        f"Summary: {report['coveredProblems']}/{report['problemCount']} parent problem(s) covered "
        f"(>= {min_v} variant(s)), {len(report['uncoveredProblems'])} uncovered (< {min_v})."
    )
    return "\n".join(lines)


def format_coverage_warning(
    drill_doc: Dict[str, Any],
    *,
    variants_dir: Optional[str] = None,
    min_variants: int = DEFAULT_MIN_VARIANTS,
    drill_path: Optional[str] = None,
) -> Optional[str]:
    """Return a non-blocking single-line note if ``drill_doc`` has parent problems without Similars, else None."""
    report = compute_drill_coverage(
        drill_doc,
        variants_dir=variants_dir,
        min_variants=min_variants,
        target_label=drill_path or drill_doc.get("drillId"),
    )
    uncovered = report.get("uncoveredProblems") or []
    if not uncovered:
        return None
    items = ", ".join(f"{e['problemId']} ({e['variantCount']}/{min_variants})" for e in uncovered)
    target_hint = drill_path or drill_doc.get("unitCode") or ""
    return (
        f"WARNING: Similar variant bank has {len(uncovered)} uncovered parent problem(s) (< {min_variants} variant(s)): "
        f"{items}. Run: python -m math_engine.variant_bank --coverage {target_hint}. "
        "Similars are optional; list every problem without one with: python -m math_engine.variant_bank --coverage-gate"
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate, append, or inspect coverage of math variant banks.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", metavar="FILE_OR_UNIT", help="Validate a variant bank JSON file or unit code.")
    group.add_argument("--add", metavar="DRAFT_JSON", help="Gate and append variants from a draft JSON file.")
    group.add_argument(
        "--instance-template",
        type=int,
        nargs=4,
        metavar=("A", "B", "D", "C"),
        help="Print a problem draft for the radical parameter family, for independent parent verification.",
    )
    group.add_argument(
        "--coverage",
        metavar="UNIT_OR_DRILL",
        help="Report eligible variant counts per parent problem in a unit or drill JSON file.",
    )
    group.add_argument(
        "--coverage-gate",
        action="store_true",
        help="Report Similar coverage for every math drill (informational; Similars are optional, never fails CI).",
    )
    group.add_argument(
        "--link-parents", metavar="UNIT_OR_ALL", help="Preview unique parent links for legacy variants or apply them."
    )
    group.add_argument(
        "--reverify",
        metavar="UNIT",
        help="Run current gates on quarantined variants in UNIT and list which pass (add --apply to un-quarantine passing ones).",
    )
    group.add_argument(
        "--orphans",
        action="store_true",
        help="Read-only listing of math variant banks with no matching active drill (no deletions).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="With --reverify or --link-parents: write passing changes to disk.",
    )
    parser.add_argument(
        "--base-ref",
        help="Git comparison base for --coverage-gate or canonical --check (default: merge base with origin/main; "
        "pass an empty string or all-zero SHA for an empty base).",
    )
    parser.add_argument("--unit", help="Unit code override (optional with --add).")
    parser.add_argument(
        "--min-variants",
        type=int,
        default=DEFAULT_MIN_VARIANTS,
        help=f"Minimum variants per parent problem for --coverage (default: {DEFAULT_MIN_VARIANTS}).",
    )
    parser.add_argument(
        "--json", action="store_true", help="With --coverage, --orphans, or --reverify: print structured JSON output."
    )
    parser.add_argument(
        "--originality",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="With --check: run the source originality gate (default: ON when sources dir exists, skipped with a notice when absent).",
    )
    parser.add_argument(
        "--sources-dir",
        default=None,
        help="Override sources directory for originality checks (default: LEARNINGOS_SOURCES_DIR or <main>/sources).",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.instance_template is not None:
        try:
            problem = render_radical_problem(dict(zip(PARAMETER_KEYS, args.instance_template, strict=True)))
        except AiContractError as exc:
            print(f"FAIL {exc}")
            return 1
        print(json.dumps(problem, ensure_ascii=False, indent=2))
        return 0

    if args.coverage_gate:
        try:
            passed, report = check_coverage_gate(base_ref=args.base_ref)
        except (OSError, ValueError) as exc:
            print(f"FAIL Could not check the Similar variant coverage gate: {exc}")
            return 1
        print(report)
        return 0 if passed else 1

    if args.link_parents:
        try:
            counts = link_variant_parents(args.link_parents, apply=args.apply)
        except (OSError, ValueError, AiContractError) as exc:
            print(f"FAIL Could not link variant parents: {exc}")
            return 1
        print(f"Similar parent links ({'applied' if args.apply else 'dry run'})")
        for row in counts:
            print(f"{row['bank']}: linked={row['linked']} ambiguous={row['ambiguous']} orphan={row['orphan']}")
            for vid in row["orphanIds"]:
                print(f"  Orphan: {vid}")
        return 0

    if args.reverify:
        try:
            report = reverify_quarantined_variants(
                args.reverify,
                check_originality=args.originality is not False,
                sources_dir=args.sources_dir,
                apply=args.apply,
            )
        except (OSError, ValueError, VariantBankError) as exc:
            print(f"FAIL Could not reverify quarantined variants for '{args.reverify}': {exc}")
            return 1
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(format_reverify_report(report))
        return 0

    if args.orphans:
        try:
            report = find_orphaned_variant_banks(
                variants_dir=os.environ.get("VARIANTS_DIR") or None,
                data_root=os.environ.get("DRILLS_DATA_DIR") or None,
            )
        except (OSError, ValueError) as exc:
            print(f"FAIL Could not list orphaned variant banks: {exc}")
            return 1
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(format_orphaned_banks_report(report))
        return 0

    if args.coverage:
        try:
            report = compute_coverage(args.coverage, min_variants=args.min_variants)
        except (OSError, ValueError) as exc:
            print(f"FAIL Could not compute variant coverage for '{args.coverage}': {exc}")
            return 1
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(format_coverage_report(report))
        return 0

    if args.check:
        try:
            doc = load_bank(args.check)
        except OSError as exc:
            print(f"FAIL Could not read variant bank '{args.check}': {exc}")
            return 1
        except ValueError as exc:
            print(f"FAIL Invalid JSON in '{args.check}': {exc}")
            return 1
        try:
            stored_variants = _canonical_bank_base_variants(args.check, args.base_ref)
        except (OSError, ValueError) as exc:
            print(f"FAIL Could not compare bank against the Git base: {exc}")
            return 1
        report = check_variant_bank_report(
            doc,
            check_originality=args.originality is not False,
            sources_dir=args.sources_dir,
            originality_unit=args.unit,
            stored_variants=stored_variants,
            allow_step_detail_baseline=bool(stored_variants),
            allow_math_period_baseline=bool(stored_variants),
            allow_prompt_placeholder_baseline=bool(stored_variants),
            allow_latex_hygiene_baseline=bool(stored_variants),
        )
        errs = report["errors"]
        originality = report["originality"]
        if originality["status"] == "skipped" and args.originality is not False:
            reason = originality["reason"]
            print(
                f"NOTE: {reason}"
                if reason.startswith("Originality gate skipped")
                else f"NOTE: Originality gate skipped: {reason}."
            )
        for warn in report["warnings"]:
            print(f"WARNING: {warn}")
        for line in errs:
            print(f"  FAIL {line}")
        n = report["variantCount"]
        counts = f"{n} checked, {report['quarantinedCount']} quarantined skipped"
        if originality["status"] == "skipped":
            orig_tail = f"originality skipped ({n}/{n} variants skipped: {originality['reason']})"
        elif originality["status"] == "checked":
            orig_tail = f"originality checked (0/{n} variants skipped)"
        else:
            orig_tail = "no eligible variants for originality"
        if errs:
            print(f"\n{len(errs)} error(s) in {report['unitCode']} ({counts}); {orig_tail}.")
            return 1
        print(f"OK: {report['unitCode']} ({counts}); {orig_tail}.")
        return 0

    if args.add:
        with open(args.add, "r", encoding="utf-8") as fh:
            draft = json.load(fh)
        try:
            saved = add_variants(draft, unit_code=args.unit, sources_dir=args.sources_dir)
        except VariantBankError as exc:
            print(f"FAIL {exc}")
            return 1
        print(f"OK: {saved['unitCode']} now holds {len(saved['variants'])} gated variant(s).")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
