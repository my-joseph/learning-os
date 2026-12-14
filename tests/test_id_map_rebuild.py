"""rebuild_id_map never drops the static database keys or CON-* concept keys (issue ac0b1f)."""

import json

import pytest

import notion_sync.id_map as id_map


def test_rebuild_keeps_static_and_concept_keys(tmp_path, monkeypatch):
    disk = {"CON-DNS": {"id": "abc-123", "title": "DNS"}}
    (tmp_path / "id_map.json").write_text(json.dumps(disk), encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    def fake_query(db_id, token, filter_obj=None):
        if db_id == id_map.CONCEPT_VAULT_DB:
            return [{"id": "abc-123", "properties": {"Name": {"type": "title", "title": [{"plain_text": "DNS"}]}}}]
        return []

    monkeypatch.setattr(id_map, "query_all", fake_query)
    out = id_map.rebuild_id_map("token", {})
    assert out["DRILLS_DB"]["id"] == id_map.DRILLS_DB
    assert out["CONCEPT_VAULT_DB"]["id"] == id_map.CONCEPT_VAULT_DB
    assert out["CON-DNS"]["id"] == "abc-123"


def _page(page_id, full_id, title=None, archived=False):
    title = title or full_id
    return {
        "id": page_id,
        "archived": archived,
        "properties": {
            "Full ID": {"type": "rich_text", "rich_text": [{"plain_text": full_id}]},
            "Name": {"type": "title", "title": [{"plain_text": title}]},
            "Drill ID": {"type": "rich_text", "rich_text": [{"plain_text": full_id}]},
        },
    }


def test_rebuild_excludes_only_english_practice_and_drill_rows(monkeypatch):
    curriculum = [
        _page("topic", "ENG-T01"),
        _page("chapter", "ENG-T01-C01"),
        _page("unit", "ENG-T01-C01-U04"),
    ]
    drill_rows = [
        _page("mth", "DRL-MTH-T01-C01-U01-01"),
        _page("prg", "DRL-PRG-T01-C01-U01-01"),
        _page("lab", "LAB-PRG-T01-C01-01"),
        _page("eng-prac", "ENG-PRAC-ENG-T01-C01-U04-READING"),
        _page("eng-prac-2", "ENG-PRAC-REVIEW-WRITING"),
        _page("eng-drl", "DRL-ENG-T01-C01-U01-01"),
    ]

    def fake_query(db_id, token, filter_obj=None):
        if db_id == id_map.TOPICS_DB:
            return curriculum[:1]
        if db_id == id_map.CHAPTERS_DB:
            return curriculum[1:2]
        if db_id == id_map.UNITS_DB:
            return curriculum[2:]
        if db_id == id_map.DRILLS_DB:
            return drill_rows
        return []

    monkeypatch.setattr(id_map, "query_all", fake_query)
    out = id_map.rebuild_id_map("token", {})

    assert set(out) == {
        "DRILLS_DB",
        "CONCEPT_VAULT_DB",
        "ENG-T01",
        "ENG-T01-C01",
        "ENG-T01-C01-U04",
        "DRL-MTH-T01-C01-U01-01",
        "DRL-PRG-T01-C01-U01-01",
        "LAB-PRG-T01-C01-01",
    }


def test_save_id_map_accepts_legacy_curriculum_map(tmp_path):
    path = tmp_path / "id_map.json"
    legacy = {
        "DRILLS_DB": {"id": "db"},
        "CONCEPT_VAULT_DB": {"id": "vault"},
        "CON-DNS": {"id": "con"},
        "ENG-T01": {"id": "topic"},
        "ENG-T01-C01": {"id": "chapter"},
        "ENG-T01-C01-U04": {"id": "unit"},
        "DRL-MTH-T01-C01-U01-01": {"id": "mth"},
        "DRL-PRG-T01-C01-U01-01": {"id": "prg"},
        "LAB-PRG-T01-C01-01": {"id": "lab"},
    }
    id_map.save_id_map(legacy, path)
    assert json.loads(path.read_text(encoding="utf-8")) == legacy


def test_save_id_map_rejects_english_practice_without_touching_existing_file(tmp_path):
    path = tmp_path / "id_map.json"
    original = '{"sentinel": true}\n'
    path.write_text(original, encoding="utf-8")
    for key in ("ENG-PRAC-REVIEW-WRITING", "DRL-ENG-T01-C01-U01-01"):
        with pytest.raises(ValueError):
            id_map.save_id_map({key: {"id": "bad"}}, path)
        assert path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize(
    "value",
    ["  eng-prac-foo  ", "drl-eng-01", "Eng-Prac-Review-Reading"],
)
def test_excluded_eng_drill_ids_are_whitespace_and_case_insensitive(value):
    assert id_map.is_excluded_eng_drill_id(value)


@pytest.mark.parametrize("value", ["", "  ", None, 42, "ENG-T01", "DRL-MTH-T01-C01-U01-01"])
def test_non_eng_drill_ids_are_not_excluded(value):
    assert not id_map.is_excluded_eng_drill_id(value)


def test_rebuild_skips_archived_english_drill_rows(monkeypatch):
    def fake_query(db_id, token, filter_obj=None):
        if db_id == id_map.DRILLS_DB:
            return [_page("archived", "ENG-PRAC-ARCHIVED", archived=True)]
        return []

    monkeypatch.setattr(id_map, "query_all", fake_query)
    out = id_map.rebuild_id_map("token", {})
    assert "ENG-PRAC-ARCHIVED" not in out
