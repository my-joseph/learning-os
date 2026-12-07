"""quality_rules renderer tokenizer vs Studio's INLINE_TOKEN on one shared fixture (tests/data/renderer_token_parity.json).

The Studio side is asserted by practice-studio/tests/rendererTokenParity.test.ts. A divergence is allowed only when
the fixture records it under `knownDivergence`; the recorded Python result is pinned so fixing it forces an update.
"""

import json
from pathlib import Path

import pytest

from quality_rules import _RENDERER_INLINE_TOKEN_RE

FIXTURE = Path(__file__).parent / "data" / "renderer_token_parity.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


def _python_segments(text: str) -> list[str]:
    return [part for part in _RENDERER_INLINE_TOKEN_RE.split(text) if part]


def test_fixture_is_substantial_and_names_are_unique():
    names = [c["name"] for c in CASES]
    assert len(names) >= 30 and len(set(names)) == len(names)
    assert all("".join(c["segments"]) == c["text"] for c in CASES)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_python_tokenizer_matches_studio_or_recorded_divergence(case):
    actual = _python_segments(case["text"])
    assert "".join(actual) == case["text"]
    divergence = case.get("knownDivergence", {}).get("python")
    if divergence is None:
        assert actual == case["segments"]
    else:
        assert actual != case["segments"], "divergence fixed: delete knownDivergence for this case"
        assert actual == divergence["segments"]
