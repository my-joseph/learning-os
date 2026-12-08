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


def _outside_fences(text: str) -> str:
    """Drop fenced ``` blocks: sample headings, ids and links inside them are not real anchors or pointers."""
    kept: list[str] = []
    fence = ""  # the opening fence while inside a block; it closes on the same char, at least as long
    for line in text.splitlines():
        marker = re.match(r" {0,3}(`{3,}|~{3,})(.*)$", line)
        if not fence:
            if marker and not (marker.group(1)[0] == "`" and "`" in marker.group(2)):
                fence = marker.group(1)
            else:
                kept.append(line)
        elif (
            marker
            and marker.group(1)[0] == fence[0]
            and len(marker.group(1)) >= len(fence)
            and not marker.group(2).strip()
        ):
            fence = ""
    return "\n".join(kept)


def _anchor_ids(text: str) -> set[str]:
    text = _outside_fences(text)
    ids = set(re.findall(r'id="([^"]+)"', text))
    for heading in re.findall(r"^#+\s+(.+?)\s*$", text, flags=re.M):  # GitHub heading slugs
        ids.add(re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-"))
    return ids


def test_handoff_in_file_links_resolve() -> None:
    text = HANDOFF.read_text(encoding="utf-8")
    ids = _anchor_ids(text)
    assert not [a for a in IN_FILE_LINK.findall(_outside_fences(text)) if a not in ids]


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


def test_fenced_blocks_are_not_anchors_or_links() -> None:
    text = '# Real heading\n<a id="real-id"></a>\n[ok](#real-heading)\n```md\n# Fake heading\n<a id="fake-id"></a>\n[bad](#nowhere)\n```\n'
    ids = _anchor_ids(text)
    assert {"real-heading", "real-id"} <= ids
    assert "fake-heading" not in ids and "fake-id" not in ids
    assert IN_FILE_LINK.findall(_outside_fences(text)) == ["real-heading"]


def test_tilde_and_longer_fences_close_only_on_a_matching_fence() -> None:
    text = (
        "# Real\n"
        "````md\n```\n# In longer fence\n```\n[bad](#a)\n````\n"
        "~~~\n# In tilde fence\n```\n[bad](#b)\n~~~\n"
        "[ok](#real)\n"
    )
    ids = _anchor_ids(text)
    assert ids == {"real"}
    assert IN_FILE_LINK.findall(_outside_fences(text)) == ["real"]
