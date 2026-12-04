import json
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator

from english_engine.format_cards import (
    SCHEMA_PATH,
    merge_format_observations,
    migrate_pilot_card,
    originality_requires_review,
    validate_catalogue_invariants,
    vocabulary_shortfall,
)
from scripts.source_find import _discover_source_pdfs, find_sources


def pilot_card(bands=("A1",)):
    return {
        "schemaVersion": 1,
        "formatId": "synthetic-format",
        "name": "Synthetic selection",
        "skill": "reading",
        "cefr": "A1",
        "instructionPattern": "Choose the value from the panel.",
        "responseType": "mc",
        "check": {"mode": "auto-exact", "notes": "Compare identifiers."},
        "traps": ["Uses a different row."],
        "personalVocabEligible": True,
        "accessibilityNotes": ["Label the choices."],
        "sourceRefs": [
            {
                "family": "Synthetic publisher",
                "url": f"https://example.invalid/asset#page={index + 1}",
                "locator": f"Activity {index + 1}",
                "allowedUse": "cores",
                "rights": "Synthetic fixture",
                "sourceBand": band,
            }
            for index, band in enumerate(bands)
        ],
    }


@pytest.fixture
def validator():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_schema_and_provenance(validator):
    legacy = pilot_card()
    migrated = migrate_pilot_card(legacy)
    validator.validate(migrated)
    assert migrated["formatId"] == legacy["formatId"]
    assert all(migrated["sourceRefs"][0][key] == value for key, value in legacy["sourceRefs"][0].items())
    assert migrated["sourceRefs"][0]["sectionId"] == migrate_pilot_card(legacy)["sourceRefs"][0]["sectionId"]
    assert migrated["sourceRefs"][0]["levelEvidence"]["status"] == "unverified"


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        (lambda card: card.update(instructionPattern="🧩" * 200), True),
        (lambda card: card.update(instructionPattern="🧩" * 201), False),
        (lambda card: card.update(sourceRefs=[]), False),
        (lambda card: card.update(judgedLevels=[{"level": "A1"}]), False),
        (lambda card: card.update(responseType="scalar"), False),
        (lambda card: card.update(schemaVersion=2), False),
        (lambda card: card["check"].update(mode="human-advisory"), False),
        (lambda card: card["sourceRefs"][0].update(url="file:///tmp/assets.pdf"), False),
        (lambda card: card["sourceRefs"][0].update(url="https://example.invalid/?token=fixture"), False),
        (lambda card: card["sourceRefs"][0].update(url="https://name:secret@example.invalid/file"), False),
        (lambda card: card["sourceRefs"][0].update(url="https://example.invalid/#token=fixture"), False),
        (lambda card: card["sourceRefs"][0].update(extra="field"), False),
        (lambda card: card["sourceRefs"][0].update(locator="q" * 201), False),
    ],
)
def test_schema_boundaries(validator, mutation, expected):
    card = migrate_pilot_card(pilot_card())
    mutation(card)
    assert validator.is_valid(card) is expected


@pytest.mark.parametrize("index", range(8))
def test_eight_unverified_a1_migration_cases(validator, index):
    # Match the measured seven unlabelled-only / one mixed A2 distribution.
    legacy = pilot_card(("unlabelled",) if index < 7 else ("unlabelled", "A2"))
    legacy["formatId"] = f"synthetic-format-{index}"
    result = migrate_pilot_card(legacy)
    validator.validate(result)
    assert "A1" not in result["observedLevels"]
    assert result["judgedLevels"][0]["status"] == "unverified"
    assert result["judgedLevels"][0]["level"] == "A1"
    assert "without a matching" in result["judgedLevels"][0]["reason"]
    assert [ref["sourceBand"] for ref in result["sourceRefs"]] == [ref["sourceBand"] for ref in legacy["sourceRefs"]]


def test_cross_level_observations_share_identity(validator):
    low = migrate_pilot_card(pilot_card(("A1",)))
    high = migrate_pilot_card(pilot_card(("B2",)))
    for original in (low, high):
        ref = original["sourceRefs"][0]
        evidence = {(ref["url"], ref["locator"], ref["sourceBand"]): ref["levelEvidence"]}
        verified = migrate_pilot_card(pilot_card((ref["sourceBand"],)), verified_evidence=evidence)
        original.update(verified)
    high["judgedLevels"] = []
    result = merge_format_observations(low, high)
    validator.validate(result)
    assert result["formatId"] == low["formatId"]
    assert result["observedLevels"] == ["A1", "B2"]
    assert len(result["sourceRefs"]) == 2
    assert merge_format_observations(result, high) == result
    wrong = deepcopy(high)
    wrong["responseType"] = "ordering"
    with pytest.raises(ValueError, match="contract mismatch"):
        merge_format_observations(result, wrong)
    result["observedLevels"] = ["A1", "A2", "B2"]
    with pytest.raises(ValueError, match="verified source evidence"):
        validate_catalogue_invariants(result)


@pytest.mark.parametrize(
    ("case", "distinctive", "components", "arrangement", "review"),
    [
        ("shared generic direction", False, 0, False, False),
        ("isolated ambiguous common phrase", False, 1, False, False),
        ("distinctive short phrasing", True, 1, False, True),
        ("multiple corroborating components", False, 2, False, True),
        ("reordered or translated distinctive arrangement", False, 0, True, True),
        ("no evidence from local comparison", False, 0, False, False),
    ],
)
def test_originality_triage_signals(case, distinctive, components, arrangement, review):
    assert (
        originality_requires_review(
            distinctive_detail=distinctive, corroborating_components=components, arrangement=arrangement
        )
        is review
    ), case


@pytest.mark.parametrize(
    ("items", "shortfall"),
    [
        ([], 0),
        ([(True, False)], 0),
        ([(True, True), (True, False), (False, True)], 0),
        ([(True, True), (True, False), (False, True), (False, False), (True, False)], 1),
        ([(True, False), (False, True), (False, False), (True, False)], 2),
        ([(True, True), (True, True)], 0),
    ],
)
def test_synthetic_vocab_quota(items, shortfall):
    assert vocabulary_shortfall(items) == shortfall


def test_legacy_discovery_never_indexes_english_pdfs(tmp_path):
    for folder in (
        "english",
        "cambridge-evolve",
        "cambridge-empower",
        "cambridge-yle",
        "britishcouncil-learnenglish",
        "cuny-esol",
        "synthetic-math",
    ):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "sample.pdf").touch()
    files, _ = _discover_source_pdfs(str(tmp_path))
    assert [entry[0] for entry in files] == ["synthetic-math/sample.pdf"]
    with pytest.raises(ValueError, match="English source planning is not implemented"):
        find_sources("ENG-T01-C01-U04", terms=["generic"], sources_dir=str(tmp_path))
