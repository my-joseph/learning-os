"""Per-parent Similar coverage, Git diff gating, and parent eligibility parity."""

import json
import subprocess
from pathlib import Path

import pytest

from math_engine import variant_bank

ROOT = Path(__file__).resolve().parents[1]
UNIT = "MTH-T99-C01"
EXISTING_DRILL = f"DRL-{UNIT}-01"
NEW_DRILL = f"DRL-{UNIT}-02"
ARCHETYPE = "synthetic-archetype"


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _write_drill(root: Path, scope: str, drill_id: str, problem_count: int = 1) -> None:
    doc = {
        "drillId": drill_id,
        "unitCode": scope,
        "problems": [{"id": f"Q0{i + 1}", "archetypeKey": ARCHETYPE, "level": 2} for i in range(problem_count)],
    }
    _write(root / "drills/data" / scope / f"{drill_id}.json", doc)


@pytest.fixture
def synthetic_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    _write_drill(tmp_path, UNIT, EXISTING_DRILL)
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "drills"], check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "Base"],
        check=True,
    )
    return tmp_path


def test_gate_warns_for_existing_drills_and_skips_prg(synthetic_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write_drill(synthetic_repo, UNIT, EXISTING_DRILL, problem_count=2)
    _write_drill(synthetic_repo, "PRG-T99-C01", "DRL-PRG-T99-C01-01")

    assert variant_bank.main(["--coverage-gate", "--base-ref", "HEAD"]) == 0
    report = capsys.readouterr().out
    assert f"trial minimum: {variant_bank.DEFAULT_MIN_VARIANTS} eligible variant per parent problem" in report
    for qid in ("Q01", "Q02"):
        assert f"WARNING Existing drill: {EXISTING_DRILL}/{qid} {ARCHETYPE} @ L2" in report
    assert "PRG-T99-C01" not in report


def test_gate_requires_links_for_each_question_in_a_new_drill(synthetic_repo: Path) -> None:
    _write_drill(synthetic_repo, UNIT, NEW_DRILL, problem_count=2)
    variant = {
        "variantId": "VAR-example-01",
        "archetypeKey": ARCHETYPE,
        "level": 2,
        "parentDrillId": NEW_DRILL,
        "parentProblemId": "Q01",
    }
    bank = synthetic_repo / "drills/variants" / f"{UNIT}.json"
    _write(bank, {"variants": [variant, variant | {"variantId": "VAR-example-02", "parentDrillId": EXISTING_DRILL}]})

    passed, report = variant_bank.check_coverage_gate(synthetic_repo, base_ref="HEAD")
    assert not passed
    assert f"FAIL New drill: {NEW_DRILL}/Q02 {ARCHETYPE} @ L2" in report
    assert f"{NEW_DRILL}/Q01" not in report

    _write(bank, {"variants": [variant, variant | {"variantId": "VAR-example-02", "parentProblemId": "Q02"}]})
    assert variant_bank.check_coverage_gate(synthetic_repo, base_ref="HEAD")[0]


def test_check_canonical_bank_does_not_treat_new_unlinked_stock_as_legacy(
    synthetic_repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(variant_bank, "_run_problem_gates", lambda *a, **kw: None)
    monkeypatch.setattr(variant_bank, "check_variant_uniqueness", lambda *a: [])
    legacy = {
        "variantId": f"VAR-{UNIT}-{ARCHETYPE}-01",
        "archetypeKey": ARCHETYPE,
        "sourceArchetype": ARCHETYPE,
        "level": 2,
    }
    bank = synthetic_repo / "drills/variants" / f"{UNIT}.json"
    _write(bank, {"unitCode": UNIT, "variants": [legacy]})
    subprocess.run(["git", "add", str(bank)], check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "Legacy bank"],
        check=True,
    )

    new = legacy | {"variantId": f"VAR-{UNIT}-{ARCHETYPE}-02"}
    _write(bank, {"unitCode": UNIT, "variants": [legacy, new]})
    assert variant_bank.main(["--check", str(bank), "--base-ref", "HEAD", "--no-originality"]) == 1
    outcome = capsys.readouterr().out
    assert f"[{new['variantId']}] New Similar variants need both" in outcome
    assert f"[{legacy['variantId']}] New Similar variants need both" not in outcome


def test_parent_selector_and_coverage_match_studio_fixture(tmp_path: Path) -> None:
    fixture = json.loads((ROOT / "tests/data/variant_parent_parity.json").read_text(encoding="utf-8"))
    drill, bank, eligible = (fixture[key] for key in ("drill", "bank", "eligible"))
    unit = bank["unitCode"]
    _write(tmp_path / f"{unit}.json", bank)
    for problem, expected in zip(drill["problems"], eligible, strict=True):
        assert [
            variant["variantId"]
            for variant in variant_bank.find_variants_for_problem(drill, problem, variants_dir=str(tmp_path))
        ] == expected

    coverage = variant_bank.compute_drill_coverage(drill, variants_dir=str(tmp_path))
    assert coverage["coveredProblems"] == 2
    assert [p["problemId"] for p in coverage["uncoveredProblems"]] == ["Q03"]
    assert [p["variantCount"] for p in coverage["problems"]] == list(map(len, eligible))

    prg = drill | {"subject": "PRG"}
    assert variant_bank.find_variants_for_problem(prg, drill["problems"][0], variants_dir=str(tmp_path)) == []
    assert variant_bank.compute_drill_coverage(prg, variants_dir=str(tmp_path))["problems"] == []


def test_link_parents_dry_run_and_metadata_only_apply_use_current_drill_ids(tmp_path: Path) -> None:
    unit = "MTH-T99-C01"
    current_id = f"DRL-{unit}-01"
    problems = [
        {"id": "Q01", "archetypeKey": "single", "level": 1},
        {"id": "Q02", "archetypeKey": "common", "level": 1},
        {"id": "Q03", "archetypeKey": "common", "level": 1},
    ]
    data = tmp_path / "data"
    variants = tmp_path / "variants"
    report = tmp_path / "similar-ambiguous.json"
    old = data / unit / f"DRL-{unit}-03.json"
    _write(old, {"drillId": old.stem, "unitCode": unit, "problems": problems})
    current_path = old.with_name(f"{current_id}.json")
    old.rename(current_path)
    _write(current_path, {"drillId": current_id, "unitCode": unit, "problems": problems})
    bank = {
        "unitCode": unit,
        "metadata": {"keep": True},
        "variants": [
            {"variantId": key, "archetypeKey": key, "level": 1, "prompt": f"Synthetic {key}"}
            for key in ("single", "common", "orphan")
        ],
    }
    bank["variants"].append(bank["variants"][0] | {"variantId": "quarantined", "status": "quarantined"})
    bank_path = variants / f"{unit}.json"
    _write(bank_path, bank)
    kwargs = {"variants_dir": str(variants), "data_root": str(data), "report_path": report}
    preview = variant_bank.link_variant_parents("all", **kwargs)
    assert preview == [{"bank": unit, "linked": 1, "ambiguous": 1, "orphan": 1, "orphanIds": ["orphan"]}]
    assert json.loads(bank_path.read_text()) == bank
    assert not report.exists()

    assert variant_bank.link_variant_parents("all", apply=True, **kwargs) == preview
    bank["variants"][0].update(parentDrillId=current_id, parentProblemId="Q01")
    assert json.loads(bank_path.read_text()) == bank
    assert json.loads(report.read_text()) == {
        "banks": {unit: [{"variantId": "common", "candidateProblemIds": [f"{current_id}/Q02", f"{current_id}/Q03"]}]}
    }
    assert variant_bank.link_variant_parents(unit, apply=True, **kwargs)[0]["linked"] == 0
