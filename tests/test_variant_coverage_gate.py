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
    assert "Similars are optional" in report
    assert f"target: {variant_bank.DEFAULT_MIN_VARIANTS} eligible variant per parent problem" in report
    for qid in ("Q01", "Q02"):
        assert f"WARNING Existing drill: {EXISTING_DRILL}/{qid} {ARCHETYPE} @ L2" in report
    assert "PRG-T99-C01" not in report


def test_new_drill_with_zero_similars_passes_the_gate_and_is_reported(
    synthetic_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_drill(synthetic_repo, UNIT, NEW_DRILL, problem_count=3)
    assert not (synthetic_repo / "drills/variants").exists()

    passed, report = variant_bank.check_coverage_gate(synthetic_repo, base_ref="HEAD")
    assert passed, report
    assert report.startswith("PASS Similar variant coverage report")
    for qid in ("Q01", "Q02", "Q03"):
        assert f"NOTE New drill: {NEW_DRILL}/{qid} {ARCHETYPE} @ L2" in report
    assert "FAIL" not in report
    assert variant_bank.main(["--coverage-gate", "--base-ref", "HEAD"]) == 0
    assert f"NOTE New drill: {NEW_DRILL}/Q01" in capsys.readouterr().out


def test_invalid_similar_still_fails_even_though_coverage_is_optional(
    synthetic_repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Coverage is optional, but a Similar that is present must still pass its own gates."""
    _write_drill(synthetic_repo, UNIT, NEW_DRILL)
    monkeypatch.setattr(variant_bank, "_run_problem_gates", lambda *args, **kwargs: None)
    monkeypatch.setattr(variant_bank, "check_variant_uniqueness", lambda *args: [])
    assert variant_bank.main(["--coverage-gate", "--base-ref", "HEAD"]) == 0
    capsys.readouterr()

    bank = synthetic_repo / "drills/variants" / f"{UNIT}.json"
    bad = {
        "variantId": f"VAR-{UNIT}-{ARCHETYPE}-01",
        "archetypeKey": ARCHETYPE,
        "sourceArchetype": ARCHETYPE,
        "level": 2,
    }  # no parentDrillId / parentProblemId
    _write(bank, {"unitCode": UNIT, "variants": [bad]})
    assert variant_bank.main(["--check", str(bank), "--base-ref", "HEAD", "--no-originality"]) == 1
    assert "need both 'parentDrillId' and 'parentProblemId'" in capsys.readouterr().out


def test_gate_reports_missing_links_for_each_question_in_a_new_drill(synthetic_repo: Path) -> None:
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
    assert passed
    assert f"NOTE New drill: {NEW_DRILL}/Q02 {ARCHETYPE} @ L2" in report
    assert f"{NEW_DRILL}/Q01" not in report

    _write(bank, {"variants": [variant, variant | {"variantId": "VAR-example-02", "parentProblemId": "Q02"}]})
    passed, report = variant_bank.check_coverage_gate(synthetic_repo, base_ref="HEAD")
    assert passed
    assert NEW_DRILL not in report


def test_coverage_gate_uses_event_base_sha(synthetic_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pr_base = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    _write_drill(synthetic_repo, UNIT, NEW_DRILL)
    subprocess.run(["git", "add", "drills"], check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "Previous push"],
        check=True,
    )
    push_before = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()

    assert variant_bank.main(["--coverage-gate", "--base-ref", pr_base]) == 0
    assert f"NOTE New drill: {NEW_DRILL}/Q01" in capsys.readouterr().out
    assert variant_bank.main(["--coverage-gate", "--base-ref", push_before]) == 0
    assert f"WARNING Existing drill: {NEW_DRILL}/Q01" in capsys.readouterr().out


@pytest.mark.parametrize("base_ref", ["0" * 40, ""])
def test_coverage_gate_treats_initial_push_as_empty_base(
    synthetic_repo: Path, capsys: pytest.CaptureFixture[str], base_ref: str
) -> None:
    assert variant_bank.main(["--coverage-gate", "--base-ref", base_ref]) == 0
    assert f"NOTE New drill: {EXISTING_DRILL}/Q01" in capsys.readouterr().out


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


@pytest.mark.parametrize("status", [None, "quarantined"])
def test_check_external_bank_requires_parent_fields(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, status: str | None
) -> None:
    monkeypatch.setenv("VARIANTS_DIR", str(tmp_path))
    monkeypatch.setattr(variant_bank, "_run_problem_gates", lambda *args, **kwargs: None)
    variant = {
        "variantId": f"VAR-{UNIT}-{ARCHETYPE}-01",
        "archetypeKey": ARCHETYPE,
        "sourceArchetype": ARCHETYPE,
        "level": 2,
    }
    if status is not None:
        variant["status"] = status
    _write(tmp_path / f"{UNIT}.json", {"unitCode": UNIT, "variants": [variant]})

    assert variant_bank.main(["--check", UNIT, "--no-originality"]) == 1
    assert "need both 'parentDrillId' and 'parentProblemId'" in capsys.readouterr().out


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


def test_duplicate_similar_still_fails_uniqueness_without_mocks() -> None:
    """Real (non-mocked) probe: a Similar that copies a drill problem is rejected, whatever the coverage policy."""
    drill_problem = {
        "id": "Q01",
        "archetypeKey": ARCHETYPE,
        "level": 2,
        "prompt": "Compute $2 + 3$.",
        "plainText": "2 + 3",
    }
    copy = {
        "variantId": f"VAR-{UNIT}-{ARCHETYPE}-01",
        "archetypeKey": ARCHETYPE,
        "level": 2,
        "prompt": "Compute $2 + 3$.",
        "plainText": "2 + 3",
    }
    errors = variant_bank.check_variant_uniqueness(copy, [(f"{EXISTING_DRILL}/Q01", drill_problem)])
    assert errors and "duplicates" in errors[0]
    fresh = copy | {"prompt": "Compute $4 + 9$.", "plainText": "4 + 9", "answerPlain": "13"}
    assert variant_bank.check_variant_uniqueness(fresh, [(f"{EXISTING_DRILL}/Q01", drill_problem)]) == []
