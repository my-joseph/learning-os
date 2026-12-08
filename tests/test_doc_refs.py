"""Tests for scripts/doc_refs.py using isolated temporary repo fixtures."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.doc_refs import (
    check_changed_docs,
    check_doc_files,
    check_rule_facts,
    glob_match,
    has_docs_updated_ack,
    main,
)


def _init_min_repo(root: Path) -> None:
    """Create minimal directory layout for doc_refs fixture tests."""
    (root / ".claude" / "skills" / "demo-skill").mkdir(parents=True)
    (root / ".claude" / "skills" / "demo-skill" / "SKILL.md").write_text("# Demo skill\n", encoding="utf-8")
    (root / "rules").mkdir()
    (root / "docs").mkdir()
    (root / "scripts").mkdir()
    (root / "practice-studio").mkdir()
    (root / "practice-studio" / "package.json").write_text(
        json.dumps({"name": "practice-studio", "scripts": {"lint": "next lint", "build": "next build"}}),
        encoding="utf-8",
    )
    (root / "scripts" / "__init__.py").write_text("", encoding="utf-8")
    (root / "scripts" / "sample_cli.py").write_text(
        "import argparse\n"
        "ap = argparse.ArgumentParser()\n"
        "ap.add_argument('--check', action='store_true')\n"
        "ap.add_argument('--unit', default='')\n"
        "if __name__ == '__main__':\n"
        "    ap.parse_args()\n",
        encoding="utf-8",
    )


def test_valid_references_and_ignored_placeholders(tmp_path: Path) -> None:
    _init_min_repo(tmp_path)
    (tmp_path / "CLAUDE.md").write_text(
        "- Read `rules/*.md`, `scripts/sample_cli.py`, and `sources/<UNIT>/notes.md`.\n"
        "- Ignored runtime dirs: `progress/run.json`, `pilot/out.txt`, `scratch/tmp.json`, `drills/workspace/D1/`.\n"
        "- Run `python -m scripts.sample_cli --check --unit <UNIT>`.\n"
        "- Studio: in `practice-studio/`, run `npm run lint` and `npm run build`.\n"
        "- Use the `demo-skill` skill.\n",
        encoding="utf-8",
    )
    issues = check_doc_files(tmp_path, python_exe=sys.executable)
    assert issues == []


def test_broken_path_detected(tmp_path: Path) -> None:
    _init_min_repo(tmp_path)
    (tmp_path / "rules" / "01_test.md").write_text(
        "See `scripts/does_not_exist.py` and `practice-studio/src/missing.ts`.\n",
        encoding="utf-8",
    )
    issues = check_doc_files(tmp_path, python_exe=sys.executable)
    refs = {(i.file, i.line, i.reference) for i in issues}
    assert ("rules/01_test.md", 1, "scripts/does_not_exist.py") in refs
    assert ("rules/01_test.md", 1, "practice-studio/src/missing.ts") in refs


def test_missing_python_module_detected(tmp_path: Path) -> None:
    _init_min_repo(tmp_path)
    (tmp_path / "CLAUDE.md").write_text(
        "Run `.venv/bin/python -m scripts.no_such_module --check`.\n",
        encoding="utf-8",
    )
    issues = check_doc_files(tmp_path, python_exe=sys.executable)
    assert len(issues) == 1
    assert issues[0].reference == "python -m scripts.no_such_module"
    assert "does not exist" in issues[0].problem


def test_missing_cli_flag_detected(tmp_path: Path) -> None:
    _init_min_repo(tmp_path)
    (tmp_path / "CLAUDE.md").write_text(
        "Run `python -m scripts.sample_cli --check --bogus-flag`.\n",
        encoding="utf-8",
    )
    issues = check_doc_files(tmp_path, python_exe=sys.executable)
    assert len(issues) == 1
    assert issues[0].reference == "python -m scripts.sample_cli --bogus-flag"
    assert "--bogus-flag" in issues[0].problem


def test_subcommand_cli_flags_checked(tmp_path: Path) -> None:
    _init_min_repo(tmp_path)
    (tmp_path / "scripts" / "sub_cli.py").write_text(
        "import argparse\n"
        "ap = argparse.ArgumentParser()\n"
        "sub = ap.add_subparsers(dest='cmd')\n"
        "p_add = sub.add_parser('add')\n"
        "p_add.add_argument('--kind')\n"
        "if __name__ == '__main__':\n"
        "    ap.parse_args()\n",
        encoding="utf-8",
    )
    (tmp_path / "CLAUDE.md").write_text(
        "Good: `python -m scripts.sub_cli add --kind bug`.\nBad: `python -m scripts.sub_cli add --unknown`.\n",
        encoding="utf-8",
    )
    issues = check_doc_files(tmp_path, python_exe=sys.executable)
    assert len(issues) == 1
    assert issues[0].line == 2
    assert "--unknown" in issues[0].reference


def test_missing_optional_binary_skips_help_gracefully(tmp_path: Path) -> None:
    _init_min_repo(tmp_path)
    (tmp_path / "scripts" / "needs_tesseract.py").write_text(
        "import sys\nprint('tesseract binary not found', file=sys.stderr)\nsys.exit(1)\n",
        encoding="utf-8",
    )
    (tmp_path / "CLAUDE.md").write_text(
        "Run `python -m scripts.needs_tesseract --ocr`.\n",
        encoding="utf-8",
    )
    issues = check_doc_files(tmp_path, python_exe=sys.executable)
    assert issues == []


def test_missing_npm_script_and_missing_skill_detected(tmp_path: Path) -> None:
    _init_min_repo(tmp_path)
    (tmp_path / "CLAUDE.md").write_text(
        "In `practice-studio/`: run `npm run nonexistent-script`.\nUse the `ghost-skill` skill.\n",
        encoding="utf-8",
    )
    issues = check_doc_files(tmp_path, python_exe=sys.executable)
    refs = {i.reference for i in issues}
    assert "npm run nonexistent-script" in refs
    assert "ghost-skill" in refs


def test_allowlisted_items_are_ignored(tmp_path: Path) -> None:
    _init_min_repo(tmp_path)
    (tmp_path / "scripts" / "doc_refs_allow.txt").write_text(
        "# Allowlist comments are ignored\n"
        "CLAUDE.md|archive/retired.py  # Historical reference\n"
        "npm run legacy-script  # Removed script kept in historical note\n",
        encoding="utf-8",
    )
    (tmp_path / "CLAUDE.md").write_text(
        "Retired: `archive/retired.py` and `npm run legacy-script`.\n",
        encoding="utf-8",
    )
    (tmp_path / "rules" / "01_other.md").write_text(
        "Not allowlisted in this file: `archive/retired.py`.\n",
        encoding="utf-8",
    )
    issues = check_doc_files(tmp_path, python_exe=sys.executable)
    assert len(issues) == 1
    assert issues[0].file == "rules/01_other.md"
    assert issues[0].reference == "archive/retired.py"


def test_glob_match_supports_double_star() -> None:
    assert glob_match("practice-studio/src/app/api/variant/route.ts", "practice-studio/src/app/api/**")
    assert glob_match("scripts/source_find.py", "scripts/source_*.py")
    assert not glob_match("scripts/weak_spots.py", "scripts/source_*.py")


def test_has_docs_updated_ack_ignores_html_comments() -> None:
    comment_only = "<!-- Docs updated: none needed — template -->\n## What changed\nStuff\n"
    assert not has_docs_updated_ack(comment_only)
    assert has_docs_updated_ack("Docs updated: none needed — internal test refactor")
    assert has_docs_updated_ack("- **Docs updated:** `CLAUDE.md`")


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def _commit_baseline(root: Path) -> None:
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "init")
    _git(root, "checkout", "-b", "feat/change")


def _write_rule_fact(root: Path, value: int = 1, authority: str = "engine:DEFAULT_MIN_VARIANTS") -> None:
    (root / "docs" / "rule_facts.json").write_text(
        json.dumps([{"name": "similar_min_variants", "value": value, "authority": authority}]),
        encoding="utf-8",
    )
    (root / "engine.py").write_text("DEFAULT_MIN_VARIANTS: int = 1\nraise RuntimeError('read without importing')\n")


def test_changed_mapping_cli_and_pr_body(tmp_path: Path, monkeypatch, capsys) -> None:
    _init_min_repo(tmp_path)
    _write_rule_fact(tmp_path)
    (tmp_path / "docs" / "doc_map.json").write_text(
        json.dumps(
            {
                "scripts/sample_cli.py": ["CLAUDE.md", "rules/01_sample.md"],
                "practice-studio/src/app/api/**": ["docs/studio_design.md"],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "CLAUDE.md").write_text("# Root\n", encoding="utf-8")
    (tmp_path / "rules" / "01_sample.md").write_text("# Rule\n", encoding="utf-8")
    (tmp_path / "docs" / "studio_design.md").write_text("# Studio\n", encoding="utf-8")

    _commit_baseline(tmp_path)
    (tmp_path / "scripts" / "sample_cli.py").write_text("# modified\n", encoding="utf-8")
    _git(tmp_path, "add", "scripts/sample_cli.py")
    _git(tmp_path, "commit", "-m", "feat: touch sample_cli")

    # Fails on the legacy Docs updated check even with a valid rule declaration.
    monkeypatch.setenv("PR_BODY", "Rule change: none\n\n## What changed\nUpdated sample_cli")
    rc = main(["--changed", "main", "--root", str(tmp_path), "--json"])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert out["rule_change_error"] is None
    assert out["mapped_docs"] == ["CLAUDE.md", "rules/01_sample.md"]

    # The edit-triggered check skips the doc map and its acknowledgement.
    assert main(["--changed", "main", "--declaration-only", "--root", str(tmp_path), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert "mapped_docs" not in out

    # Passes when PR_BODY has a Docs updated line
    monkeypatch.setenv("PR_BODY", "Rule change: none\n\nDocs updated: none needed — internal cleanup")
    rc = main(["--changed", "main", "--root", str(tmp_path)])
    assert rc == 0
    capsys.readouterr()

    # Passes without PR_BODY when one of the mapped docs is updated in the branch
    monkeypatch.delenv("PR_BODY", raising=False)
    (tmp_path / "rules" / "01_sample.md").write_text("# Rule updated\n", encoding="utf-8")
    _git(tmp_path, "add", "rules/01_sample.md")
    _git(tmp_path, "commit", "-m", "docs: update rule")
    res = check_changed_docs(tmp_path, "main", pr_body="")
    assert res["ok"] is True
    assert res["updated_docs"] == ["rules/01_sample.md"]


@pytest.fixture
def rule_repo(tmp_path: Path) -> Path:
    _init_min_repo(tmp_path)
    _write_rule_fact(tmp_path)
    (tmp_path / "docs" / "doc_map.json").write_text("{}", encoding="utf-8")
    (tmp_path / "docs" / "trial.md").write_text(
        "The Similar coverage minimum is three variants per pair.\n",
        encoding="utf-8",
    )
    _commit_baseline(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    "pr_body, valid",
    [
        ("Docs updated: none needed", False),
        ("Rule change: none", True),
        ("```text\nRule change: none\n```", False),
        ("~~~~\n~~~\nRule change: none\n~~~~", False),
        ("```\n``` <!-- not a closing fence -->\nRule change: none\n```", False),
        ("```\n<!-- a literal, unclosed comment\n```\nRule change: none", True),
        ("    Rule change: none", False),
        ("<pre>\nRule change: none\n</pre>", False),
        ("<blockquote>\nRule change: none\n</blockquote>", False),
        ("<details>\n<summary>Example</summary>\n\nRule change: none\n\n</details>", False),
        ("<div>\n<div>Example</div>\nRule change: none\n</div>", False),
        ("<details\n open>\nRule change: none\n</details>\n\nRule change: none", True),
        ("Rule change: none\n\n<blockquote>\nRule change: example\n</blockquote>", True),
        ("> Rule change: none", False),
        ("> Example\nRule change: none", False),
        ("> Rule change: example\n\nRule change: none", True),
        ("<!--\nRule change: none\n-->", False),
        ("<!--\nRule change: none", False),
        ("Rule change:\nDocs updated: rules", False),
        ("Rule change: 3 → 1", False),
        ("Rule change: 3 → 1\nPlaces updated: rules", False),
        ("Rule change: 3 → 1\nTold: lead and reviewers", False),
        ("Rule change: 3 → 1\nPlaces updated: rules\nTold: <!-- lead -->", False),
        ("Rule change: 3 → 1\n<details>\nPlaces updated: rules\nTold: lead\n</details>", False),
        ("Rule change: → 1\nPlaces updated: rules\nTold: lead and reviewers", False),
        ("Rule change: 3 → 1\n\nPlaces updated: rules\nTold: lead and reviewers", True),
        ("Rule change: 3 → 1; any parent → same parent\nPlaces updated: rules\nTold: lead", True),
        ("Rule change: 3 → 1 → 2\nPlaces updated: rules\nTold: lead", False),
        ("Rule change: 3 → 1; → same parent\nPlaces updated: rules\nTold: lead", False),
    ],
)
def test_pr_declaration_without_mapped_paths(rule_repo: Path, monkeypatch, capsys, pr_body: str, valid: bool) -> None:
    monkeypatch.setenv("PR_BODY", pr_body)
    assert main(["--changed", "main", "--declaration-only", "--root", str(rule_repo)]) == (0 if valid else 1)
    stderr = capsys.readouterr().err
    if not valid:
        assert "Rule change: none" in stderr
        assert "Places updated:" in stderr
        assert "Told:" in stderr
        assert "Pipeline Keeper verdict for the current PR head SHA is still required" in stderr


def test_fact_marker_mismatch_and_markdown_format(rule_repo: Path, monkeypatch, capsys) -> None:
    doc = rule_repo / "docs" / "trial.md"
    doc.write_text("Minimum <!--  rule-fact:   similar_min_variants  -->  **1** eligible Similar.\n", encoding="utf-8")
    assert check_rule_facts(rule_repo) == ([], [])

    doc.write_text("Minimum <!-- rule-fact:similar_min_variants --> **12** eligible Similar.\n", encoding="utf-8")
    issues, warnings = check_rule_facts(rule_repo)
    assert not warnings
    assert len(issues) == 1
    assert issues[0].file == "docs/trial.md"
    assert "marker has 12, docs/rule_facts.json has 1" in issues[0].problem
    monkeypatch.setenv("PR_BODY", "Rule change: none")
    assert main(["--changed", "main", "--root", str(rule_repo)]) == 1
    assert "marker has 12" in capsys.readouterr().err


def test_policy_authority_mismatch_names_both_sources(rule_repo: Path) -> None:
    policy = "docs/trial.md#similar-minimum"
    _write_rule_fact(rule_repo, authority=policy)
    (rule_repo / "docs" / "trial.md").write_text(
        'Minimum <a id="similar-minimum"></a><!-- rule-fact:similar_min_variants --> **1** eligible Similar.\n',
        encoding="utf-8",
    )
    assert check_rule_facts(rule_repo) == ([], [])

    _write_rule_fact(rule_repo, value=3, authority=policy)
    issues, _ = check_rule_facts(rule_repo)
    assert any(
        "docs/rule_facts.json" in issue.format_line()
        and policy in issue.format_line()
        and "registry has 3, authority has 1" in issue.problem
        for issue in issues
    )


@pytest.mark.parametrize("mode", [[], ["--declaration-only"]])
def test_code_only_authority_change_fails_pr_check(rule_repo: Path, monkeypatch, capsys, mode: list[str]) -> None:
    (rule_repo / "engine.py").write_text("DEFAULT_MIN_VARIANTS = 3\n", encoding="utf-8")
    _git(rule_repo, "add", "engine.py")
    _git(rule_repo, "commit", "-m", "test: change the authority only")
    monkeypatch.setenv("PR_BODY", "Rule change: none")
    assert main(["--changed", "main", *mode, "--root", str(rule_repo)]) == 1
    stderr = capsys.readouterr().err
    assert "docs/rule_facts.json" in stderr
    assert "engine:DEFAULT_MIN_VARIANTS" in stderr
    assert "registry has 1, authority has 3" in stderr


def test_new_unmarked_statement_warns_without_failing(rule_repo: Path, monkeypatch, capsys) -> None:
    doc = rule_repo / "docs" / "trial.md"
    with doc.open("a", encoding="utf-8") as f:
        f.write(
            "\nSet a minimum of two eligible variants per Similar pair.\n"
            "The Similar coverage minimum is <!-- rule-fact:similar_min_variants -->1 variant per pair.\n"
            "\n```\nThe Similar coverage minimum is 9 variants.\n```\n"
            "\n<!-- The Similar coverage minimum is 8 variants. -->\n"
        )
    _git(rule_repo, "add", "docs/trial.md")
    _git(rule_repo, "commit", "-m", "test: add similar documentation")
    monkeypatch.setenv("PR_BODY", "Rule change: none")
    assert main(["--changed", "main", "--root", str(rule_repo)]) == 0
    assert capsys.readouterr().err.splitlines() == [
        "WARNING: docs/trial.md:3 | similar_min_variants | possible unmarked rule fact on an added line"
    ]


@pytest.mark.parametrize(
    ("pr_body", "part"),
    [
        ("Docs updated: none", "found 0 'Rule change:' declarations"),
        ("Rule change: none\nRule change: none", "found 2 'Rule change:' declarations"),
        ("Rule change: 3 → 1 → 2\nPlaces updated: r\nTold: l", "segment '3 → 1 → 2' needs exactly one '→'"),
        ("Rule change: 3 → 1; → same\nPlaces updated: r\nTold: l", "segment '→ same' needs exactly one '→'"),
        ("Rule change: 3 → 1\nTold: l", "missing or empty 'Places updated:' line"),
        ("Rule change: 3 → 1\nPlaces updated: r", "missing or empty 'Told:' line"),
        ("Rule change: 3 → 1\nPlaces updated: r\nTold:  ", "missing or empty 'Told:' line"),
    ],
)
def test_rule_change_error_names_the_failing_part(pr_body: str, part: str) -> None:
    from scripts.doc_refs import rule_change_error

    error = rule_change_error(pr_body)
    assert error is not None and part in error
    assert "Pipeline Keeper verdict for the current PR head SHA is still required" in error


def test_rule_change_error_accepts_valid_declarations() -> None:
    from scripts.doc_refs import rule_change_error

    assert rule_change_error("Rule change: none") is None
    assert rule_change_error("Rule change: 3 → 1; a → b\nPlaces updated: r\nTold: l") is None
