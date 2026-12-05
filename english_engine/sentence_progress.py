"""Text-free, local Sentence Builder state shared with My words freshness checks."""

from __future__ import annotations

import json
import os
import unicodedata
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from code_engine.sandbox import assert_safe_contained_path
from english_engine import word_stages as ws

FILE_NAME = "sentences.json"
_QUOTE_MAP = str.maketrans("‘’“”", "''\"\"")


def sentence_id(sentence: str) -> str:
    """Identify the same sentence across vocabulary entries and cosmetic edits."""
    normalized = unicodedata.normalize("NFKC", sentence).translate(_QUOTE_MAP).casefold()
    normalized = " ".join(normalized.split()).rstrip(".!?")
    return ws.opaque_id("promptId", normalized)


def store_path() -> Path:
    folder = ws.english_dir()
    return assert_safe_contained_path(folder / FILE_NAME, folder.parent, allow_missing=True)


def load() -> dict[str, Any]:
    try:
        return json.loads(store_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": 1, "choices": {}, "seen": [], "review": {}, "sessions": {}, "writing": []}


def seen_sentences() -> frozenset[str]:
    return frozenset(load()["seen"])


def save(state: dict[str, Any]) -> None:
    """Save a state assembled by the sentence bridge under the My words lock."""
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        try:
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
