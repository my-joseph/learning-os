"""Validation and selection helpers for English language vaults."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from english_engine.skill_channels import (
    CHANNELS_PATH,
    check_channel_table_consistency,
    load_channel_table,
    normalise_card,
)

SCHEMA_PATH = Path(__file__).with_name("archetype_schema.json")
KNOWN_FORMATS_PATH = Path(__file__).with_name("known_format_ids.json")
VAULT_DIR = Path(__file__).with_name("language_vault")
ITEM_BANKS_DIR = Path(__file__).with_name("item_banks")


def load_known_formats(
    formats_path: Path = KNOWN_FORMATS_PATH,
    catalogue_path: Path | None = None,
) -> dict[str, dict[str, str]]:
    """Load committed format IDs and optionally cross-check against a local JSONL catalogue."""
    data = json.loads(formats_path.read_text(encoding="utf-8"))
    formats: dict[str, dict[str, str]] = dict(data["formats"])
    if formats_path.resolve() == KNOWN_FORMATS_PATH.resolve():
        check_channel_table_consistency(formats, load_channel_table())
    if catalogue_path is not None and catalogue_path.exists():
        for line in catalogue_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            card = normalise_card(json.loads(line), load_channel_table())
            fid = card["formatId"]
            contract = {
                "responseType": card["responseType"],
                "checkMode": card["check"]["mode"],
                "skillChannel": card["skillChannel"],
            }
            if fid in formats and formats[fid] != contract:
                raise ValueError(f"Local catalogue contract mismatch for {fid}")
            formats[fid] = contract
    return formats


VAULT_SCHEMA_VERSION = 2
ALIAS_CONTENT = {"grammar": "grammar", "vocab": "vocabulary"}


def _reject_old_shape(vault_data: dict[str, Any]) -> None:
    """An old-shape vault fails loudly. It is not migrated on load because the content of each
    binding is a judgement (a vocabulary pack binds a grammar-named format) that no rule can derive."""
    if vault_data.get("schemaVersion") != VAULT_SCHEMA_VERSION:
        raise ValueError(
            f"Vault schemaVersion {vault_data.get('schemaVersion')!r} is not supported; "
            f"expected {VAULT_SCHEMA_VERSION}. Add content (grammar|vocabulary) to every formats[] binding, "
            "then set schemaVersion to 2 on the vault and each archetype. The archetype-level skill is now an optional alias."
        )


def _validate_schema(vault_data: dict[str, Any]) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(vault_data), key=lambda err: list(err.path))
    if errors:
        first = errors[0]
        location = ".".join(str(part) for part in first.path) or "<root>"
        raise ValueError(f"Schema validation failed at {location}: {first.message}")


def validate_vault(
    vault_data: dict[str, Any],
    *,
    known_formats: dict[str, dict[str, str]] | None = None,
) -> None:
    """Validate structural schema, format references, error-pattern invariants, and scope."""
    _reject_old_shape(vault_data)
    _validate_schema(vault_data)
    formats_registry = known_formats if known_formats is not None else load_known_formats()

    seen_keys: set[str] = set()
    for arch in vault_data["archetypes"]:
        key = arch["archetypeKey"]
        if key in seen_keys:
            raise ValueError(f"Duplicate archetypeKey: {key}")
        seen_keys.add(key)

        if (arch["scope"] == "cross-unit") != (arch["unitCode"] == "cross-unit"):
            raise ValueError(f"{key}: scope '{arch['scope']}' mismatches unitCode '{arch['unitCode']}'")

        trap_tags = [ep["trapTag"] for ep in arch["errorPatterns"]]
        if len(set(trap_tags)) != len(trap_tags):
            raise ValueError(f"{key}: duplicate trapTag in errorPatterns")

        alias = arch.get("skill")
        if alias in ALIAS_CONTENT:
            for fmt in arch["formats"]:
                if fmt["content"] != ALIAS_CONTENT[alias]:
                    raise ValueError(f"{key}: skill alias '{alias}' conflicts with content of '{fmt['formatId']}'")

        bound_ids = [fmt["formatId"] for fmt in arch["formats"]]
        for fid in set(bound_ids) | set(arch["sourceCards"]):
            if fid not in formats_registry:
                raise ValueError(f"{key}: unknown formatId '{fid}'")

        if set(bound_ids) != set(arch["sourceCards"]):
            raise ValueError(f"{key}: formats[] and sourceCards[] must list the same formatIds")

        if arch["kind"] == "composite-pack":
            if len(arch["formats"]) < 2:
                raise ValueError(f"{key}: composite-pack must bind at least 2 formats")
            for fmt in arch["formats"]:
                app = fmt.get("applicability")
                if app and app["status"] == "conditional" and not app.get("notApplicableReason"):
                    raise ValueError(f"{key}: conditional format '{fmt['formatId']}' needs notApplicableReason")


def is_reviewed(archetype: Any) -> bool:
    """The one allowlist predicate: only an archetype whose status is exactly "reviewed" may be served or matched.

    Draft, retired, missing, miscased and unknown statuses are all out.
    """
    return isinstance(archetype, dict) and archetype.get("status") == "reviewed"


def select_active_archetypes(vault_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return only non-retired archetypes; retired objects are never silently selected."""
    return [arch for arch in vault_data["archetypes"] if arch["status"] != "retired"]


