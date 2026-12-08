"""Offline English format-card migration and catalogue invariants."""

import argparse
import hashlib
import json
import os
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

from english_engine.skill_channels import normalise_card

SCHEMA_PATH = Path(__file__).with_name("format_schema.json")
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")


def _observed_levels(refs: list[dict]) -> list[str]:
    verified = {
        ref["sourceBand"]
        for ref in refs
        if ref["levelEvidence"] is not None and ref["levelEvidence"]["status"] == "verified"
    }
    return [level for level in LEVELS if level in verified]


def _observation_key(ref: dict) -> tuple[str, str, str]:
    return ref["sectionId"], ref["locator"], ref["sourceBand"]


def validate_catalogue_invariants(card: dict) -> None:
    """Check relationships after the card passes structural schema validation."""
    refs = card["sourceRefs"]
    if len({_observation_key(ref) for ref in refs}) != len(refs):
        raise ValueError("Duplicate source observation")
    if card["observedLevels"] != _observed_levels(refs):
        raise ValueError("Observed levels must match verified source evidence")
    judgments = card["judgedLevels"]
    if len({(entry["level"], entry["mappingVersion"]) for entry in judgments}) != len(judgments):
        raise ValueError("Duplicate level judgment")
    check = card["check"]
    if check["mode"].startswith("auto-") and check["partialCredit"] == "rubric":
        raise ValueError("Automatic checking cannot award rubric credit")


def _migrate_reference(ref: dict) -> dict:
    band = ref["sourceBand"]
    evidence = None
    if band in LEVELS:
        # These labels were recorded by the pilot. Registration verifies their
        # exact coverage before the future planner can use them.
        evidence = {
            "claim": f"Pilot reported publisher level {band}",
            "url": ref["url"],
            "coverage": ref["locator"],
            "status": "unverified",
        }
    parts = urlsplit(ref["url"])
    asset = parts._replace(fragment="").geturl()
    section_digest = hashlib.sha256(f"{asset}\n{ref['locator']}".encode()).hexdigest()[:24]
    return {**ref, "sectionId": f"pilot-{section_digest}", "levelEvidence": evidence}


def migrate_pilot_card(card: dict, *, verified_evidence: dict[tuple[str, str, str], dict] | None = None) -> dict:
    """Convert the pre-foundation pilot shape to a v1 foundation card (schema v2 comes from normalise_card)."""
    if card.get("schemaVersion") != 1 or "cefr" not in card:
        raise ValueError("Expected a pre-foundation pilot card with a target band")
    target = card["cefr"]
    if target not in LEVELS:
        raise ValueError("Unknown pilot target band")

    refs = [_migrate_reference(ref) for ref in card["sourceRefs"]]
    approved = verified_evidence or {}
    for ref in refs:
        key = ref["url"], ref["locator"], ref["sourceBand"]
        if key in approved and ref["levelEvidence"] is not None:
            ref["levelEvidence"] = {**approved[key], "status": "verified"}
    response = card["responseType"]
    label_recorded = any(ref["sourceBand"] == target for ref in refs)
    reason = "Pilot target. Publisher label was reported but exact section coverage awaits verification."
    if target in _observed_levels(refs):
        reason = "Pilot authoring target with a verified publisher label at its documented scope."
    if not label_recorded:
        reason = "Pilot authoring target without a matching publisher-labelled reference."
    result = {
        **{key: value for key, value in card.items() if key != "cefr"},
        "stimulusRelation": f"Pilot format: {card['formatId']}",
        "check": {
            **card["check"],
            "version": 1,
            "case": "not-applicable" if response in {"mc", "multi-select", "matching"} else "unverified",
            "punctuation": "not-applicable" if response in {"mc", "multi-select", "matching"} else "unverified",
            "partialCredit": "unverified",
        },
        "sourceRefs": refs,
        "observedLevels": _observed_levels(refs),
        "judgedLevels": [
            {
                "level": target,
                "reason": reason,
                "reviewer": "pilot author",
                "mappingVersion": "pilot",
                "status": "unverified",
            }
        ],
    }
    validate_catalogue_invariants(result)
    return result


def merge_format_observations(
    current: dict, incoming: dict, *, channels: dict[str, dict[str, str]] | None = None
) -> dict:
    """Union validated observations for an existing format, refusing conflicting contracts.

    Both cards are normalised to schema v2 first, so a v1 catalogue card merges with a v2 card.
    """
    current = normalise_card(current, channels)
    incoming = normalise_card(incoming, channels)
    identity = ("formatId", "skillChannel", "stimulusRelation", "responseType", "check")
    if any(current[field] != incoming[field] for field in identity):
        raise ValueError("Format contract mismatch")
    refs = {_observation_key(ref): ref for ref in current["sourceRefs"]}
    for ref in incoming["sourceRefs"]:
        key = _observation_key(ref)
        if key in refs and refs[key] != ref:
            raise ValueError("Conflicting evidence for a source observation")
        refs[key] = ref
    judgments = {(entry["level"], entry["mappingVersion"]): entry for entry in current["judgedLevels"]}
    for entry in incoming["judgedLevels"]:
        key = entry["level"], entry["mappingVersion"]
        if key in judgments and judgments[key] != entry:
            raise ValueError("Conflicting level judgment")
        judgments[key] = entry
    result = {
        **current,
        "sourceRefs": [refs[key] for key in sorted(refs)],
        "observedLevels": _observed_levels(list(refs.values())),
        "judgedLevels": [judgments[key] for key in sorted(judgments)],
    }
    validate_catalogue_invariants(result)
    return result


