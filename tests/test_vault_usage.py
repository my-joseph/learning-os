"""S4 archetype usage report: current drills/variants vs git history of retired drills."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts import vault_report as vr

ROOT = Path(__file__).resolve().parents[1]


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def test_usage_report_separates_active_historical_only_and_unused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Build a tiny isolated git repo with 3 archetypes:
    # - arch-active: present in current drill + variant bank
    # - arch-retired: present in a deleted historical drill only
    # - arch-unused: never served
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test")

    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    (vault_dir / "MTH-T99-C01-U01.json").write_text(
        json.dumps(
            {
                "unitCode": "MTH-T99-C01-U01",
                "archetypes": [
                    {"archetypeKey": "arch-active", "unitCode": "MTH-T99-C01-U01", "level": 1},
                    {"archetypeKey": "arch-retired", "unitCode": "MTH-T99-C01-U01", "level": 2},
                    {"archetypeKey": "arch-unused", "unitCode": "MTH-T99-C01-U01", "level": 3},
                ],
            }
        ),
        encoding="utf-8",
    )

    data_unit = tmp_path / "drills" / "data" / "MTH-T99-C01-U01"
    data_unit.mkdir(parents=True)
    retired_drill = data_unit / "DRL-MTH-T99-C01-U01-01.json"
    retired_drill.write_text(
        json.dumps(
            {
                "drillId": "DRL-MTH-T99-C01-U01-01",
                "unitCode": "MTH-T99-C01-U01",
                "problems": [{"id": "Q01", "archetypeKey": "arch-retired", "level": 2}],
            }
        ),
        encoding="utf-8",
    )
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "add retired drill")

    retired_drill.unlink()
    active_drill = data_unit / "DRL-MTH-T99-C01-U01-02.json"
    active_drill.write_text(
        json.dumps(
            {
                "drillId": "DRL-MTH-T99-C01-U01-02",
                "unitCode": "MTH-T99-C01-U01",
                "problems": [{"id": "Q01", "archetypeKey": "arch-active", "level": 1}],
            }
        ),
        encoding="utf-8",
    )
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "retire first drill and add active drill")

    variants_dir = tmp_path / "drills" / "variants"
    variants_dir.mkdir(parents=True)
    (variants_dir / "MTH-T99-C01-U01.json").write_text(
        json.dumps(
            {
                "unitCode": "MTH-T99-C01-U01",
                "variants": [
                    {"variantId": "V1", "archetypeKey": "arch-active", "level": 1},
                    {"variantId": "V2", "archetypeKey": "arch-retired", "level": 2, "status": "quarantined"},
                ],
            }
        ),
        encoding="utf-8",
    )

    rep = vr.usage_report(
        "MTH-T99-C01-U01",
        vault_dir=str(vault_dir),
        data_root=str(tmp_path / "drills" / "data"),
        variants_dir=str(variants_dir),
        include_history=True,
        repo_root=str(tmp_path),
    )
    assert rep["archetypeCount"] == 3
    assert rep["activeCount"] == 1
    assert rep["historicalOnlyCount"] == 1
    assert rep["unusedCount"] == 1
    assert rep["everUsedCount"] == 2
    assert rep["unusedKeys"] == ["arch-unused"]
    rows = {r["key"]: r for r in rep["rows"]}
    assert rows["arch-active"]["status"] == "active"
    assert rows["arch-active"]["currentVariantLevels"] == {1: 1}
    assert rows["arch-retired"]["status"] == "historical-only"
    assert rows["arch-retired"]["currentVariantLevels"] == {}  # quarantined excluded
    assert rows["arch-retired"]["historicalDrillLevels"] == {2: 1}
    assert rows["arch-unused"]["status"] == "unused"

    # CLI --usage and --json output (unused listed first).
    monkeypatch.chdir(tmp_path)
    assert (
        vr.main(
            [
                "MTH-T99-C01-U01",
                "--usage",
                "--vault-dir",
                str(vault_dir),
                "--data-root",
                str(tmp_path / "drills" / "data"),
                "--variants-dir",
                str(variants_dir),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "1/3 active" in out and "2/3 ever-used" in out
    assert out.index("UNUSED") < out.index("HIST-ONLY") < out.index("ACTIVE")

    assert (
        vr.main(
            [
                "MTH-T99-C01-U01",
                "--usage",
                "--no-history",
                "--json",
                "--vault-dir",
                str(vault_dir),
                "--data-root",
                str(tmp_path / "drills" / "data"),
                "--variants-dir",
                str(variants_dir),
            ]
        )
        == 0
    )
    no_hist = json.loads(capsys.readouterr().out)
    assert no_hist["historicalOnlyCount"] == 0
    assert no_hist["unusedCount"] == 0
    assert no_hist["unknownCount"] == 2
    assert no_hist["unusedKeys"] == []
    assert {row["key"]: row["status"] for row in no_hist["rows"]} == {
        "arch-active": "active",
        "arch-retired": "unknown",
        "arch-unused": "unknown",
    }
    no_history_text = vr.format_usage_report(no_hist)
    assert "history disabled (--no-history)" in no_history_text
    assert "UNKNOWN" in no_history_text and "UNUSED" not in no_history_text

    shallow = tmp_path / "shallow"
    _git(tmp_path, "clone", "--depth=1", tmp_path.as_uri(), str(shallow))
    monkeypatch.chdir(shallow)
    shallow_args = ["MTH-T99-C01-U01", "--usage", "--vault-dir", "vault", "--variants-dir", str(variants_dir)]
    assert vr.main(shallow_args) == 0
    out = capsys.readouterr().out
    assert "history unavailable (shallow clone)" in out
    assert "UNKNOWN" in out and "UNUSED" not in out
    assert vr.main([*shallow_args, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["historyNotice"] == "history unavailable (shallow clone)"
    assert report["activeCount"] == 1 and report["unknownCount"] == 2
    assert report["unusedCount"] == report["historicalOnlyCount"] == 0


def test_only_active_variants_provide_usage_evidence(tmp_path: Path) -> None:
    unit = "MTH-T99-C01-U01"
    (tmp_path / f"{unit}.json").write_text(
        json.dumps(
            {
                "unitCode": unit,
                "archetypes": [{"archetypeKey": key, "unitCode": unit, "level": 1} for key in ("live", "legacy")],
            }
        ),
        encoding="utf-8",
    )
    variants_dir = tmp_path / "variants"
    variants_dir.mkdir()
    (variants_dir / f"{unit}.json").write_text(
        json.dumps(
            {
                "unitCode": unit,
                "variants": [
                    {"archetypeKey": "live", "level": 1},
                    {"archetypeKey": "legacy", "level": 1, "status": "quarantined"},
                ],
            }
        ),
        encoding="utf-8",
    )
    report = vr.usage_report(unit, str(tmp_path), str(tmp_path / "no-drills"), str(variants_dir), include_history=False)
    assert report["activeCount"] == report["everUsedCount"] == 1
    assert report["unusedKeys"] == []
    assert {row["key"]: row["status"] for row in report["rows"]} == {"live": "active", "legacy": "unknown"}
    assert report["missingBaseLevelKeys"] == ["legacy"]


def test_usage_report_on_real_repo_surfaces_active_and_retired_units() -> None:
    rep_u01 = vr.usage_report("MTH-T02-C01-U01", repo_root=str(ROOT))
    assert rep_u01["archetypeCount"] == 15
    # Active usage grows as drills are added; it never exceeds the vault.
    assert 12 <= rep_u01["activeCount"] <= rep_u01["archetypeCount"]
    chain = next(row for row in rep_u01["rows"] if row["key"] == "t02-c01-u01-mixed-operations-chain")
    # DRL-MTH-T02-C01-U01-03 serves the chain archetype, so it is active from current drills (history not needed).
    assert chain["status"] == "active"
    shallow = rep_u01["historyNotice"] == "history unavailable (shallow clone)"

    rep_retired = vr.usage_report("MTH-T02-C02-U05", repo_root=str(ROOT))
    assert rep_retired["activeCount"] == 0
    if shallow:
        assert rep_retired["historyNotice"] == "history unavailable (shallow clone)"
        assert rep_retired["unknownCount"] == rep_retired["archetypeCount"]
    else:
        assert rep_retired["historyNotice"] is None
        assert rep_retired["historicalOnlyCount"] >= 2


def test_usage_report_reads_every_retirement_of_a_reused_drill_path(tmp_path: Path) -> None:
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    unit = "MTH-T99-C01-U01"
    name = f"DRL-{unit}-01"
    data = tmp_path / "drills" / "data"
    drill = data / unit / f"{name}.json"
    drill.parent.mkdir(parents=True)
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    archetypes = [
        {"archetypeKey": key, "unitCode": unit, "level": level}
        for key, level in (("first-retired", 1), ("second-retired", 2))
    ]
    (vault_dir / f"{unit}.json").write_text(json.dumps({"unitCode": unit, "archetypes": archetypes}))
    for archetype in archetypes:
        problem = {**archetype, "id": "Q01"}
        drill.write_text(json.dumps({"drillId": name, "unitCode": unit, "problems": [problem]}))
        _git(tmp_path, "add", str(drill))
        _git(tmp_path, "commit", "-m", "serve drill")
        drill.unlink()
        _git(tmp_path, "add", "-u", str(drill))
        _git(tmp_path, "commit", "-m", "retire drill")

    report = vr.usage_report(unit, str(vault_dir), str(data), str(tmp_path / "variants"), repo_root=str(tmp_path))
    rows = {row["key"]: row for row in report["rows"]}
    assert report["historicalOnlyCount"] == 2
    assert report["unusedKeys"] == []
    assert rows["first-retired"]["historicalDrillLevels"] == {1: 1}
    assert rows["second-retired"]["historicalDrillLevels"] == {2: 1}
    assert all(row["status"] == "historical-only" for row in rows.values())


def test_history_excludes_drills_renumbered_through_a_reused_path(tmp_path: Path) -> None:
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    unit = "MTH-T99-C01-U01"
    folder = tmp_path / "drills" / "data" / unit
    folder.mkdir(parents=True)

    def serve(number: str, key: str) -> Path:
        drill_id = f"DRL-{unit}-{number}"
        path = folder / f"{drill_id}.json"
        document = {
            "drillId": drill_id,
            "localFilePath": path.relative_to(tmp_path).as_posix(),
            "problems": [{"archetypeKey": key, "level": 2, "metadata": [key] * 20}],
        }
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        return path

    retired = serve("01", "retired-at-first-path")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "serve original first drill")
    retired.unlink()
    serve("03", "moved-to-first-path")
    tail = serve("06", "moved-to-third-path")
    deleted = serve("04", "retired-during-renumber")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "retire original and serve more drills")
    serve("01", "moved-to-first-path")
    serve("03", "moved-to-third-path")
    tail.unlink()
    deleted.unlink()
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "renumber remaining drills")

    history, notice = vr._historical_deleted_drill_usage(str(tmp_path))
    assert notice is None
    assert history == {"retired-at-first-path": {2: 1}, "retired-during-renumber": {2: 1}}