def validate_example_items(
    vault_data: dict[str, Any],
    examples_doc: dict[str, Any],
) -> None:
    """Validate reviewed example items against active archetypes and error-pattern feedback."""
    by_key = {arch["archetypeKey"]: arch for arch in vault_data["archetypes"]}
    for item in examples_doc.get("items", []):
        item_id = item["exampleId"]
        key = item["archetypeKey"]
        if key not in by_key:
            raise ValueError(f"{item_id}: unknown archetypeKey '{key}'")
        arch = by_key[key]
        if arch["status"] == "retired":
            raise ValueError(f"{item_id}: cannot target retired archetype '{key}'")

        bindings = {(fmt["formatId"], fmt["role"]): fmt for fmt in arch["formats"]}
        pair = (item["formatId"], item["role"])
        if pair not in bindings:
            raise ValueError(f"{item_id}: format '{pair[0]}' with role '{pair[1]}' not bound on '{key}'")

        status = item.get("status", "complete")
        if status == "not-applicable":
            app = bindings[pair].get("applicability", {})
            if app.get("status") != "conditional":
                raise ValueError(f"{item_id}: only conditional parts may be not-applicable")
            if not item.get("notApplicableReason"):
                raise ValueError(f"{item_id}: not-applicable item requires notApplicableReason")
            continue

        traps = {ep["trapTag"]: ep for ep in arch["errorPatterns"]}
        distractors = item.get("distractors", [])
        for distractor in distractors + item.get("trapTiles", []):
            tag = distractor.get("trapTag")
            if tag not in traps:
                raise ValueError(f"{item_id}: distractor trapTag '{tag}' missing from '{key}' errorPatterns")
            if not distractor.get("feedback") or not traps[tag].get("feedback"):
                raise ValueError(f"{item_id}: distractor '{tag}' must carry feedback")

        if distractors or "options" in item:
            options = item.get("options")
            if not options:
                raise ValueError(f"{item_id}: item with distractors needs an options list")
            if len(set(options)) != len(options):
                raise ValueError(f"{item_id}: duplicate options")
            if options.count(item["answerKey"]) != 1:
                raise ValueError(f"{item_id}: answerKey must appear exactly once in options")
            offered = [d["option"] for d in distractors]
            if len(set(offered)) != len(offered):
                raise ValueError(f"{item_id}: duplicate distractor option")
            if item["answerKey"] in offered:
                raise ValueError(f"{item_id}: answerKey is also offered as a distractor")
            wrong = set(options) - {item["answerKey"]}
            if wrong != set(offered):
                raise ValueError(f"{item_id}: every non-key option needs exactly one distractor entry")


def check_no_private_bank_leaks(
    tracked_paths: list[Path],
    *,
    forbidden_terms: set[str] | None = None,
) -> None:
    """Ensure tracked files contain no private vocabulary-bank terms or raw bank entries."""
    terms = {term.casefold() for term in (forbidden_terms or set()) if term.strip()}
    for path in tracked_paths:
        text = path.read_text(encoding="utf-8")
        if not terms:
            continue
        lowered = text.casefold()
        for term in sorted(terms):
            if re.search(rf"\b{re.escape(term)}\b", lowered):
                raise ValueError(f"Private-bank term '{term}' leaked into tracked file {path}")