def write_migrated_pilot(
    source: Path,
    output: Path,
    *,
    verified_evidence: dict[tuple[str, str, str], dict] | None = None,
    channels: dict[str, dict[str, str]] | None = None,
) -> None:
    """Write a separate local catalogue, refusing to overwrite any file."""
    cards = [
        normalise_card(migrate_pilot_card(json.loads(line), verified_evidence=verified_evidence), channels)
        for line in source.read_text(encoding="utf-8").splitlines()
        if line
    ]
    if len({card["formatId"] for card in cards}) != len(cards):
        raise ValueError("Duplicate pilot format ID")
    payload = "".join(
        json.dumps(card, ensure_ascii=False) + "\n" for card in sorted(cards, key=lambda c: c["formatId"])
    )
    with output.open("x", encoding="utf-8") as handle:
        handle.write(payload)


def originality_requires_review(*, distinctive_detail: bool, corroborating_components: int, arrangement: bool) -> bool:
    """Triage comparison signals from a reviewer or local matcher. Never certify originality."""
    return distinctive_detail or corroborating_components >= 2 or arrangement


CORES_DIR = Path(__file__).resolve().parent.parent / "sources" / "_cores"
BACKUP_SUFFIX = ".pre-skillchannel"


def catalogue_files(directory: Path) -> list[Path]:
    """Live local catalogues. Frozen ``*.pre-*`` backups are never rewritten."""
    return sorted(path for path in directory.glob("ENG-*.jsonl") if ".pre-" not in path.name)


def migrate_catalogue_text(text: str, validator: Draft202012Validator, channels: dict | None) -> tuple[str, Counter]:
    """Upgrade every card of one catalogue file to v2 and validate it. Raises ValueError on any bad card."""
    stats: Counter = Counter()
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        card = json.loads(line)
        if "cefr" in card:
            # Pre-foundation pilot input: not a catalogue. It is upgraded by migrate_pilot_card plus
            # normalise_card when converted, so it is only checked against the table here.
            normalise_card(card, channels)
            stats["pilotShapeChecked"] += 1
            continue
        if card.get("schemaVersion") == 1:
            stats["upgraded"] += 1
        else:
            stats["alreadyV2"] += 1
        upgraded = normalise_card(card, channels)
        errors = list(validator.iter_errors(upgraded))
        if errors:
            raise ValueError(f"line {number}: schema validation failed")
        validate_catalogue_invariants(upgraded)
        stats[f"channel:{upgraded['skillChannel']}"] += 1
        lines.append(json.dumps(upgraded, ensure_ascii=False))
    if stats["pilotShapeChecked"] and lines:
        raise ValueError("A file mixes pilot-shape and foundation-shape cards")
    return "".join(f"{row}\n" for row in lines), stats


def migrate_catalogues(directory: Path, *, dry_run: bool, channels: dict | None = None) -> dict[str, int]:
    """Rewrite local ENG-*.jsonl catalogues to v2, backing each up first. Returns counts only.

    Everything is validated before anything is written, so a failure leaves all files untouched.
    """
    validator = Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    totals: Counter = Counter()
    totals["errors"] += 0
    pending: list[tuple[Path, str, str]] = []
    for path in catalogue_files(directory):
        original = path.read_text(encoding="utf-8")
        try:
            new_text, stats = migrate_catalogue_text(original, validator, channels)
        except ValueError as exc:
            totals["errors"] += 1
            totals["files"] += 1
            print(f"ERROR in catalogue file #{totals['files']}: {exc}")
            continue
        totals["files"] += 1
        totals.update(stats)
        if stats["upgraded"]:
            pending.append((path, original, new_text))
    totals["filesToRewrite"] = len(pending)
    if totals["errors"] or dry_run:
        return dict(totals)
    for path, _original, _new in pending:
        backup = path.with_name(path.stem + BACKUP_SUFFIX + path.suffix)
        if backup.exists():
            raise ValueError("A skillChannel backup already exists; move it aside first")
    for path, original, new_text in pending:
        backup = path.with_name(path.stem + BACKUP_SUFFIX + path.suffix)
        with backup.open("x", encoding="utf-8") as handle:
            handle.write(original)
        handle_fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".skillchannel-", suffix=".tmp")
        with os.fdopen(handle_fd, "w", encoding="utf-8") as handle:
            handle.write(new_text)
        os.replace(tmp_name, path)
    totals["rewritten"] = len(pending)
    return dict(totals)


def main(argv: list[str] | None = None) -> int:
    """``python -m english_engine.format_cards --migrate-skill-channel [--dry-run]``. Prints counts only."""
    parser = argparse.ArgumentParser(description="Migrate local ENG-*.jsonl format catalogues to schema v2.")
    parser.add_argument("--migrate-skill-channel", action="store_true", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--dir", type=Path, default=CORES_DIR)
    args = parser.parse_args(argv)
    if not args.dir.is_dir():
        print("SKIPPED: no local catalogue directory found.")
        return 0
    try:
        counts = migrate_catalogues(args.dir, dry_run=args.dry_run)
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"{'DRY-RUN' if args.dry_run else 'DONE'}: {counts}")
    return 1 if counts.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
