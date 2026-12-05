"""Local chunk ordering and limited writing checks for personal vocabulary."""

from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from typing import Any

from english_engine import sentence_progress as progress
from english_engine import word_items as wi
from english_engine import word_stages as ws

MIN_S1_WORDS = 4
MAX_S1_WORDS = 12
MIN_CHUNKS = 4
MAX_CHUNKS = 6
MIN_S2_WORDS = 4
MAX_S2_WORDS = 20
MAX_WRITING_CHARS = 400
NEAR_COPY_THRESHOLD = 0.75
MAX_S1_PER_DAY = 5
MAX_S2_PER_DAY = 2
MAX_CONFIRM_PER_ROUND = 5
REVIEW_GAPS = (1, 3)

_WORD = re.compile(r"[A-Za-z]+(?:['’\-][A-Za-z]+)*")
_VISIBLE = re.compile(r"""[A-Za-z0-9\s.,!?;:'"‘’“”()\-]+""")
_END_PUNCT = re.compile(r"""[.!?]+(?=["'”’)]*$)""")
_I_FORM = re.compile(r"^i(?:['’](?:m|d|ll|ve))?$")
_FILLERS = frozenset({"uh", "uhh", "um", "umm", "erm", "hmm", "ah", "eh", "er"})
# Recognize a small closed set of complete edge adjuncts. No parse or open-ended grammar judgment.
_MOVABLE = (
    "yesterday morning",
    "yesterday evening",
    "tomorrow morning",
    "tomorrow evening",
    "this morning",
    "this evening",
    "last night",
    "last week",
    "next week",
    "in the morning",
    "in the evening",
    "at the park",
    "in the park",
    "at home",
    "at school",
    "after school",
    "after lunch",
    "before dinner",
    "yesterday",
    "tomorrow",
    "today",
    "tonight",
)
_CALENDAR_NAMES = frozenset(
    "Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April June July August "
    "September October November December".split()
)


def english_script(text: str) -> bool:
    return bool(text.strip()) and not wi.has_thai(text) and bool(_VISIBLE.fullmatch(text))


def _hide_initial_case(unit: str, initial: bool, names: set[str]) -> str:
    match = _WORD.search(unit)
    if not match:
        return unit
    word = match.group()
    lowered = word.lower()
    if _I_FORM.fullmatch(lowered):
        shown = "I" + lowered[1:]
    elif word.isupper() and len(word) > 1 or word in names or (not initial and word.istitle()):
        shown = word
    else:
        shown = lowered
    return unit[: match.start()] + shown + unit[match.end() :]


def _movable_edge(units: list[str]) -> tuple[int, int] | None:
    labels = [part.casefold().strip(",") for part in units]
    for phrase in _MOVABLE:
        words = phrase.split()
        n = len(words)
        if labels[:n] == words:
            return (0, n)
        if labels[-n:] == words:
            return (len(units) - n, len(units))
    return None


def _group(units: list[str], protected_edges: set[int], joins: set[int]) -> tuple[str, ...]:
    """Merge short adjacent units when needed, keeping the target and movable phrase intact."""
    groups: list[tuple[int, int]] = []
    for i in range(len(units)):
        if i in joins:
            groups[-1] = (groups[-1][0], i + 1)
        else:
            groups.append((i, i + 1))
    while len(groups) > MAX_CHUNKS:
        choices = [
            (right[1] - left[0], index)
            for index, (left, right) in enumerate(zip(groups, groups[1:], strict=False))
            if left[1] not in protected_edges
        ]
        if not choices:
            return ()
        _, index = min(choices)
        groups[index : index + 2] = [(groups[index][0], groups[index + 1][1])]
    return tuple(" ".join(units[start:end]) for start, end in groups)


@dataclass(frozen=True)
class ChunkItem:
    item_id: str
    sentence_id: str
    original: str
    order: tuple[str, ...]
    alternative: tuple[str, ...] | None

    def accepts(self, order: tuple[str, ...]) -> bool:
        return order == self.order or order == self.alternative

    def shuffled(self, seed: str) -> list[str]:
        shown = list(self.order)
        random.Random(f"{seed}:{self.item_id}").shuffle(shown)
        if self.accepts(tuple(shown)):
            for left, right in combinations(range(len(shown)), 2):
                swapped = shown.copy()
                swapped[left], swapped[right] = swapped[right], swapped[left]
                if not self.accepts(tuple(swapped)):
                    return swapped
        return shown


