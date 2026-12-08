"""Schema split 1a: skillChannel on format cards, content per archetype binding. Synthetic data only."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from english_engine import archetype_vault as av
from english_engine.format_cards import (
    BACKUP_SUFFIX,
    catalogue_files,
    merge_format_observations,
    migrate_catalogues,
    migrate_pilot_card,
)
from english_engine.format_cards import main as migrate_main
from english_engine.skill_channels import (
    CHANNELS,
    channel_card_counts,
    check_channel_table_consistency,
    load_channel_table,
    normalise_card,
    require_selectable_channel,
    selectable_channels,
)
from tests.test_english_format_cards import pilot_card

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_CATALOGUE = REPO_ROOT / "sources" / "_cores" / "ENG-formats-v1.jsonl"
TABLE = load_channel_table()
KNOWN = json.loads(av.KNOWN_FORMATS_PATH.read_text(encoding="utf-8"))["formats"]


def v1_card(format_id="grammar-form-choice", skill="grammar"):
    card = pilot_card()
    card.update(formatId=format_id, skill=skill)
    return migrate_pilot_card(card)


# --- channel table -----------------------------------------------------------------------------


def test_table_covers_exactly_the_45_snapshot_formats_with_one_channel_each():
    assert len(KNOWN) == 45
    assert set(TABLE) == set(KNOWN)
    assert all(row["skillChannel"] in CHANNELS and row["reason"].strip() for row in TABLE.values())
    counts = channel_card_counts({fid: {"skillChannel": row["skillChannel"]} for fid, row in TABLE.items()})
    assert counts == {"listening": 0, "speaking": 0, "reading": 35, "writing": 10}


def test_snapshot_skill_channel_agrees_with_table_and_loads():
    check_channel_table_consistency(KNOWN, TABLE)
    loaded = av.load_known_formats()
    assert all(loaded[fid]["skillChannel"] == TABLE[fid]["skillChannel"] for fid in TABLE)


def test_table_is_judged_not_derived_from_prefix_or_response_type():
    # Grammar typed/ordering cards are writing, grammar choice cards are reading; one writing-prefixed card is reading.
    assert TABLE["grammar-typed-gap"]["skillChannel"] == "writing"
    assert TABLE["grammar-form-choice"]["skillChannel"] == "reading"
    assert TABLE["writing-select-letter-conventions"]["skillChannel"] == "reading"
    # A writing- prefix does not decide the channel: marking given positions and copying from a record are reading.
    assert TABLE["writing-mark-word-boundaries"]["skillChannel"] == "reading"
    assert TABLE["writing-transfer-record-to-form"]["skillChannel"] == "reading"
    assert {TABLE[f]["skillChannel"] for f in KNOWN if KNOWN[f]["responseType"] == "gap-fill"} == {"reading", "writing"}


def test_consistency_check_runs_for_any_spelling_of_the_committed_snapshot_path(monkeypatch):
    # A relative or un-normalised spelling of the committed path still gets the table gate.
    folder = av.KNOWN_FORMATS_PATH.parent
    monkeypatch.chdir(folder)
    assert av.load_known_formats(Path("known_format_ids.json")) == av.load_known_formats()
    spelled = folder / ".." / folder.name / "known_format_ids.json"
    assert spelled != av.KNOWN_FORMATS_PATH
    monkeypatch.setattr(av, "load_channel_table", lambda: {})
    with pytest.raises(ValueError, match="missing from the channel table"):
        av.load_known_formats(spelled)
    with pytest.raises(ValueError, match="missing from the channel table"):
        av.load_known_formats(Path("known_format_ids.json"))


def test_extra_table_row_is_an_error():
    table = deepcopy(TABLE)
    table["invented-format"] = {"skillChannel": "reading", "legacySkill": "reading", "reason": "Synthetic row."}
    with pytest.raises(ValueError, match="unknown formats"):
        check_channel_table_consistency(KNOWN, table)


def test_format_missing_from_table_is_an_error():
    table = deepcopy(TABLE)
    del table["grammar-typed-gap"]
    with pytest.raises(ValueError, match="missing from the channel table"):
        check_channel_table_consistency(KNOWN, table)
    with pytest.raises(ValueError, match="missing from the channel table"):
        normalise_card(v1_card("grammar-typed-gap"), table)


def test_snapshot_channel_disagreement_is_an_error():
    known = deepcopy(KNOWN)
    known["grammar-typed-gap"]["skillChannel"] = "reading"
    with pytest.raises(ValueError, match="disagrees"):
        check_channel_table_consistency(known, TABLE)


def test_local_catalogue_agrees_with_table_when_present():
    if not LOCAL_CATALOGUE.exists():
        pytest.skip("local catalogue not present (expected in CI)")
    cards = [json.loads(line) for line in LOCAL_CATALOGUE.read_text(encoding="utf-8").splitlines() if line]
    assert {card["formatId"] for card in cards} == set(TABLE)
    for card in cards:
        upgraded = normalise_card(card)
        assert upgraded["skillChannel"] == TABLE[card["formatId"]]["skillChannel"]
        assert upgraded["responseType"] == KNOWN[card["formatId"]]["responseType"]
        assert upgraded["check"]["mode"] == KNOWN[card["formatId"]]["checkMode"]


# --- card loading ------------------------------------------------------------------------------


def test_v1_card_migrates_through_the_table_and_keeps_the_alias():
    upgraded = normalise_card(v1_card("grammar-typed-gap", "grammar"))
    assert upgraded["schemaVersion"] == 2
    assert upgraded["skillChannel"] == "writing"
    assert upgraded["skill"] == "grammar"
    assert list(upgraded).index("skillChannel") == list(upgraded).index("skill") + 1


def test_v1_migration_never_maps_by_response_type():
    card = v1_card("grammar-typed-gap", "grammar")
    card["responseType"] = "mc"  # an mc-looking card must still take its channel from the table
    assert normalise_card(card)["skillChannel"] == "writing"


def test_card_with_conflicting_skill_channel_is_an_error():
    card = normalise_card(v1_card("grammar-typed-gap", "grammar"))
    card["skillChannel"] = "reading"
    with pytest.raises(ValueError, match="skillChannel conflicts"):
        normalise_card(card)


def test_card_with_conflicting_legacy_skill_is_an_error():
    card = normalise_card(v1_card("grammar-typed-gap", "grammar"))
    card["skill"] = "writing"
    with pytest.raises(ValueError, match="skill conflicts"):
        normalise_card(card)
    with pytest.raises(ValueError, match="legacy skill disagrees"):
        normalise_card(v1_card("grammar-typed-gap", "vocab"))


def test_v1_card_with_skill_channel_and_v2_card_without_are_errors():
    mixed = v1_card()
    mixed["skillChannel"] = "reading"
    with pytest.raises(ValueError, match="must not carry"):
        normalise_card(mixed)
    v2 = normalise_card(v1_card())
    del v2["skillChannel"]
    with pytest.raises(ValueError, match="skillChannel is required"):
        normalise_card(v2)
    v2["skillChannel"] = "reading"
    v2["schemaVersion"] = 3
    with pytest.raises(ValueError, match="Unsupported"):
        normalise_card(v2)


def test_merge_of_v1_and_v2_card_uses_skill_channel_identity():
    old = v1_card()
    new = normalise_card(v1_card())
    assert merge_format_observations(old, new)["skillChannel"] == "reading"
    other = deepcopy(new)
    other["stimulusRelation"] = "A different contract."
    with pytest.raises(ValueError, match="contract mismatch"):
        merge_format_observations(old, other)


# --- channel selection -------------------------------------------------------------------------


def test_channels_with_zero_cards_are_not_selectable():
    known = av.load_known_formats()
    assert selectable_channels(known) == ["reading", "writing"]
    assert require_selectable_channel("reading", known) == "reading"
    for empty in ("listening", "speaking"):
        with pytest.raises(ValueError, match="no format cards"):
            require_selectable_channel(empty, known)
    with pytest.raises(ValueError, match="Unknown"):
        require_selectable_channel("vocab", known)


def test_channel_becomes_selectable_once_a_card_exists():
    known = {"synthetic-listen": {"skillChannel": "listening"}, "synthetic-read": {"skillChannel": "reading"}}
    assert selectable_channels(known) == ["listening", "reading"]
    assert require_selectable_channel("listening", known) == "listening"


# --- vault -------------------------------------------------------------------------------------


def seed():
    return json.loads((av.VAULT_DIR / "ENG-T01-C01.json").read_text(encoding="utf-8"))


def test_seed_vault_has_content_per_binding_and_pack_binds_a_grammar_format_as_vocabulary():
    vault = seed()
    av.validate_vault(vault)
    by_key = {a["archetypeKey"]: a for a in vault["archetypes"]}
    pack = by_key["vocab-word-pack"]
    assert {f["content"] for f in pack["formats"]} == {"vocabulary"}
    assert any(f["formatId"].startswith("grammar-") for f in pack["formats"])
    assert {f["content"] for f in by_key["c01-a-an-job"]["formats"]} == {"grammar"}


def test_old_shape_vault_fails_with_a_clear_message():
    vault = seed()
    vault["schemaVersion"] = 1
    with pytest.raises(ValueError, match="schemaVersion 1 is not supported.*content"):
        av.validate_vault(vault)


def test_v2_binding_without_content_fails():
    vault = seed()
    del vault["archetypes"][0]["formats"][0]["content"]
    with pytest.raises(ValueError, match="content"):
        av.validate_vault(vault)


def test_unknown_content_value_and_archetype_v1_in_v2_vault_fail():
    vault = seed()
    vault["archetypes"][0]["formats"][0]["content"] = "reading"
    with pytest.raises(ValueError, match="Schema validation"):
        av.validate_vault(vault)
    vault = seed()
    vault["archetypes"][0]["schemaVersion"] = 1
    with pytest.raises(ValueError, match="Schema validation"):
        av.validate_vault(vault)


def test_archetype_skill_alias_is_optional_and_must_agree_with_content():
    vault = seed()
    del vault["archetypes"][0]["skill"]
    av.validate_vault(vault)
    vault = seed()
    vault["archetypes"][0]["formats"][0]["content"] = "vocabulary"
    with pytest.raises(ValueError, match="alias.*conflicts"):
        av.validate_vault(vault)


def test_local_catalogue_cross_check_rejects_channel_mismatch(tmp_path):
    card = normalise_card(v1_card("grammar-typed-gap", "grammar"))
    card["skillChannel"] = "reading"  # a hand-edited catalogue must not slip past the snapshot gate
    path = tmp_path / "catalogue.jsonl"
    path.write_text(json.dumps(card) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="conflicts"):
        av.load_known_formats(catalogue_path=path)


# --- privacy scan coverage ---------------------------------------------------------------------


def test_new_tracked_files_are_in_the_privacy_scan():
    tracked = av.tracked_archetype_files()
    assert av.CHANNELS_PATH in tracked
    assert av.KNOWN_FORMATS_PATH in tracked
    assert av.unscanned_files(tracked) == []


def test_unscanned_vault_or_fixture_file_is_detected(tmp_path):
    vault_dir = tmp_path / "language_vault"
    fixtures = tmp_path / "fixtures"
    (vault_dir / "nested").mkdir(parents=True)
    fixtures.mkdir()
    (vault_dir / "a.json").write_text("{}", encoding="utf-8")
    (fixtures / "english_new_fixture.json").write_text("{}", encoding="utf-8")
    (fixtures / "math_other.json").write_text("{}", encoding="utf-8")
    scanned = av.tracked_archetype_files(vault_dir, fixtures)
    assert av.unscanned_files(scanned, vault_dir, fixtures) == []
    (vault_dir / "nested" / "late.md").write_text("x", encoding="utf-8")
    (fixtures / "english_late.json").write_text("{}", encoding="utf-8")
    missed = {p.name for p in av.unscanned_files(scanned, vault_dir, fixtures)}
    assert missed == {"late.md", "english_late.json"}


# --- migration command -------------------------------------------------------------------------


def write_catalogue(directory: Path, name: str, cards: list[dict]) -> Path:
    path = directory / name
    path.write_text("".join(json.dumps(card) + "\n" for card in cards), encoding="utf-8")
    return path


def test_migration_dry_run_prints_counts_only_and_writes_nothing(tmp_path, capsys):
    path = write_catalogue(tmp_path, "ENG-formats-v1.jsonl", [v1_card("grammar-typed-gap", "grammar"), v1_card()])
    before = path.read_text(encoding="utf-8")
    assert migrate_main(["--migrate-skill-channel", "--dry-run", "--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "'upgraded': 2" in out and "'channel:writing': 1" in out and "'channel:reading': 1" in out
    assert "grammar-typed-gap" not in out and "Synthetic" not in out
    assert path.read_text(encoding="utf-8") == before
    assert list(tmp_path.iterdir()) == [path]


def test_migration_rewrites_with_backup_and_is_idempotent(tmp_path):
    original = [v1_card("grammar-typed-gap", "grammar"), v1_card()]
    path = write_catalogue(tmp_path, "ENG-formats-v1.jsonl", original)
    frozen = write_catalogue(tmp_path, "ENG-formats-v1.pre-old.jsonl", original)
    frozen_text = frozen.read_text(encoding="utf-8")
    counts = migrate_catalogues(tmp_path, dry_run=False)
    assert counts["rewritten"] == 1 and counts["errors"] == 0
    backup = tmp_path / f"ENG-formats-v1{BACKUP_SUFFIX}.jsonl"
    assert [json.loads(line) for line in backup.read_text(encoding="utf-8").splitlines()] == original
    migrated = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [c["schemaVersion"] for c in migrated] == [2, 2]
    assert [c["skillChannel"] for c in migrated] == ["writing", "reading"]
    # Nothing but schemaVersion and the new field changed.
    for old, new in zip(original, migrated, strict=True):
        assert {k: v for k, v in new.items() if k != "skillChannel"} == {**old, "schemaVersion": 2}
    assert frozen.read_text(encoding="utf-8") == frozen_text
    assert catalogue_files(tmp_path) == [path]
    again = migrate_catalogues(tmp_path, dry_run=False)
    assert again["rewritten"] == 0 and again["alreadyV2"] == 2


def test_migration_with_one_bad_card_writes_nothing(tmp_path, capsys):
    good = write_catalogue(tmp_path, "ENG-a.jsonl", [v1_card()])
    bad = write_catalogue(tmp_path, "ENG-b.jsonl", [v1_card("not-in-the-table")])
    before = (good.read_text(encoding="utf-8"), bad.read_text(encoding="utf-8"))
    assert migrate_main(["--migrate-skill-channel", "--dir", str(tmp_path)]) == 1
    assert (good.read_text(encoding="utf-8"), bad.read_text(encoding="utf-8")) == before
    assert not list(tmp_path.glob("*pre-skillchannel*"))
    assert "errors" in capsys.readouterr().out


def test_migration_skips_pilot_shape_input_and_refuses_existing_backup(tmp_path):
    pilot = pilot_card()
    pilot.update(formatId="grammar-typed-gap", skill="grammar")
    pilot_path = write_catalogue(tmp_path, "ENG-A1-formats.jsonl", [pilot])
    before = pilot_path.read_text(encoding="utf-8")
    counts = migrate_catalogues(tmp_path, dry_run=False)
    assert counts["pilotShapeChecked"] == 1 and counts["rewritten"] == 0
    assert pilot_path.read_text(encoding="utf-8") == before
    write_catalogue(tmp_path, "ENG-formats-v1.jsonl", [v1_card()])
    (tmp_path / f"ENG-formats-v1{BACKUP_SUFFIX}.jsonl").write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError, match="backup already exists"):
        migrate_catalogues(tmp_path, dry_run=False)
    assert (tmp_path / f"ENG-formats-v1{BACKUP_SUFFIX}.jsonl").read_text(encoding="utf-8") == "keep"


def test_migration_skips_when_no_local_directory(tmp_path, capsys):
    assert migrate_main(["--migrate-skill-channel", "--dry-run", "--dir", str(tmp_path / "missing")]) == 0
    assert "SKIPPED" in capsys.readouterr().out
