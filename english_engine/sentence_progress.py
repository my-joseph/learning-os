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
PRACTICE_MINUTES = 10
PRACTICE_MS = PRACTICE_MINUTES * 60_000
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
        return {"version": 2, "choices": {}, "seen": [], "review": {}, "writing": []}


def skipped(choice: Any) -> bool:
    return choice == "skip" or (isinstance(choice, dict) and choice.get("choice") == "skip")


def excluded_sentences() -> tuple[frozenset[str], frozenset[str]]:
    state = load()
    return frozenset(state["seen"]), frozenset(sid for sid, choice in state["choices"].items() if skipped(choice))


def practice_day(state: dict, today: str, now: int, *, start: bool) -> dict | None:
    day = state.get("daily")
    if day and day["day"] >= today:
        return day if day["day"] == today else None
    if not start:
        return None
    day = state["daily"] = {"day": today, "expires": now + PRACTICE_MS, "wordDue": [], "round": None}
    state["writing"] = [
        record for record in state["writing"] if isinstance(record, dict) and record.get("day") == today
    ]
    state.pop("sessions", None)
    state["version"] = 2
    return day


def remaining_due(day: dict) -> int:
    round_state = day["round"]
    sentence_slots = len(round_state["order"]) + len(round_state["write"]) if round_state else 0
    return ws.MAX_DUE_ITEMS_PER_SESSION - len(day["wordDue"]) - sentence_slots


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
