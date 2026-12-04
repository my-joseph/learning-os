"""Offline English format-card migration and catalogue invariants."""

import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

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
    """Convert the pre-foundation pilot shape without changing its identity or references."""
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


def merge_format_observations(current: dict, incoming: dict) -> dict:
    """Union validated observations for an existing format, refusing conflicting contracts."""
    identity = ("formatId", "skill", "stimulusRelation", "responseType", "check")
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


def vocabulary_shortfall(items: list[tuple[bool, bool]]) -> int:
    """Count missed placements from (format eligible, meaningful private word used) flags."""
    used = sum(eligible and uses_word for eligible, uses_word in items)
    return max(0, len(items) // 2 - used)


def write_migrated_pilot(
    source: Path, output: Path, *, verified_evidence: dict[tuple[str, str, str], dict] | None = None
) -> None:
    """Write a separate local catalogue, refusing to overwrite any file."""
    cards = [
        migrate_pilot_card(json.loads(line), verified_evidence=verified_evidence)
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
