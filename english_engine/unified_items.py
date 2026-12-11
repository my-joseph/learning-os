"""Local reading and writing item bank validator, deterministic selector, and grader (Steps 4b-1, 4b-2).

No model calls and no network use. Reads public authored item banks in
``english_engine/item_banks/`` against ``english_engine/language_vault/`` and
``english_engine/known_format_ids.json``. Auto-graded writing formats (typed gap, token order,
edit mechanics) are graded here; guided formats (mini-paragraph, dialogue) are self-checked and
the learner's text never reaches this module. Never writes ``word_stages.json`` or
``sentences.json`` and serves no personal bank words.
"""

from __future__ import annotations

import copy
import hashlib
import json
import random
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from english_engine import archetype_vault, unified_results

ITEM_BANK_SCHEMA_VERSION = 1
MIN_VARIANTS_PER_BINDING = 3
SESSION_TARGET_ITEMS = 4
SUPPORTED_READING_RESPONSE_TYPES = frozenset({"mc", "matching", "structured-fields"})
SUPPORTED_WRITING_RESPONSE_TYPES = frozenset({"gap-fill", "ordering", "short-writing"})
BANK_CHANNELS = ("reading", "writing")
GAP_MARKER = "____"
MIN_RUBRIC_CHECKS = 3
MAX_RUBRIC_CHECKS = 4
MIN_ORDER_TOKENS = 3
MAX_ORDER_TOKENS = 8
MAX_ACCEPTED_ORDERS = 4
GUIDED_CHECK_MODES = frozenset({"self-check", "human-advisory"})
READING_STATEMENT_OPTIONS = ("Supported", "Contradicted", "Not stated")
MAX_ANSWER_FIELD_CHARS = 200

_BANK_TOP_KEYS = frozenset({"schemaVersion", "chapterCode", "skillChannel", "items"})
_COMMON_ITEM_KEYS = frozenset(
    {
        "variantId",
        "unitCode",
        "archetypeKey",
        "formatId",
        "content",
        "role",
        "skillChannel",
        "responseType",
        "context",
        "instruction",
        "prompt",
        "explanation",
    }
)
_MC_ITEM_KEYS = _COMMON_ITEM_KEYS | frozenset({"options", "answerIndex", "distractorTraps", "passage", "statement"})
_MATCHING_ITEM_KEYS = _COMMON_ITEM_KEYS | frozenset({"left", "right", "answerPairs", "defaultTrapTag"})
_STRUCTURED_ITEM_KEYS = _COMMON_ITEM_KEYS | frozenset({"sourceText", "fields", "defaultTrapTag"})
_STRUCTURED_FIELD_KEYS = frozenset({"key", "label", "accepted", "caseSensitive"})
_GAP_ITEM_KEYS = _COMMON_ITEM_KEYS | frozenset(
    {"template", "accepted", "caseSensitive", "defaultTrapTag", "wrongAnswerTraps"}
)
_ORDER_ITEM_KEYS = _COMMON_ITEM_KEYS | frozenset({"tokens", "acceptedOrders", "defaultTrapTag"})
_EDIT_ITEM_KEYS = _COMMON_ITEM_KEYS | frozenset({"sourceText", "accepted", "defaultTrapTag"})
_GUIDED_ITEM_KEYS = _COMMON_ITEM_KEYS | frozenset({"rubric", "exampleAnswer"})

_CHAPTER_CODE_RE = re.compile(r"\AENG-T[0-9]{2}-C[0-9]{2}\Z")
_UNIT_CODE_RE = re.compile(r"\AENG-T[0-9]{2}-C[0-9]{2}-U[0-9]{2}\Z")
_VARIANT_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_FIELD_KEY_RE = re.compile(r"\A[A-Za-z][A-Za-z0-9_]{0,39}\Z")
_UNSAFE_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


_ARCHETYPE_STATUSES = frozenset({"draft", "reviewed", "retired"})


def _norm_ws(text: str) -> str:
    return " ".join(text.strip().split())


def _fold_answer(text: str, case_sensitive: bool) -> str:
    """Normalise whitespace and curly apostrophes; fold case unless the field is case-sensitive."""
    cleaned = _norm_ws(text.replace("\u2019", "'").replace("\u2018", "'"))
    return cleaned if case_sensitive else cleaned.casefold()


def _fold_gap_answer(text: str, case_sensitive: bool) -> str:
    """Gap-fill comparison: like ``_fold_answer``, ignoring one trailing terminal mark (. ? !)."""
    folded = _fold_answer(text, case_sensitive)
    if folded[-1:] in (".", "?", "!"):
        folded = folded[:-1].rstrip()
    return folded


def _contains_token_or_phrase(haystack: str, needle: str) -> bool:
    h_cf = _norm_ws(haystack).casefold()
    n_cf = _norm_ws(needle).casefold()
    if not n_cf:
        return False
    return bool(re.search(rf"(?<!\w){re.escape(n_cf)}(?!\w)", h_cf))


