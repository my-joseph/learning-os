"""Every `docs/agent_handoff.md#<id>` pointer must resolve to an `id="<id>"` anchor or a heading slug in the handoff.

`scripts.doc_refs` strips anchors, so a renamed anchor would otherwise leave pointers silently stale.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HANDOFF = ROOT / "docs" / "agent_handoff.md"
LINK = re.compile(r"agent_handoff\.md#([A-Za-z0-9_-]+)")
IN_FILE_LINK = re.compile(r"\]\(#([A-Za-z0-9_-]+)\)")
SUFFIXES = {".md", ".sh", ".py", ".json"}


def _tracked_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / n for n in out.splitlines() if Path(n).suffix in SUFFIXES]


def _anchor_ids(text: str) -> set[str]:
    ids = set(re.findall(r'id="([^"]+)"', text))
    for heading in re.findall(r"^#+\s+(.+?)\s*$", text, flags=re.M):  # GitHub heading slugs
        ids.add(re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-"))
    return ids


def test_handoff_in_file_links_resolve() -> None:
    text = HANDOFF.read_text(encoding="utf-8")
    ids = _anchor_ids(text)
    assert not [a for a in IN_FILE_LINK.findall(text) if a not in ids]


def test_handoff_anchor_links_resolve() -> None:
    ids = _anchor_ids(HANDOFF.read_text(encoding="utf-8"))
    missing = []
    for path in _tracked_files():
        if path == Path(__file__).resolve() or not path.is_file():
            continue
        for anchor in LINK.findall(path.read_text(encoding="utf-8", errors="ignore")):
            if anchor not in ids:
                missing.append(f"{path.relative_to(ROOT)}#{anchor}")
    assert not missing, missing


def test_current_routing_anchor_exists() -> None:
    assert 'id="current-model-routing"' in HANDOFF.read_text(encoding="utf-8")
