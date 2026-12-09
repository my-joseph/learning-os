"""No-diagnose-form gate (rule of 2026-12-09): new math drills and Similars reject diagnose-form / verify.flaw; legacy items stay valid via allowlist."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from math_engine import ai_drill_ingest, variant_bank

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = ROOT / ".claude" / "skills" / "new-math-drill" / "template"


def _template_draft() -> dict:
    return json.loads((TEMPLATE_DIR / "draft.json").read_text(encoding="utf-8"))


def _with_l2_parent(problem: dict, drills_data: Path) -> dict:
    unit = "MTH-TEMPLATE"
    drill_id = "DRL-MTH-TEMPLATE-01"
    unit_dir = drills_data / unit
    unit_dir.mkdir(parents=True, exist_ok=True)
    parent = copy.deepcopy(problem)
    parent["id"] = "Q01"
    (unit_dir / f"{drill_id}.json").write_text(
        json.dumps({"drillId": drill_id, "unitCode": unit, "problems": [parent]}),
        encoding="utf-8",
    )
    return problem | {"parentDrillId": drill_id, "parentProblemId": "Q01"}


@pytest.mark.parametrize(
    "mutator",
    [
        lambda p: p.__setitem__("form", "diagnose"),
        lambda p: p.__setitem__("verify", {"flaw": {"line": 1, "reason": "Sign error."}}),
        lambda p: p.__setitem__(
            "blindSolve",
            {
                "task": "diagnose",
                "setup": "given",
                "strategy": "prescribed",
                "check": "none",
                "reverse": False,
                "steps": 3,
            },
        ),
        lambda p: p.update(
            {
                "answerSpec": {"type": "choice", "options": ["Line 1", "Line 2"], "answer": "Line 1"},
                "verify": {"flaw": {"line": 1, "reason": "Sign error."}},
            }
        ),
    ],
    ids=["form-diagnose", "verify-flaw", "blind-solve-diagnose", "find-the-flaw-choice"],
)
def test_check_ai_drill_rejects_new_diagnose_problem(mutator) -> None:
    draft = _template_draft()
    prob = copy.deepcopy(draft["problems"][1])
    mutator(prob)
    draft["problems"] = [prob]

    errors = ai_drill_ingest.check_ai_drill(draft, vault_dir=str(TEMPLATE_DIR))
    assert any("Diagnose form" in err for err in errors), errors


def test_add_variants_rejects_new_similar_with_flaw(tmp_path: Path) -> None:
    draft = _template_draft()
    flaw_similar = _with_l2_parent(copy.deepcopy(draft["problems"][1]), tmp_path / "drills_data")
    flaw_similar["verify"] = {"flaw": {"line": 2, "reason": "Dropped minus sign."}}
    flaw_similar["review"] = {"verdict": "pass", "note": "Fixture flaw variant."}

    variants_dir = tmp_path / "variants"
    variants_dir.mkdir()
    with pytest.raises(variant_bank.VariantBankError, match="Diagnose form"):
        variant_bank.add_variants(
            {"unitCode": "MTH-TEMPLATE", "variants": [flaw_similar]},
            variants_dir=str(variants_dir),
            data_root=str(tmp_path / "drills_data"),
            vault_dir=str(TEMPLATE_DIR),
        )
    assert not (variants_dir / "MTH-TEMPLATE.json").exists()


def test_template_draft_passes_no_diagnose_gate() -> None:
    draft = _template_draft()
    for prob in draft["problems"]:
        assert not ai_drill_ingest.has_diagnose_form(prob)
    errors = ai_drill_ingest.check_ai_drill(draft, vault_dir=str(TEMPLATE_DIR))
    assert not any("Diagnose form" in err for err in errors), errors


def test_legacy_diagnose_baseline_covers_all_merged_items() -> None:
    baseline = ai_drill_ingest.load_diagnose_form_baseline(ROOT)
    found_drills: dict[str, list[str]] = {}
    for path in sorted((ROOT / "drills" / "data").glob("MTH-*/*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        drill_id = doc.get("drillId") or path.stem
        for prob in doc.get("problems", []):
            if ai_drill_ingest.has_diagnose_form(prob):
                ai_drill_ingest.validate_no_diagnose_form(prob, drill_id=drill_id, baseline=baseline)
                found_drills.setdefault(drill_id, []).append(str(prob.get("id")))

    found_variants: dict[str, list[str]] = {}
    for path in sorted((ROOT / "drills" / "variants").glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        unit_code = doc.get("unitCode") or path.stem
        for var in doc.get("variants", []):
            if ai_drill_ingest.has_diagnose_form(var):
                ai_drill_ingest.validate_no_diagnose_form(var, bank_unit=unit_code, baseline=baseline)
                found_variants.setdefault(unit_code, []).append(str(var.get("variantId")))

    assert found_drills == baseline["drills"]
    assert found_variants == baseline["variants"]


def test_load_diagnose_form_baseline_rejects_malformed_and_duplicates(tmp_path: Path) -> None:
    bad_path = tmp_path / ai_drill_ingest.DIAGNOSE_FORM_BASELINE_PATH
    bad_path.parent.mkdir(parents=True)

    bad_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ai_drill_ingest.AiContractError, match="Malformed baseline JSON"):
        ai_drill_ingest.load_diagnose_form_baseline(tmp_path)

    bad_path.write_text(json.dumps({"drills": {"D1": ["Q01", "Q01"]}, "variants": {}}), encoding="utf-8")
    with pytest.raises(ai_drill_ingest.AiContractError, match="Malformed diagnose-form baseline list"):
        ai_drill_ingest.load_diagnose_form_baseline(tmp_path)