MIN_PRIVATE_FRAGMENT_CHARS = 8


def scan_tracked_files_against_bank(
    tracked_paths: list[Path],
    bank_path: Path,
) -> dict[str, int] | None:
    """Local-only scan of tracked files against the real vocabulary bank.

    Returns None when the bank is absent (as in CI). Otherwise returns counts only and
    raises ValueError, also with counts only, when a bank sentence or Thai meaning of
    at least 8 characters appears verbatim. Bank words themselves are public vocabulary
    that may legitimately appear, so word overlap is reported as information, not failure.
    """
    if not bank_path.exists():
        return None
    entries = json.loads(bank_path.read_text(encoding="utf-8")).get("entries", [])
    fragments: set[str] = set()
    words: set[str] = set()
    for entry in entries:
        for field in ("sentence", "meaningTh"):
            value = (entry.get(field) or "").strip().casefold()
            if len(value) >= MIN_PRIVATE_FRAGMENT_CHARS:
                fragments.add(value)
        word = (entry.get("word") or "").strip().casefold()
        if word:
            words.add(word)
    fragment_hits = 0
    word_hits: set[str] = set()
    for path in tracked_paths:
        text = path.read_text(encoding="utf-8").casefold()
        fragment_hits += sum(1 for frag in fragments if frag in text)
        tokens = set(re.findall(r"[a-z']+", text))
        word_hits |= words & tokens
    counts = {
        "bankEntries": len(entries),
        "filesScanned": len(tracked_paths),
        "fragmentMatches": fragment_hits,
        "wordOverlapInformational": len(word_hits),
    }
    if fragment_hits:
        raise ValueError(f"Private-bank sentence or meaning found in tracked files; counts: {counts}")
    return counts


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BANK_PATH = REPO_ROOT / "progress" / "_english" / "vocab.json"


FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"


def _files_under(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts)


def tracked_archetype_files(
    vault_dir: Path = VAULT_DIR,
    fixtures_dir: Path = FIXTURES_DIR,
    item_banks_dir: Path = ITEM_BANKS_DIR,
) -> list[Path]:
    """Tracked vault, item bank, fixture and doc files that must never hold private-bank data."""
    files = _files_under(vault_dir)
    if item_banks_dir.is_dir():
        files += _files_under(item_banks_dir)
    files += [KNOWN_FORMATS_PATH, SCHEMA_PATH, CHANNELS_PATH, Path(__file__).with_name("format_schema.json")]
    if fixtures_dir.is_dir():
        for path in sorted(fixtures_dir.glob("english_*")):
            files += _files_under(path) if path.is_dir() else [path]
    files += [REPO_ROOT / "docs" / "english_archetypes.md"]
    return [path for path in files if path.exists()]


def unscanned_files(
    scanned: list[Path],
    vault_dir: Path = VAULT_DIR,
    fixtures_dir: Path = FIXTURES_DIR,
    item_banks_dir: Path = ITEM_BANKS_DIR,
) -> list[Path]:
    """Files under the vault or item-banks directories or named ``english_*`` in the fixtures that the scan list misses."""
    on_disk = _files_under(vault_dir)
    if item_banks_dir.is_dir():
        on_disk += _files_under(item_banks_dir)
    if fixtures_dir.is_dir():
        for path in sorted(fixtures_dir.glob("english_*")):
            on_disk += _files_under(path) if path.is_dir() else [path]
    scanned_set = {path.resolve() for path in scanned}
    return [path for path in on_disk if path.resolve() not in scanned_set]


def main(argv: list[str] | None = None) -> int:
    """Local-only privacy scan: ``python -m english_engine.archetype_vault --privacy-scan``."""
    import argparse

    parser = argparse.ArgumentParser(description="Local-only scan of tracked archetype files against the vocab bank.")
    parser.add_argument("--privacy-scan", action="store_true", required=True)
    parser.add_argument("--bank", type=Path, default=DEFAULT_BANK_PATH)
    args = parser.parse_args(argv)
    try:
        counts = scan_tracked_files_against_bank(tracked_archetype_files(), args.bank)
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1
    if counts is None:
        print("SKIPPED: vocabulary bank not found (expected in CI); no private-bank scan run.")
        return 0
    print(f"OK: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
