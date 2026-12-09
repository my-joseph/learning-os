"""Synthetic tests for English language-vault schema, examples, privacy, and gap report."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from english_engine.archetype_vault import (
    DEFAULT_BANK_PATH,
    VAULT_DIR,
    check_no_private_bank_leaks,
    load_known_formats,
    scan_tracked_files_against_bank,
    select_active_archetypes,
    tracked_archetype_files,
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
    keys = [a["archetypeKey"] for a in active]
    assert keys[:4] == [
        "c01-a-an-job",
        "c01-from-vs-nationality",
        "c01-whats-its",
        "vocab-word-pack",
    ]
    assert len(keys) == 12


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
    assert report["activeArchetypes"] == 12
    assert report["archetypesWithoutUsableFormat"] == []
    assert report["nonexistentFormatRefs"] == {}
    used = {fmt["formatId"] for arch in vault["archetypes"] for fmt in arch["formats"]}
    assert len(report["unusedFormats"]) == len(known) - len(used)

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


def _first_mc(examples: dict) -> dict:
    return next(item for item in examples["items"] if item["exampleId"] == "ex-a-mc")


def test_mc_without_distractors_or_options_fails():
    vault = _load_seed_vault()
    examples = _load_examples()
    probe = copy.deepcopy(examples)
    item = _first_mc(probe)
    item["distractors"] = []
    with pytest.raises(ValueError, match="every non-key option"):
        validate_example_items(vault, probe)
    probe = copy.deepcopy(examples)
    item = _first_mc(probe)
    del item["options"]
    with pytest.raises(ValueError, match="needs an options list"):
        validate_example_items(vault, probe)


def test_key_equal_to_distractor_fails():
    vault = _load_seed_vault()
    probe = copy.deepcopy(_load_examples())
    item = _first_mc(probe)
    item["distractors"][0]["option"] = item["answerKey"]
    with pytest.raises(ValueError, match="answerKey"):
        validate_example_items(vault, probe)


def test_duplicate_options_fail():
    vault = _load_seed_vault()
    probe = copy.deepcopy(_load_examples())
    item = _first_mc(probe)
    item["options"].append(item["options"][1])
    with pytest.raises(ValueError, match="duplicate options"):
        validate_example_items(vault, probe)


def test_three_way_reading_examples_cover_all_judgements():
    examples = _load_examples()
    reading = [i for i in examples["items"] if i["formatId"] == "reading-statement-check"]
    assert sorted(i["answerKey"] for i in reading) == ["contradicted", "not stated", "supported"]
    for item in reading:
        assert sorted(item["options"]) == ["contradicted", "not stated", "supported"]


def test_synthetic_bank_scan_reports_counts_only(tmp_path):
    bank = tmp_path / "vocab.json"
    bank.write_text(
        json.dumps({"entries": [{"word": "empty", "sentence": "Synthetic bank sentence alpha.", "meaningTh": "x"}]}),
        encoding="utf-8",
    )
    counts = scan_tracked_files_against_bank(tracked_archetype_files(), bank)
    assert counts is not None and counts["fragmentMatches"] == 0
    leaked = tmp_path / "tracked.md"
    leaked.write_text("Synthetic bank sentence alpha.", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        scan_tracked_files_against_bank([leaked], bank)
    assert "alpha" not in str(exc.value).casefold()
    assert "fragmentMatches" in str(exc.value)


def test_bank_scan_skips_when_bank_absent(tmp_path):
    assert scan_tracked_files_against_bank(tracked_archetype_files(), tmp_path / "missing.json") is None


def test_real_bank_scan_when_present_local_only():
    if not DEFAULT_BANK_PATH.exists():
        pytest.skip("vocabulary bank absent (CI); local-only scan skipped")
    counts = scan_tracked_files_against_bank(tracked_archetype_files(), DEFAULT_BANK_PATH)
    assert counts["fragmentMatches"] == 0


CHAPTER_UNITS = {
    "ENG-T01-C01": {"ENG-T01-C01-U03", "ENG-T01-C01-U05"},
    "ENG-T01-C03": {f"ENG-T01-C03-U0{n}" for n in range(1, 6)},
    "ENG-T01-C04": {f"ENG-T01-C04-U0{n}" for n in range(1, 6)},
}


@pytest.mark.parametrize("chapter", sorted(CHAPTER_UNITS))
def test_chapter_vaults_validate_and_cover_units(chapter):
    vault = json.loads((VAULT_DIR / f"{chapter}.json").read_text(encoding="utf-8"))
    assert vault["chapterCode"] == chapter
    validate_vault(vault)
    by_unit: dict[str, list[dict]] = {}
    for arch in vault["archetypes"]:
        by_unit.setdefault(arch["unitCode"], []).append(arch)
        assert arch["archetypeKey"].startswith(chapter[-3:].lower() + "-") or arch["scope"] == "cross-unit"
    assert CHAPTER_UNITS[chapter] <= set(by_unit)
    for unit in CHAPTER_UNITS[chapter]:
        assert len(by_unit[unit]) >= 2


@pytest.mark.parametrize("chapter", ["ENG-T01-C03", "ENG-T01-C04"])
def test_new_chapter_archetypes_are_unreviewed_and_reading_writing_only(chapter):
    vault = json.loads((VAULT_DIR / f"{chapter}.json").read_text(encoding="utf-8"))
    channels = json.loads((VAULT_DIR.parent / "format_channels.json").read_text(encoding="utf-8"))["channels"]
    for arch in vault["archetypes"]:
        assert arch["status"] == "draft"
        assert arch["usedContexts"] == []
        assert "skill" not in arch
        for fmt in arch["formats"]:
            assert channels[fmt["formatId"]]["skillChannel"] in {"reading", "writing"}


def test_c01_appended_archetypes_are_draft_and_seed_four_unchanged():
    vault = _load_seed_vault()
    assert [a["status"] for a in vault["archetypes"][:4]] == ["reviewed"] * 4
    assert all(a["status"] == "draft" for a in vault["archetypes"][4:])
    assert {a["unitCode"] for a in vault["archetypes"][4:]} == {"ENG-T01-C01-U03", "ENG-T01-C01-U05"}
