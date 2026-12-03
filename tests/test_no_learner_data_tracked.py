from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


def test_no_learner_data_is_tracked() -> None:
    root = Path(__file__).resolve().parents[1]
    if not (root / ".git").exists():
        pytest.skip("Repository checkout is not available")
    result = subprocess.run(
        ["git", "ls-files", "progress/", "pilot/"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == ""