def _require_nonempty_str(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _reject_json_constant(_token: str) -> Any:
    raise ValueError("JSON constants NaN and Infinity are not allowed")


def load_chapter_archetypes(vault_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load all chapter language-vault archetypes keyed by ``archetypeKey``."""
    target_dir = archetype_vault.VAULT_DIR if vault_dir is None else Path(vault_dir)
    if not target_dir.is_dir():
        raise ValueError("language vault directory not found")
    paths = sorted(p for p in target_dir.glob("*.json") if p.is_file())
    if not paths:
        raise ValueError("no language vault files found")

    by_key: dict[str, dict[str, Any]] = {}
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_json_constant)
        if not isinstance(data, dict) or not isinstance(data.get("archetypes"), list):
            raise ValueError("invalid language vault structure")
        for arch in data["archetypes"]:
            if not isinstance(arch, dict):
                raise ValueError("invalid archetype entry")
            key = arch.get("archetypeKey")
            if not isinstance(key, str) or not key.strip():
                raise ValueError("archetypeKey missing in language vault")
            if key in by_key:
                raise ValueError("duplicate archetypeKey across language vaults")
            if arch.get("status") not in _ARCHETYPE_STATUSES:
                raise ValueError("archetype status must be one of draft, reviewed, retired")
            by_key[key] = arch
    return by_key


def _validate_trap_tag(tag: Any, valid_traps: set[str], label: str) -> str:
    if not isinstance(tag, str) or not tag.strip() or tag not in valid_traps:
        raise ValueError(f"{label} is not registered in archetype errorPatterns")
    return tag


def _validate_mc_item(item: dict[str, Any], valid_traps: set[str]) -> None:
    extra = set(item) - _MC_ITEM_KEYS
    if extra:
        raise ValueError("unexpected key in mc item")
    options = item.get("options")
    if not isinstance(options, list) or not 3 <= len(options) <= 4:
        raise ValueError("mc item must have 3 or 4 options")
    if not all(isinstance(opt, str) and opt.strip() for opt in options):
        raise ValueError("mc options must be non-empty strings")
    if len({opt.strip() for opt in options}) != len(options):
        raise ValueError("mc options must be distinct")

    if item["formatId"] == "reading-statement-check":
        passage = _require_nonempty_str(item.get("passage"), "passage")
        statement = _require_nonempty_str(item.get("statement"), "statement")
        if tuple(options) != READING_STATEMENT_OPTIONS:
            raise ValueError("reading-statement-check options must be Supported, Contradicted, Not stated")
    else:
        passage = item.get("passage")
        statement = item.get("statement")
        if passage is not None:
            _require_nonempty_str(passage, "passage")
        if statement is not None:
            _require_nonempty_str(statement, "statement")

    ans_idx = item.get("answerIndex")
    if type(ans_idx) is not int or not 0 <= ans_idx < len(options):
        raise ValueError("answerIndex must be a valid option index")

    traps = item.get("distractorTraps")
    if not isinstance(traps, dict):
        raise ValueError("distractorTraps must be an object")
    expected_keys = {str(i) for i in range(len(options)) if i != ans_idx}
    if set(traps.keys()) != expected_keys:
        raise ValueError("distractorTraps must map every wrong option index")
    for tag in traps.values():
        _validate_trap_tag(tag, valid_traps, "distractor trapTag")

    correct_text = options[ans_idx]
    for leak_field in ("instruction", "prompt"):
        if _contains_token_or_phrase(item[leak_field], correct_text):
            raise ValueError(f"answer key leaked in {leak_field}")
    if item["formatId"] == "reading-statement-check":
        for leak_field in (passage, statement):
            if _contains_token_or_phrase(leak_field, correct_text):
                raise ValueError("answer key leaked in reading statement text")


def _validate_matching_item(item: dict[str, Any], valid_traps: set[str]) -> None:
    extra = set(item) - _MATCHING_ITEM_KEYS
    if extra:
        raise ValueError("unexpected key in matching item")
    left = item.get("left")
    right = item.get("right")
    if not isinstance(left, list) or not isinstance(right, list):
        raise ValueError("matching item requires left and right lists")
    if not 3 <= len(left) <= 4 or len(left) != len(right):
        raise ValueError("matching item left and right must have equal length of 3 or 4")
    if not all(isinstance(v, str) and v.strip() for v in left + right):
        raise ValueError("matching entries must be non-empty strings")
    if len({v.strip() for v in left}) != len(left) or len({v.strip() for v in right}) != len(right):
        raise ValueError("matching left and right entries must be distinct")

    pairs = item.get("answerPairs")
    if not isinstance(pairs, list) or len(pairs) != len(left) or any(type(idx) is not int for idx in pairs):
        raise ValueError("answerPairs must be a list of integers matching left length")
    if sorted(pairs) != list(range(len(right))):
        raise ValueError("answerPairs must be an exact bijection")

    _validate_trap_tag(item.get("defaultTrapTag"), valid_traps, "defaultTrapTag")

    for reply in right:
        for leak_field in ("instruction", "prompt"):
            if _contains_token_or_phrase(item[leak_field], reply):
                raise ValueError(f"matching reply leaked in {leak_field}")


def _validate_structured_fields_item(item: dict[str, Any], valid_traps: set[str]) -> None:
    extra = set(item) - _STRUCTURED_ITEM_KEYS
    if extra:
        raise ValueError("unexpected key in structured-fields item")
    _require_nonempty_str(item.get("sourceText"), "sourceText")
    fields = item.get("fields")
    if not isinstance(fields, list) or not 2 <= len(fields) <= 3:
        raise ValueError("structured-fields item must have 2 or 3 fields")

    seen_keys: set[str] = set()
    accepted_values: list[str] = []
    for field in fields:
        if not isinstance(field, dict) or set(field) != _STRUCTURED_FIELD_KEYS:
            raise ValueError("structured field has invalid keys")
        fkey = field["key"]
        if not isinstance(fkey, str) or not _FIELD_KEY_RE.fullmatch(fkey):
            raise ValueError("structured field key has the wrong format")
        if fkey in seen_keys:
            raise ValueError("duplicate structured field key")
        seen_keys.add(fkey)
        _require_nonempty_str(field["label"], "field label")
        if type(field["caseSensitive"]) is not bool:
            raise ValueError("caseSensitive must be a boolean")
        accepted = field["accepted"]
        if not isinstance(accepted, list) or not accepted:
            raise ValueError("accepted must be a non-empty list")
        if not all(isinstance(val, str) and _norm_ws(val) for val in accepted):
            raise ValueError("accepted values must be non-empty strings")
        accepted_values.extend(accepted)

    _validate_trap_tag(item.get("defaultTrapTag"), valid_traps, "defaultTrapTag")

    for val in accepted_values:
        for leak_field in ("instruction", "prompt"):
            if _contains_token_or_phrase(item[leak_field], val):
                raise ValueError(f"accepted value leaked in {leak_field}")


def _validate_accepted_list(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ACCEPTED_ORDERS:
        raise ValueError(f"{label} must be a short non-empty list")
    if not all(isinstance(v, str) and _norm_ws(v) for v in value):
        raise ValueError(f"{label} entries must be non-empty strings")
    if len({_norm_ws(v) for v in value}) != len(value):
        raise ValueError(f"{label} entries must be distinct")
    return value


def _reject_answer_leak(item: dict[str, Any], values: Iterable[str]) -> None:
    for val in values:
        for leak_field in ("instruction", "prompt"):
            if _contains_token_or_phrase(item[leak_field], val):
                raise ValueError(f"accepted value leaked in {leak_field}")


def _validate_gap_fill_item(item: dict[str, Any], valid_traps: set[str]) -> None:
    if set(item) - _GAP_ITEM_KEYS or not {"template", "accepted", "caseSensitive", "defaultTrapTag"} <= set(item):
        raise ValueError("gap-fill item has invalid keys")
    template = _require_nonempty_str(item["template"], "template")
    if template.count(GAP_MARKER) != 1:
        raise ValueError("template must contain exactly one gap marker")
    if type(item["caseSensitive"]) is not bool:
        raise ValueError("caseSensitive must be a boolean")
    accepted = _validate_accepted_list(item["accepted"], "accepted")
    _validate_trap_tag(item["defaultTrapTag"], valid_traps, "defaultTrapTag")
    wrong = item.get("wrongAnswerTraps", {})
    if not isinstance(wrong, dict) or len(wrong) > 6:
        raise ValueError("wrongAnswerTraps must be a small object")
    if any(not _fold_gap_answer(a, item["caseSensitive"]) for a in accepted):
        raise ValueError("accepted values must not be only a terminal mark")
    accepted_norm = {_fold_gap_answer(a, item["caseSensitive"]) for a in accepted}
    for text, tag in wrong.items():
        if not isinstance(text, str) or not _norm_ws(text):
            raise ValueError("wrongAnswerTraps keys must be non-empty strings")
        folded_key = _fold_gap_answer(text, item["caseSensitive"])
        if not folded_key:
            raise ValueError("wrongAnswerTraps keys must not be only a terminal mark")
        if folded_key in accepted_norm:
            raise ValueError("wrongAnswerTraps must not contain an accepted answer")
        _validate_trap_tag(tag, valid_traps, "wrongAnswerTraps trapTag")
    _reject_answer_leak(item, accepted)


def _validate_ordering_item(item: dict[str, Any], valid_traps: set[str]) -> None:
    if set(item) - _ORDER_ITEM_KEYS or not {"tokens", "acceptedOrders", "defaultTrapTag"} <= set(item):
        raise ValueError("ordering item has invalid keys")
    tokens = item["tokens"]
    if not isinstance(tokens, list) or not MIN_ORDER_TOKENS <= len(tokens) <= MAX_ORDER_TOKENS:
        raise ValueError("ordering tokens must be a list of 3 to 8 strings")
    if not all(isinstance(t, str) and t.strip() and t == t.strip() and " " not in t for t in tokens):
        raise ValueError("ordering tokens must be single non-empty words")
    if len(set(tokens)) != len(tokens):
        raise ValueError("ordering tokens must be distinct")
    orders = item["acceptedOrders"]
    if not isinstance(orders, list) or not 1 <= len(orders) <= MAX_ACCEPTED_ORDERS:
        raise ValueError("acceptedOrders must be a short non-empty list")
    seen: set[tuple[str, ...]] = set()
    for order in orders:
        if not isinstance(order, list) or sorted(order) != sorted(tokens):
            raise ValueError("every accepted order must use exactly the tokens")
        seen.add(tuple(order))
    if len(seen) != len(orders):
        raise ValueError("acceptedOrders must be distinct")
    if orders[0] != tokens:
        raise ValueError("tokens must list the first accepted order")
    _validate_trap_tag(item["defaultTrapTag"], valid_traps, "defaultTrapTag")
    _reject_answer_leak(item, (" ".join(order) for order in orders))


def _validate_edit_item(item: dict[str, Any], valid_traps: set[str]) -> None:
    if set(item) - _EDIT_ITEM_KEYS or not {"sourceText", "accepted", "defaultTrapTag"} <= set(item):
        raise ValueError("edit item has invalid keys")
    source = _require_nonempty_str(item["sourceText"], "sourceText")
    accepted = _validate_accepted_list(item["accepted"], "accepted")
    if _norm_ws(source) in {_norm_ws(a) for a in accepted}:
        raise ValueError("sourceText must differ from every accepted answer")
    _validate_trap_tag(item["defaultTrapTag"], valid_traps, "defaultTrapTag")
    _reject_answer_leak(item, accepted)


def _validate_guided_item(item: dict[str, Any]) -> None:
    if set(item) != _GUIDED_ITEM_KEYS:
        raise ValueError("guided item has invalid keys")
    rubric = item["rubric"]
    if not isinstance(rubric, list) or not MIN_RUBRIC_CHECKS <= len(rubric) <= MAX_RUBRIC_CHECKS:
        raise ValueError("guided rubric must have 3 or 4 checks")
    if not all(isinstance(r, str) and r.strip() for r in rubric):
        raise ValueError("guided rubric entries must be non-empty strings")
    if len({r.strip() for r in rubric}) != len(rubric):
        raise ValueError("guided rubric entries must be distinct")
    _require_nonempty_str(item["exampleAnswer"], "exampleAnswer")


def _validate_item(
    raw: Any,
    *,
    chapter_code: str,
    channel: str,
    archetypes_by_key: dict[str, dict[str, Any]],
    known_formats: dict[str, dict[str, str]],
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("item must be an object")
    missing_common = _COMMON_ITEM_KEYS - set(raw)
    if missing_common:
        raise ValueError("item is missing required common keys")

    for field in ("unitCode", "archetypeKey", "formatId", "content", "role", "skillChannel", "responseType"):
        _require_nonempty_str(raw.get(field), field)
    for field in ("context", "instruction", "prompt", "explanation"):
        _require_nonempty_str(raw.get(field), field)
    variant_id = _require_nonempty_str(raw.get("variantId"), "variantId")
    if not _VARIANT_ID_RE.fullmatch(variant_id):
        raise ValueError("variantId has the wrong format")

    unit_code = raw["unitCode"]
    if not _UNIT_CODE_RE.fullmatch(unit_code) or not unit_code.startswith(f"{chapter_code}-"):
        raise ValueError("unitCode does not match chapterCode")

    arch_key = raw["archetypeKey"]
    arch = archetypes_by_key.get(arch_key)
    if not isinstance(arch, dict):
        raise ValueError("unknown archetypeKey")
    if not archetype_vault.is_reviewed(arch):
        raise ValueError("only a reviewed archetype can supply items")
    if unit_code != arch.get("unitCode"):
        raise ValueError("item unitCode does not match archetype unitCode")

    format_id = raw["formatId"]
    bindings = {
        (fmt.get("formatId"), fmt.get("role"), fmt.get("content"))
        for fmt in arch.get("formats", [])
        if isinstance(fmt, dict)
    }
    if (format_id, raw["role"], raw["content"]) not in bindings:
        raise ValueError("formatId, role and content are not bound on archetype")

    fmt_contract = known_formats.get(format_id)
    if not isinstance(fmt_contract, dict):
        raise ValueError("unknown formatId")
    if fmt_contract.get("skillChannel") != channel or raw["skillChannel"] != channel:
        raise ValueError(f"{channel} bank items must use {channel} skillChannel")
    supported = SUPPORTED_READING_RESPONSE_TYPES if channel == "reading" else SUPPORTED_WRITING_RESPONSE_TYPES
    expected_rt = fmt_contract.get("responseType")
    if expected_rt not in supported or raw["responseType"] != expected_rt:
        raise ValueError("responseType does not match format contract")

    valid_traps = {
        ep["trapTag"]
        for ep in arch.get("errorPatterns", [])
        if isinstance(ep, dict) and isinstance(ep.get("trapTag"), str)
    }

    rt = raw["responseType"]
    if rt == "mc":
        _validate_mc_item(raw, valid_traps)
    elif rt == "matching":
        _validate_matching_item(raw, valid_traps)
    elif rt == "structured-fields":
        _validate_structured_fields_item(raw, valid_traps)
    elif rt == "gap-fill":
        _validate_gap_fill_item(raw, valid_traps)
    elif rt == "ordering":
        _validate_ordering_item(raw, valid_traps)
    elif rt == "short-writing":
        if fmt_contract.get("checkMode") in GUIDED_CHECK_MODES:
            _validate_guided_item(raw)
        else:
            _validate_edit_item(raw, valid_traps)

    item = copy.deepcopy(raw)
    item["itemId"] = unified_results.make_public_item_id(arch_key, format_id, variant_id)
    return item


def _peek_doc_channel(path: Path) -> str:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_json_constant)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError("item bank could not be parsed") from exc
    channel = doc.get("skillChannel") if isinstance(doc, dict) else None
    if channel not in BANK_CHANNELS:
        raise ValueError("item bank must declare skillChannel reading or writing")
    return channel


def _load_one_bank_doc(
    path: Path,
    *,
    channel: str,
    archetypes_by_key: dict[str, dict[str, Any]],
    known_formats: dict[str, dict[str, str]],
) -> tuple[str, list[dict[str, Any]]]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_json_constant)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError("item bank could not be parsed") from exc

    if not isinstance(doc, dict) or set(doc) != _BANK_TOP_KEYS:
        raise ValueError("item bank must have schemaVersion, chapterCode, skillChannel, items")
    if type(doc["schemaVersion"]) is not int or doc["schemaVersion"] != ITEM_BANK_SCHEMA_VERSION:
        raise ValueError("unsupported item bank schemaVersion")
    chapter_code = doc["chapterCode"]
    if not isinstance(chapter_code, str) or not _CHAPTER_CODE_RE.fullmatch(chapter_code):
        raise ValueError("invalid chapterCode in item bank")
    if doc["skillChannel"] != channel:
        raise ValueError(f"{channel} item bank must declare skillChannel {channel}")
    raw_items = doc["items"]
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("item bank must contain at least one item")

    seen_variants: set[tuple[str, str, str]] = set()
    seen_item_ids: set[str] = set()
    binding_counts: dict[tuple[str, str], int] = {}
    validated: list[dict[str, Any]] = []

    for raw in raw_items:
        item = _validate_item(
            raw,
            chapter_code=chapter_code,
            channel=channel,
            archetypes_by_key=archetypes_by_key,
            known_formats=known_formats,
        )
        vkey = (item["archetypeKey"], item["formatId"], item["variantId"])
        if vkey in seen_variants or item["itemId"] in seen_item_ids:
            raise ValueError("duplicate variantId or itemId in item bank")
        seen_variants.add(vkey)
        seen_item_ids.add(item["itemId"])
        bkey = (item["archetypeKey"], item["formatId"])
        binding_counts[bkey] = binding_counts.get(bkey, 0) + 1
        validated.append(item)

    for arch_key, arch in archetypes_by_key.items():
        if not archetype_vault.is_reviewed(arch):
            continue
        if arch.get("scope", "unit") == "cross-unit" or arch.get("unitCode") == "cross-unit":
            continue
        unit_code = arch.get("unitCode", "")
        if not isinstance(unit_code, str) or not unit_code.startswith(f"{chapter_code}-"):
            continue
        for fmt in arch.get("formats", []):
            if not isinstance(fmt, dict):
                continue
            fid = fmt.get("formatId")
            contract = known_formats.get(fid) if isinstance(fid, str) else None
            if contract and contract.get("skillChannel") == channel:
                if binding_counts.get((arch_key, fid), 0) < MIN_VARIANTS_PER_BINDING:
                    raise ValueError(f"{channel} binding has fewer than MIN_VARIANTS_PER_BINDING variants")

    return chapter_code, validated


def _load_bank(
    channel: str,
    bank_path: Path | None,
    archetypes_by_key: dict[str, dict[str, Any]] | None,
    known_formats: dict[str, dict[str, str]] | None,
) -> list[dict[str, Any]]:
    archetypes = load_chapter_archetypes() if archetypes_by_key is None else archetypes_by_key
    formats = archetype_vault.load_known_formats() if known_formats is None else known_formats

    if bank_path is not None:
        target = Path(bank_path)
        if not target.is_file():
            raise ValueError("item bank file not found")
        paths = [target]
    else:
        bank_dir = archetype_vault.ITEM_BANKS_DIR
        if not bank_dir.is_dir():
            raise ValueError("item banks directory not found")
        all_paths = sorted(p for p in bank_dir.glob("*.json") if p.is_file())
        if not all_paths:
            raise ValueError("no item bank files found")
        paths = [p for p in all_paths if _peek_doc_channel(p) == channel]
        if not paths:
            raise ValueError(f"no {channel} item bank files found")

    all_items: list[dict[str, Any]] = []
    seen_item_ids: set[str] = set()
    for path in paths:
        _chapter, doc_items = _load_one_bank_doc(
            path, channel=channel, archetypes_by_key=archetypes, known_formats=formats
        )
        for item in doc_items:
            if item["itemId"] in seen_item_ids:
                raise ValueError("duplicate itemId across item banks")
            seen_item_ids.add(item["itemId"])
            all_items.append(item)
    return all_items


def load_reading_bank(
    bank_path: Path | None = None,
    *,
    archetypes_by_key: dict[str, dict[str, Any]] | None = None,
    known_formats: dict[str, dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Load and validate reading item bank(s) against active archetypes and known format contracts."""
    return _load_bank("reading", bank_path, archetypes_by_key, known_formats)


def load_writing_bank(
    bank_path: Path | None = None,
    *,
    archetypes_by_key: dict[str, dict[str, Any]] | None = None,
    known_formats: dict[str, dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Load and validate writing item bank(s); guided formats carry a rubric and never accept learner text."""
    return _load_bank("writing", bank_path, archetypes_by_key, known_formats)


def is_guided(item: dict[str, Any]) -> bool:
    """True for self-checked guided writing items (mini-paragraph, dialogue)."""
    return item.get("responseType") == "short-writing" and "rubric" in item


# --- Served forms (testing phase) ---------------------------------------------------------------------------------------
# THE SWITCH. Only items whose form is listed here are served by the session bridge (start, start_combined,
# review_practice, item, answer, review counts). Other forms stay in the banks and in stored results; they are
# hidden, not removed. To turn a form back on, add its name here (one line) and run the tests.
# Form names: every ``responseType`` ("mc", "gap-fill", "matching", "structured-fields", "ordering", "edit",
# "short-writing") plus "short-writing-guided" for a short-writing item WITH a rubric (the self-check).
SERVED_RESPONSE_FORMS: frozenset[str] = frozenset({"mc", "gap-fill", "short-writing"})

GUIDED_FORM = "short-writing-guided"


def served_form(item: dict[str, Any]) -> str:
    """The switch name of ``item``: its responseType, or ``short-writing-guided`` for a rubric item."""
    return GUIDED_FORM if is_guided(item) else str(item.get("responseType"))


def is_served(item: dict[str, Any]) -> bool:
    """True when the item's form is currently switched on (reads the constant at call time)."""
    return served_form(item) in SERVED_RESPONSE_FORMS


def served_only(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Items whose form is switched on, in the original order."""
    return [it for it in items if is_served(it)]


def select_reading_items(
    unit_code: str,
    *,
    seed: str | int,
    recent_item_ids: Iterable[str] = (),
    count: int = SESSION_TARGET_ITEMS,
    items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Select reading items for ``unit_code``; see :func:`select_items`."""
    pool = load_reading_bank() if items is None else items
    return select_items(unit_code, seed=seed, recent_item_ids=recent_item_ids, count=count, items=pool)


def select_writing_items(
    unit_code: str,
    *,
    seed: str | int,
    recent_item_ids: Iterable[str] = (),
    count: int = SESSION_TARGET_ITEMS,
    items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Select writing items for ``unit_code``; see :func:`select_items`."""
    pool = load_writing_bank() if items is None else items
    return select_items(unit_code, seed=seed, recent_item_ids=recent_item_ids, count=count, items=pool)


def select_items(
    unit_code: str,
    *,
    seed: str | int,
    recent_item_ids: Iterable[str],
    count: int,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deterministically select up to ``count`` distinct items for ``unit_code`` from ``items``.

    Covers every binding of ``unit_code`` in the pool before repeating, and prefers items whose
    ``itemId`` is not in ``recent_item_ids`` before wrapping oldest-seen first.
    """
    if type(count) is not int or count <= 0:
        raise ValueError("count must be a positive integer")
    if not isinstance(unit_code, str) or not unit_code.strip():
        raise ValueError("unknown unitCode")

    unit_items = [copy.deepcopy(it) for it in items if it.get("unitCode") == unit_code]
    if not unit_items:
        raise ValueError("unknown unitCode")

    seed_int = int.from_bytes(hashlib.sha256(f"select:{unit_code}:{seed}".encode("utf-8")).digest()[:8], "big")
    rng = random.Random(seed_int)

    last_seen_rank = {iid: idx for idx, iid in enumerate(recent_item_ids)}
    by_binding: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in unit_items:
        by_binding.setdefault((item["archetypeKey"], item["formatId"]), []).append(item)

    queues: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for bkey in sorted(by_binding):
        ranked: list[tuple[int, int, float, str, dict[str, Any]]] = []
        for item in by_binding[bkey]:
            iid = item["itemId"]
            is_seen = 1 if iid in last_seen_rank else 0
            seen_idx = last_seen_rank.get(iid, -1)
            ranked.append((is_seen, seen_idx, rng.random(), iid, item))
        ranked.sort(key=lambda row: (row[0], row[1], row[2], row[3]))
        queues[bkey] = [row[4] for row in ranked]

    binding_order = sorted(queues)
    rng.shuffle(binding_order)

    target = min(count, len(unit_items))
    chosen: list[dict[str, Any]] = []

    # Pass 1: guarantee every reading binding in the unit gets one item before any repeat.
    for bkey in binding_order:
        if len(chosen) >= target:
            break
        if queues[bkey]:
            chosen.append(queues[bkey].pop(0))

    # Subsequent passes: prefer bindings whose next item is unseen, then wrap oldest-seen.
    binding_pos = {bkey: idx for idx, bkey in enumerate(binding_order)}
    pass_num = 1
    while len(chosen) < target:
        available = [bkey for bkey in binding_order if queues[bkey]]
        if not available:
            break
        available.sort(
            key=lambda bkey: (
                1 if queues[bkey][0]["itemId"] in last_seen_rank else 0,
                last_seen_rank.get(queues[bkey][0]["itemId"], -1),
                (binding_pos[bkey] + pass_num) % len(binding_order),
            )
        )
        chosen.append(queues[available[0]].pop(0))
        pass_num += 1

    return chosen


def _matching_right_permutation(right_len: int, *, seed: str | int, item_id: str) -> list[int]:
    """Deterministic permutation where ``served_right[j] = canonical_right[perm[j]]``."""
    perm_seed = int.from_bytes(hashlib.sha256(f"match:{seed}:{item_id}".encode("utf-8")).digest()[:8], "big")
    order = list(range(right_len))
    random.Random(perm_seed).shuffle(order)
    return order


def _ordering_served_order(item: dict[str, Any], *, seed: str | int) -> list[int]:
    """Deterministic shuffle of ``item["tokens"]``; ``served[j] = tokens[order[j]]``.

    Never serves any accepted order: a shuffle that happens to equal one is rotated until it does not.
    """
    tokens = item["tokens"]
    n = len(tokens)
    perm_seed = int.from_bytes(hashlib.sha256(f"order:{seed}:{item['itemId']}".encode("utf-8")).digest()[:8], "big")
    order = list(range(n))
    random.Random(perm_seed).shuffle(order)
    accepted = {tuple(o) for o in item["acceptedOrders"]}
    for shift in range(n):
        candidate = order[shift:] + order[:shift]
        if tuple(tokens[i] for i in candidate) not in accepted:
            return candidate
    raise ValueError("ordering item has no shuffle that differs from the accepted orders")


def public_item(item: dict[str, Any], *, seed: str | int) -> dict[str, Any]:
    """Return a strictly key-free learner-facing copy of one reading or writing item."""
    out: dict[str, Any] = {
        "itemId": item["itemId"],
        "unitCode": item["unitCode"],
        "archetypeKey": item["archetypeKey"],
        "formatId": item["formatId"],
        "content": item["content"],
        "role": item["role"],
        "skillChannel": item["skillChannel"],
        "responseType": item["responseType"],
        "instruction": item["instruction"],
        "context": item["context"],
        "prompt": item["prompt"],
    }
    rt = item["responseType"]
    if rt == "mc":
        if "passage" in item:
            out["passage"] = item["passage"]
        if "statement" in item:
            out["statement"] = item["statement"]
        out["options"] = list(item["options"])
    elif rt == "matching":
        perm = _matching_right_permutation(len(item["right"]), seed=seed, item_id=item["itemId"])
        out["left"] = list(item["left"])
        out["right"] = [item["right"][idx] for idx in perm]
    elif rt == "structured-fields":
        out["sourceText"] = item["sourceText"]
        out["fields"] = [{"key": f["key"], "label": f["label"]} for f in item["fields"]]
    elif rt == "gap-fill":
        out["template"] = item["template"]
    elif rt == "ordering":
        out["tokens"] = [item["tokens"][i] for i in _ordering_served_order(item, seed=seed)]
    elif rt == "short-writing":
        if is_guided(item):
            out["rubric"] = list(item["rubric"])
        else:
            out["sourceText"] = item["sourceText"]
    else:
        raise ValueError("unsupported responseType")
    return out


def reveal_for_item(item: dict[str, Any], *, seed: str | int) -> dict[str, Any]:
    """Return the answer reveal payload for ``item`` in the served coordinate space."""
    rt = item["responseType"]
    if rt == "mc":
        ans_idx = item["answerIndex"]
        return {"answerIndex": ans_idx, "answerText": item["options"][ans_idx]}
    if rt == "matching":
        perm = _matching_right_permutation(len(item["right"]), seed=seed, item_id=item["itemId"])
        inverse = {canon_idx: served_idx for served_idx, canon_idx in enumerate(perm)}
        served_pairs = [inverse[canon_idx] for canon_idx in item["answerPairs"]]
        return {
            "answerPairs": served_pairs,
            "pairs": [
                {"left": item["left"][i], "right": item["right"][c_idx]} for i, c_idx in enumerate(item["answerPairs"])
            ],
        }
    if rt == "structured-fields":
        return {"fields": {f["key"]: f["accepted"][0] for f in item["fields"]}}
    if rt == "gap-fill":
        return {"answerText": item["accepted"][0], "acceptedAnswers": list(item["accepted"])}
    if rt == "ordering":
        return {
            "answerText": " ".join(item["acceptedOrders"][0]),
            "acceptedOrders": [list(o) for o in item["acceptedOrders"]],
        }
    if rt == "short-writing":
        if is_guided(item):
            return {"exampleAnswer": item["exampleAnswer"], "rubric": list(item["rubric"])}
        return {"answerText": item["accepted"][0], "acceptedAnswers": list(item["accepted"])}
    raise ValueError("unsupported responseType")


def feedback_for_trap(
    item: dict[str, Any],
    trap_tag: str | None,
    archetypes_by_key: dict[str, dict[str, Any]] | None = None,
) -> str | None:
    """Look up archetype ``errorPatterns`` feedback for ``trap_tag``."""
    if not trap_tag:
        return None
    archetypes = load_chapter_archetypes() if archetypes_by_key is None else archetypes_by_key
    arch = archetypes.get(item["archetypeKey"], {})
    for pattern in arch.get("errorPatterns", []):
        if isinstance(pattern, dict) and pattern.get("trapTag") == trap_tag:
            feedback = pattern.get("feedback")
            return feedback if isinstance(feedback, str) and feedback.strip() else None
    return None


def _checked_text_answer(answer: Any) -> str:
    """Validate one typed answer string without ever echoing it."""
    if not isinstance(answer, str) or len(answer) > MAX_ANSWER_FIELD_CHARS or _UNSAFE_CONTROL_RE.search(answer):
        raise ValueError("answer must be a short text string")
    if not _norm_ws(answer):
        raise ValueError("empty_answer")
    return answer


def validate_guided_checks(item: dict[str, Any], checks: Any) -> list[bool]:
    """Strictly validate the self-check booleans for one guided item; never echoes the value."""
    if not is_guided(item):
        raise ValueError("item is not a guided item")
    if not isinstance(checks, list) or len(checks) != len(item["rubric"]):
        raise ValueError("checks must be a list with one boolean per rubric check")
    if any(type(c) is not bool for c in checks):
        raise ValueError("checks must contain only booleans")
    return list(checks)


def grade_guided(item: dict[str, Any], checks: Any) -> dict[str, Any]:
    """Record a guided writing self-check: always ``self_checked``, never graded, never any learner text."""
    validate_guided_checks(item, checks)
    return {
        "outcome": "self_checked",
        "trapTag": None,
        "reveal": reveal_for_item(item, seed=""),
        "explanation": item["explanation"],
        "feedback": None,
    }


def grade_item(
    item: dict[str, Any],
    answer: Any,
    *,
    seed: str | int,
    archetypes_by_key: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministically grade a learner answer for one auto-graded item without echoing learner input."""
    archetypes = load_chapter_archetypes() if archetypes_by_key is None else archetypes_by_key
    rt = item["responseType"]
    trap_tag: str | None = None

    if rt == "mc":
        options = item["options"]
        if type(answer) is not int or not 0 <= answer < len(options):
            raise ValueError("answer must be a valid option index")
        if answer == item["answerIndex"]:
            outcome = "correct"
        else:
            outcome = "incorrect"
            trap_tag = item["distractorTraps"][str(answer)]

    elif rt == "matching":
        left = item["left"]
        right = item["right"]
        if (
            not isinstance(answer, list)
            or len(answer) != len(left)
            or any(type(idx) is not int or not 0 <= idx < len(right) for idx in answer)
            or len(set(answer)) != len(right)
        ):
            raise ValueError("answer must be a valid matching bijection")
        perm = _matching_right_permutation(len(right), seed=seed, item_id=item["itemId"])
        canonical_guess = [perm[served_idx] for served_idx in answer]
        if canonical_guess == item["answerPairs"]:
            outcome = "correct"
        else:
            outcome = "incorrect"
            trap_tag = item["defaultTrapTag"]

    elif rt == "structured-fields":
        if not isinstance(answer, dict):
            raise ValueError("answer must be an object mapping form field keys")
        fields = item["fields"]
        expected_keys = {f["key"] for f in fields}
        if set(answer.keys()) != expected_keys:
            raise ValueError("answer keys must match form fields")
        normalized: dict[str, str] = {}
        for f in fields:
            key = f["key"]
            raw_val = answer[key]
            if (
                not isinstance(raw_val, str)
                or len(raw_val) > MAX_ANSWER_FIELD_CHARS
                or _UNSAFE_CONTROL_RE.search(raw_val)
            ):
                raise ValueError("answer field value is invalid")
            normalized[key] = _norm_ws(raw_val)
        if all(not val for val in normalized.values()):
            raise ValueError("empty_answer")

        all_ok = True
        for f in fields:
            val = normalized[f["key"]]
            accepted = [_norm_ws(acc) for acc in f["accepted"]]
            if f["caseSensitive"]:
                if val not in accepted:
                    all_ok = False
                    break
            else:
                if val.casefold() not in {acc.casefold() for acc in accepted}:
                    all_ok = False
                    break
        if all_ok:
            outcome = "correct"
        else:
            outcome = "incorrect"
            trap_tag = item["defaultTrapTag"]
    elif rt == "gap-fill":
        text = _checked_text_answer(answer)
        accepted = {_fold_gap_answer(a, item["caseSensitive"]) for a in item["accepted"]}
        if _fold_gap_answer(text, item["caseSensitive"]) in accepted:
            outcome = "correct"
        else:
            outcome = "incorrect"
            wrong = {_fold_gap_answer(k, item["caseSensitive"]): v for k, v in item.get("wrongAnswerTraps", {}).items()}
            trap_tag = wrong.get(_fold_gap_answer(text, item["caseSensitive"]), item["defaultTrapTag"])

    elif rt == "ordering":
        tokens = item["tokens"]
        n = len(tokens)
        if (
            not isinstance(answer, list)
            or len(answer) != n
            or any(type(idx) is not int or not 0 <= idx < n for idx in answer)
            or len(set(answer)) != n
        ):
            raise ValueError("answer must be a valid ordering of the served tokens")
        served = _ordering_served_order(item, seed=seed)
        guess = [tokens[served[idx]] for idx in answer]
        if any(guess == order for order in item["acceptedOrders"]):
            outcome = "correct"
        else:
            outcome = "incorrect"
            trap_tag = item["defaultTrapTag"]

    elif rt == "short-writing" and not is_guided(item):
        text = _checked_text_answer(answer)
        if _fold_answer(text, True) in {_fold_answer(a, True) for a in item["accepted"]}:
            outcome = "correct"
        else:
            outcome = "incorrect"
            trap_tag = item["defaultTrapTag"]
    else:
        raise ValueError("unsupported responseType")

    return {
        "outcome": outcome,
        "trapTag": trap_tag,
        "reveal": reveal_for_item(item, seed=seed),
        "explanation": item["explanation"],
        "feedback": feedback_for_trap(item, trap_tag, archetypes),
    }
