from __future__ import annotations

import subprocess
from pathlib import Path


def test_no_learner_data_is_tracked() -> None:
    root = Path(__file__).resolve().parents[1]
    if not (root / ".git").exists() and not (root / ".git").is_file():
        return
    result = subprocess.run(
        ["git", "ls-files", "progress/", "pilot/"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == ""
