"""English curriculum entries remain usable without English drill rows."""

import json

from notion_sync import drill_sync, lab_sync
from scripts import doc_refs, drill_review, page_audit, weak_spots


def _id_map():
    return {
        "DRILLS_DB": {"id": "drills-db"},
        "CONCEPT_VAULT_DB": {"id": "vault-db"},
        "CON-READING": {"id": "concept-page"},
        "ENG-T01": {"id": "topic-page", "title": "English A1"},
        "ENG-T01-C01": {"id": "chapter-page", "title": "Profiles"},
        "ENG-T01-C01-U04": {"id": "unit-page", "title": "Daily routines"},
        "DRL-MTH-T01-C01-U01-01": {"id": "math-drill"},
        "DRL-PRG-T01-C01-U01-01": {"id": "code-drill"},
        "LAB-PRG-T01-C01-01": {"id": "lab-page"},
    }


def test_read_only_consumers_accept_curriculum_only_map(tmp_path, monkeypatch):
    id_map = _id_map()
    (tmp_path / "id_map.json").write_text(json.dumps(id_map), encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert page_audit.codes_in_scope("ENG-T01", id_map) == [
        "ENG-T01",
        "ENG-T01-C01",
        "ENG-T01-C01-U04",
    ]
    assert weak_spots._load_titles()["ENG-T01-C01-U04"] == "Daily routines"
    assert drill_review._load_id_map(str(tmp_path)) == id_map
    assert doc_refs.is_runtime_path("progress/_english/unified_results.json")


def test_drill_and_lab_routes_do_not_register_english_rows(tmp_path, monkeypatch):
    id_map = _id_map()
    drill_doc = {
        "unitCode": "ENG-T01-C01-U04",
        "problems": [{"unitCode": "ENG-T01-C01-U04", "references": []}],
    }
    assert drill_sync.covered_units(drill_doc, drill_doc["unitCode"], id_map) == ["ENG-T01-C01-U04"]
    assert not any(key.startswith(("ENG-PRAC-", "DRL-ENG-")) for key in id_map)

    lab_dir = tmp_path / "lab"
    lab_dir.mkdir()
    (lab_dir / "lab.config.json").write_text(
        json.dumps(
            {
                "labId": "LAB-PRG-T01-C01-01",
                "chapterCode": "ENG-T01-C01",
                "unitsUsed": ["ENG-T01-C01-U04"],
                "milestones": [],
            }
        ),
        encoding="utf-8",
    )
    map_path = tmp_path / "map.json"
    map_path.write_text(json.dumps(id_map), encoding="utf-8")
    result = lab_sync.sync_lab_to_notion(lab_dir, id_map_path=map_path, dry_run=True)
    assert result["synced"] and result["dryRun"]
    assert json.loads(map_path.read_text(encoding="utf-8")) == id_map
