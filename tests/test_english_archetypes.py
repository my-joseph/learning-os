"""Synthetic tests for English language-vault schema, examples, privacy, and gap report."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from english_engine.archetype_vault import (
    VAULT_DIR,
    check_no_private_bank_leaks,
    load_known_formats,
    select_active_archetypes,
    validate_example_items,
    validate_vault,
)
from scripts.english_archetype_gap import compute_archetype_gaps
from scripts.english_archetype_gap import main as gap_main

SEED_VAULT_PATH = VAULT_DIR / "ENG-T01-C01.json"
EXAMPLES_PATH = Path(__file__).parent / "fixtures" / "english_archetype_examples.json"


def _load_seed_vault() -> dict:
    return json.loads(SEED_VAULT_PATH.read_text(encoding="utf-8"))


def _load_examples() -> dict:
    return json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))


def test_seed_vault_and_reviewed_examples_are_valid():
    vault = _load_seed_vault()
    examples = _load_examples()
    validate_vault(vault)
    validate_example_items(vault, examples)
    active = select_active_archetypes(vault)
    assert [a["archetypeKey"] for a in active] == [
        "c01-a-an-job",
        "c01-from-vs-nationality",
        "c01-whats-its",
        "vocab-word-pack",
    ]


def test_retired_archetype_is_not_selected_and_cannot_serve_examples():
    vault = _load_seed_vault()
    vault["archetypes"][0]["status"] = "retired"
    assert all(a["archetypeKey"] != "c01-a-an-job" for a in select_active_archetypes(vault))
    with pytest.raises(ValueError, match="retired"):
        validate_example_items(vault, _load_examples())


def test_rejects_unknown_format_id_and_judged_without_reason():
    vault = _load_seed_vault()
    bad_fmt = copy.deepcopy(vault)
    bad_fmt["archetypes"][0]["formats"][0]["formatId"] = "nonexistent-format"
    bad_fmt["archetypes"][0]["sourceCards"][0] = "nonexistent-format"
    with pytest.raises(ValueError, match="unknown formatId"):
        validate_vault(bad_fmt)

    bad_level = copy.deepcopy(vault)
    bad_level["archetypes"][0]["level"] = {"targetBand": "A1", "evidence": "judged"}
    with pytest.raises(ValueError, match="Schema validation failed"):
        validate_vault(bad_level)


def test_rejects_unmapped_distractor_or_missing_feedback():
    vault = _load_seed_vault()
    examples = _load_examples()

    unmapped = copy.deepcopy(examples)
    unmapped["items"][0]["distractors"][0]["trapTag"] = "unknown-trap"
    with pytest.raises(ValueError, match="missing from"):
        validate_example_items(vault, unmapped)

    no_feedback = copy.deepcopy(examples)
    no_feedback["items"][0]["distractors"][0]["feedback"] = ""
    with pytest.raises(ValueError, match="must carry feedback"):
        validate_example_items(vault, no_feedback)


def test_rejects_not_applicable_on_required_format():
    vault = _load_seed_vault()
    examples = _load_examples()
    examples["items"][0]["status"] = "not-applicable"
    examples["items"][0]["notApplicableReason"] = "synthetic test"
    with pytest.raises(ValueError, match="only conditional parts"):
        validate_example_items(vault, examples)


def test_gap_report_on_seed_and_synthetic_broken_vault(capsys):
    vault = _load_seed_vault()
    known = load_known_formats()
    report = compute_archetype_gaps(vault, known)
    assert report["activeArchetypes"] == 4
    assert report["archetypesWithoutUsableFormat"] == []
    assert report["nonexistentFormatRefs"] == {}
    assert len(report["unusedFormats"]) == len(known) - 12

    broken = copy.deepcopy(vault)
    broken["archetypes"][0]["formats"] = [{"formatId": "missing-fmt", "role": "recognise"}]
    broken_report = compute_archetype_gaps(broken, known)
    assert broken_report["archetypesWithoutUsableFormat"] == ["c01-a-an-job"]
    assert broken_report["nonexistentFormatRefs"] == {"c01-a-an-job": ["missing-fmt"]}

    assert gap_main(["--json"]) == 0
    captured = json.loads(capsys.readouterr().out)
    assert captured["chapterCode"] == "ENG-T01-C01"


def test_privacy_check_detects_synthetic_private_bank_leak(tmp_path):
    check_no_private_bank_leaks(
        [SEED_VAULT_PATH, EXAMPLES_PATH],
        forbidden_terms={"synthprivateword", "secretvocabtoken"},
    )
    leaked = tmp_path / "tracked.json"
    leaked.write_text('{"word": "synthprivateword"}', encoding="utf-8")
    with pytest.raises(ValueError, match="leaked"):
        check_no_private_bank_leaks([leaked], forbidden_terms={"synthprivateword"})