def chunk_item(entry: dict[str, Any]) -> ChunkItem | None:
    original = (entry.get("sentence") or "").strip()
    target = entry["word"]
    if len(original) > wi.MAX_TEXT or not english_script(original):
        return None
    words = _WORD.findall(original)
    if not MIN_S1_WORDS <= len(words) <= MAX_S1_WORDS:
        return None
    # _sentence_span also blanks repeated identical forms. S1 accepts exactly one blank.
    span = wi._sentence_span(original.replace("’", "'"), target.replace("’", "'"))
    if not span or span[2] or span[0].count("_____") != 1:
        return None
    prefix, suffix = span[0].split("_____")
    start, end = len(prefix), len(original) - len(suffix)
    if not _WORD.fullmatch(original[start:end]) and not all(
        _WORD.fullmatch(word) for word in original[start:end].split()
    ):
        return None
    if any(
        match.start() < start < match.end() or match.start() < end < match.end() for match in _WORD.finditer(original)
    ):
        return None

    body = _END_PUNCT.sub("", original)
    pieces = list(re.finditer(r"\S+", body))
    target_parts = [i for i, piece in enumerate(pieces) if piece.start() < end and piece.end() > start]
    if not target_parts or any(not _WORD.search(piece.group()) for piece in pieces):
        return None
    first, last = target_parts[0], target_parts[-1] + 1
    raw = [p.group() for p in pieces]
    names = _CALENDAR_NAMES | {word for word in words[1:] if word.istitle()}
    units = [_hide_initial_case(unit, i == 0, names) for i, unit in enumerate(raw)]
    # Move only simple unquoted clauses with no internal punctuation other than the adjunct comma.
    edge = _movable_edge(units) if not re.search(r"""[;:!?()"“”]|\.(?=.)""", body) else None
    if edge:
        a, b = edge
        overlaps_target = a < last and first < b and edge != (first, last)
        # These transitions use a complete clause with an identifiable subject, not a phrase such as
        # "Today is ..." with the proposed adjunct acting as the subject.
        clause = units[:a] + units[b:]
        subject = clause[0] if clause else ""
        clause_has_subject = len(clause) >= 3 and (
            subject in {"I", "you", "he", "she", "it", "we", "they", "the"} or subject.istitle()
        )
        clean = "," not in " ".join(units[: b - 1] + units[b:]) and (a == 0 or not units[b - 1].endswith(","))
        if not clean or overlaps_target or not clause_has_subject:
            edge = None
    protected_edges = {first, last}
    joins = set(range(first + 1, last))
    if edge:
        a, b = edge
        units[b - 1] = units[b - 1].removesuffix(",")
        protected_edges.update(edge)
        joins.update(range(a + 1, b))
    order = _group(units, protected_edges, joins)
    if len(order) < MIN_CHUNKS + int(last - first > 1) or len(set(order)) < 2:
        return None
    alternative = None
    if edge:
        alternative = order[1:] + order[:1] if edge[0] == 0 else order[-1:] + order[:-1]
    sid = progress.sentence_id(original)
    return ChunkItem(ws.opaque_id("itemId", f"s1:{sid}"), sid, original, order, alternative)


def _word_tokens(text: str) -> list[str]:
    return wi.tokens(text.replace("’", "'"))


def _contains_target(text: str, target: str) -> bool:
    text = text.replace("’", "'")
    target = target.replace("’", "'")
    parts = target.strip().casefold().split()
    if not parts or not wi.leaks_target(text, target):
        return False
    # The leak detector also matches stems and substrings. Apply stricter whole-word boundaries here.
    forms = "|".join(re.escape(form) for form in sorted(wi.forms_of(parts[0])))
    tail = "".join(r"\s+" + re.escape(part) for part in parts[1:])
    return bool(re.search(rf"(?<![\w'\-])(?:{forms}){tail}(?![\w'\-])", text.casefold()))


def _near_copy(text: str, reference: str) -> bool:
    left, right = _word_tokens(text), _word_tokens(reference)
    if len(left) < 2 or len(right) < 2:
        return False
    actual = Counter(zip(left, left[1:], strict=False))
    source = Counter(zip(right, right[1:], strict=False))
    shared = sum((actual & source).values())
    return shared / min(len(left) - 1, len(right) - 1) >= NEAR_COPY_THRESHOLD


def check_writing(text: str, target: str, reference: str) -> dict[str, bool]:
    """Report only checks that can be made locally. Do not retain or echo the writing."""
    words = [word.casefold() for word in _WORD.findall(text)]
    unpadded = [word for word in words if word not in _FILLERS and (len(word) > 1 or word in {"i", "a"})]
    meaningful = sum(i == 0 or word != unpadded[i - 1] for i, word in enumerate(unpadded))
    return {
        "containsWord": _contains_target(text, target),
        "wordCount": MIN_S2_WORDS <= meaningful <= len(words) <= MAX_S2_WORDS,
        "english": english_script(text),
        "ownSentence": not _near_copy(text, reference),
    }
