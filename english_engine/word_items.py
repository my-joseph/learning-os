"""Option A item templates and the intent-item checker for the English word fluency loop (local, deterministic).

Builds practice items per word and stage from the word's own local fields (`word`, `pos`, `sentence`, `useFor`,
and `meaningTh` as a last-resort hint) plus the learner's other words as distractors. No model is called and no
text leaves the machine (this is Option A item building; the planned word↔archetype matcher is governed by
docs/english_unified_practice.md). `originalLine` and `metIn` are never used in any prompt; stage 1 shows them only
through `meet_card`, a local display that the caller renders on this computer.

Items carry opaque ids (`opaque_id`), their stage, type and an accepted set. `public_item` strips the answer key
before an item is sent to any client. `check` grades an answer and `to_attempt_result` / `attempt_for` plug the result
into `english_engine.word_stages`.

Design: docs/english_word_fluency.md. Item text is learner data: never write it to the repo, logs or reports.
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import re
import unicodedata
from pathlib import Path
from typing import Any

from english_engine import word_stages as ws

# --- Types and kinds ------------------------------------------------------------------------------------------------
T_MEET = "meet_display"
T_PICK_SITUATION = "pick_situation"  # stage 2: shown a word, pick the situation it fits
T_PICK_WORD = "pick_word_for_situation"  # stage 2: shown a situation, pick the word
T_PICK_WORD_SENTENCE = "pick_word_for_sentence"  # stage 2: sentence with a blank, pick the word
T_CLOZE_SENTENCE = "cloze_sentence"  # stage 3: typed, no options visible
T_CLOZE_INTENT = "cloze_intent"  # stage 3: intent plus narrowing frame, typed
T_USAGE = "usage_choice"  # stage 4: closed usage check (collocation, wrong use, pattern)

KIND_FOR_TYPE = {
    T_MEET: ws.KIND_MEET,
    T_PICK_SITUATION: ws.KIND_GRASP,
    T_PICK_WORD: ws.KIND_GRASP,
    T_PICK_WORD_SENTENCE: ws.KIND_GRASP,
    T_CLOZE_SENTENCE: ws.KIND_RECALL,
    T_CLOZE_INTENT: ws.KIND_RECALL,
    T_USAGE: ws.KIND_USAGE,
}
STAGE_FOR_TYPE = {T_MEET: 1, T_PICK_SITUATION: 2, T_PICK_WORD: 2, T_PICK_WORD_SENTENCE: 2}
STAGE_FOR_TYPE |= {T_CLOZE_SENTENCE: 3, T_CLOZE_INTENT: 3, T_USAGE: 4}
STAGES = (1, 2, 3, 4)

# --- Results --------------------------------------------------------------------------------------------------------
CORRECT = "correct"
SLIP = "spelling_slip"
ALTERNATIVE = "valid_alternative"
WRONG = "wrong"
_RESULT_FOR_ATTEMPT = {
    CORRECT: ws.RESULT_CORRECT,
    SLIP: ws.RESULT_SLIP,
    ALTERNATIVE: ws.RESULT_ALT,
    WRONG: ws.RESULT_MISS,
}

# --- Thresholds -----------------------------------------------------------------------------------------------------
LEAK_PREFIX_MIN = 4  # a prompt word sharing this many leading letters with a long target is a leak ...
LEAK_PREFIX_RATIO = 0.6  # ... or this share of the target's length, whichever is larger (capped at its length)
SLIP_MIN_LEN = 4  # shorter answers one letter off may simply be another word
MIN_DISTRACTORS = 2  # a choice item needs at least 3 options
MAX_DISTRACTORS = 3
NEAR_AFTER_DAYS = 1  # look-alike (near) words may appear only after a gap of at least this many days
MAX_TEXT = 160  # longest sentence or situation text used in a prompt

_THAI_RE = re.compile(r"[฀-๿]")
_TOKEN_RE = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")
_STOP = frozenset(
    "up out in on off to the a an of away down over back at for with by it its one ones someone something about "
    "into onto from as".split()
)
_PUNCT = " \t\r\n.,;:!?\"'()[]{}‘’“”"
_PRIVATE_KEYS = frozenset({"accepted", "alternatives", "lemma", "inflectionsOk", "slipOk", "known"})
COMMON_WORDS_PATH = Path(__file__).with_name("common_words.txt")


# --- Text helpers ---------------------------------------------------------------------------------------------------
def normalize(text: str) -> str:
    """NFKC, case-folded, outer punctuation stripped, inner whitespace collapsed."""
    text = unicodedata.normalize("NFKC", text or "").casefold()
    return " ".join(text.strip(_PUNCT).split())


def tokens(text: str) -> list[str]:
    return [t.casefold() for t in _TOKEN_RE.findall(unicodedata.normalize("NFKC", text or ""))]


def has_thai(text: str) -> bool:
    return bool(_THAI_RE.search(text or ""))


# Common irregular verbs and a few irregular nouns/adjectives: every form of a group counts as the same word.
_IRREGULAR_GROUPS = [
    g.split()
    for g in (
        "be am is are was were been being",
        "have has had having",
        "do does did done doing",
        "go goes went gone going",
        "give gives gave given giving",
        "run runs ran running",
        "take takes took taken taking",
        "make makes made making",
        "come comes came coming",
        "see sees saw seen seeing",
        "get gets got gotten getting",
        "know knows knew known knowing",
        "think thinks thought thinking",
        "say says said saying",
        "tell tells told telling",
        "find finds found finding",
        "leave leaves left leaving",
        "feel feels felt feeling",
        "keep keeps kept keeping",
        "begin begins began begun beginning",
        "write writes wrote written writing",
        "speak speaks spoke spoken speaking",
        "break breaks broke broken breaking",
        "choose chooses chose chosen choosing",
        "eat eats ate eaten eating",
        "fall falls fell fallen falling",
        "forget forgets forgot forgotten forgetting",
        "hold holds held holding",
        "bring brings brought bringing",
        "buy buys bought buying",
        "build builds built building",
        "catch catches caught catching",
        "draw draws drew drawn drawing",
        "drink drinks drank drunk drinking",
        "drive drives drove driven driving",
        "fly flies flew flown flying",
        "grow grows grew grown growing",
        "hear hears heard hearing",
        "hide hides hid hidden hiding",
        "lead leads led leading",
        "lose loses lost losing",
        "mean means meant meaning",
        "meet meets met meeting",
        "pay pays paid paying",
        "put puts putting",
        "read reads reading",
        "ride rides rode ridden riding",
        "ring rings rang rung ringing",
        "rise rises rose risen rising",
        "sell sells sold selling",
        "send sends sent sending",
        "sing sings sang sung singing",
        "sit sits sat sitting",
        "sleep sleeps slept sleeping",
        "stand stands stood standing",
        "steal steals stole stolen stealing",
        "swim swims swam swum swimming",
        "teach teaches taught teaching",
        "throw throws threw thrown throwing",
        "understand understands understood understanding",
        "wake wakes woke woken waking",
        "wear wears wore worn wearing",
        "win wins won winning",
        "shake shakes shook shaken shaking",
        "sweep sweeps swept sweeping",
        "good better best",
        "bad worse worst",
        "child children",
        "man men",
        "woman women",
        "foot feet",
        "tooth teeth",
        "mouse mice",
        "person people",
    )
]
_IRREGULAR: dict[str, frozenset[str]] = {f: frozenset(g) for g in _IRREGULAR_GROUPS for f in g}


@functools.lru_cache(maxsize=1)
def public_words() -> frozenset[str]:
    """Small public list of common English words (`common_words.txt`) with their regular and irregular forms.
    Used only to tell a spelling slip from a different real word and to filter generated forms."""
    base: set[str] = set()
    for line in COMMON_WORDS_PATH.read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            base.update(line.split())
    out = set(base)
    for word in base:
        out |= forms_of(word)
    for group in _IRREGULAR_GROUPS:
        out.update(group)
    return frozenset(out)


def forms_of(word: str) -> set[str]:
    """Regular inflected and derived forms (s/es/ed/ing/ly/er/est) plus all forms of a listed irregular word."""
    """Regular inflected and derived forms of an English word (s/es/ed/ing/ly/er/est). Irregular forms are not covered."""
    w = normalize(word)
    if not w or " " in w:
        return {w} if w else set()
    out = {w, w + "s", w + "ed", w + "ing", w + "ly", w + "er", w + "est"} | set(_IRREGULAR.get(w, ()))
    vowels = "aeiou"
    if w.endswith(("s", "x", "z", "ch", "sh")):
        out.add(w + "es")
    if w.endswith("e"):
        out |= {w + "d", w[:-1] + "ing", w + "r", w + "st"}
        if w.endswith("le"):
            out.add(w[:-2] + "ly")
    if w.endswith("y") and len(w) > 1 and w[-2] not in vowels:
        out |= {w[:-1] + "ies", w[:-1] + "ied", w[:-1] + "ily", w[:-1] + "ier", w[:-1] + "iest"}
    if len(w) >= 3 and w[-1] not in vowels + "wxy" and w[-2] in vowels and w[-3] not in vowels:
        out |= {w + w[-1] + "ed", w + w[-1] + "ing", w + w[-1] + "er", w + w[-1] + "est"}
    return out


def edit_distance(a: str, b: str, limit: int = 3) -> int:
    """Optimal-string-alignment distance (adjacent swap counts 1), capped at limit + 1."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        prev2, prev = prev, cur
    return min(prev[-1], limit + 1)


def _common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return n


def _content_tokens(target: str) -> list[str]:
    parts = tokens(target)
    return [t for t in parts if t not in _STOP] or parts


# --- Leak check -----------------------------------------------------------------------------------------------------
def _word_leaks(prompt_word: str, target_word: str) -> bool:
    if prompt_word == target_word or prompt_word in forms_of(target_word) or target_word in forms_of(prompt_word):
        return True
    if len(target_word) < LEAK_PREFIX_MIN:
        return False
    if target_word in prompt_word:
        return True  # e.g. "unhappy" contains "happy"
    need = min(len(target_word), max(LEAK_PREFIX_MIN, math.ceil(LEAK_PREFIX_RATIO * len(target_word))))
    return _common_prefix(prompt_word, target_word) >= need


def leaks_target(text: str, target: str) -> bool:
    """True when the text contains the target, one of its forms, a stem of it, or (for a multi-word target) any
    content word of it. Conservative on purpose: a false alarm drops an item, a miss would give the answer away."""
    t = normalize(target)
    if not t:
        return True
    body = normalize(text)
    if re.search(rf"(?<!\w){re.escape(t)}(?!\w)", body):
        return True
    words = tokens(text)
    return any(_word_leaks(w, ct) for ct in _content_tokens(t) for w in words)


# --- Field screening ------------------------------------------------------------------------------------------------
def usable_use_for(text: str, target: str) -> bool:
    """useFor is usable as an English cue: not empty, not Thai, not too long and not leaking the target."""
    text = (text or "").strip()
    return bool(text) and len(text) <= MAX_TEXT and not has_thai(text) and not leaks_target(text, target)


def _sentence_span(sentence: str, target: str) -> tuple[str, str, str] | None:
    """(blanked sentence, surface form, reason) for a sentence that contains the target once as a whole word/phrase."""
    reason = ""
    t_tokens = tokens(target)
    if not sentence or not t_tokens:
        return None
    matches = list(re.finditer(r"[^\W\d_]+(?:'[^\W\d_]+)?", sentence))
    words = [m.group(0).casefold() for m in matches]
    spans: list[tuple[int, int]] = []
    n = len(t_tokens)
    first_forms = forms_of(t_tokens[0]) | {t_tokens[0]}
    for i in range(len(words) - n + 1):
        if words[i] in first_forms and words[i + 1 : i + n] == t_tokens[1:]:
            spans.append((matches[i].start(), matches[i + n - 1].end()))
    if not spans:
        return None
    surfaces = {normalize(sentence[a:b]) for a, b in spans}
    if len(surfaces) != 1:
        return ("", "", "ambiguous_sentence")
    blanked = sentence
    for a, b in reversed(spans):
        blanked = blanked[:a] + "_____" + blanked[b:]
    return blanked, surfaces.pop(), reason


# --- Ids ------------------------------------------------------------------------------------------------------------
def _ids(word_id: str, kind: str, variant: str, prompt: str) -> dict[str, str]:
    item_id = ws.opaque_id("itemId", f"{word_id}|{kind}|{variant}")
    return {"itemId": item_id, "promptId": ws.opaque_id("promptId", f"{item_id}|{prompt}")}


def _rank(seed: str, value: str) -> str:
    return ws.opaque_id("itemId", f"{seed}|{value}")


# --- Distractors ----------------------------------------------------------------------------------------------------
def look_alike(a: str, b: str) -> bool:
    a, b = normalize(a), normalize(b)
    if a == b:
        return True
    return edit_distance(a, b, 2) <= 2 or (min(len(a), len(b)) >= 4 and _common_prefix(a, b) >= 3)


def _distractor_entries(entry: dict[str, Any], pool: list[dict[str, Any]], days_since_meet: int, *, need_use_for: bool):
    """Other words that make fair distractors, deterministic order. Before NEAR_AFTER_DAYS look-alike forms are
    excluded; after the gap they come first. Near-synonyms cannot be detected without sense data: the same Thai
    meaning is excluded and the blind solve of a later step covers the rest."""
    target = normalize(entry["word"])
    own = forms_of(target) | {target}
    seed = entry["id"]
    out = []
    for other in pool:
        word = normalize(other.get("word", ""))
        if not word or word in own or other.get("id") == entry.get("id") or "duplicate" in other.get("flags", []):
            continue
        if other.get("meaningTh") and other.get("meaningTh") == entry.get("meaningTh"):
            continue
        if need_use_for and not usable_use_for(other.get("useFor", ""), other["word"]):
            continue
        near = look_alike(word, target)
        if near and days_since_meet < NEAR_AFTER_DAYS:
            continue
        out.append((not near if days_since_meet >= NEAR_AFTER_DAYS else 0, _rank(seed, word), word, other))
    out.sort(key=lambda x: (x[0], x[1]))  # near words first after the gap (False < True)
    seen: set[str] = set()
    picked = []
    for _near, _r, word, other in out:
        if word not in seen:
            seen.add(word)
            picked.append(other)
    return picked


def _ordered(options: list[str], seed: str) -> list[str]:
    return sorted(options, key=lambda o: _rank(seed, normalize(o)))


# --- Item construction ----------------------------------------------------------------------------------------------
def _base(entry: dict[str, Any], kind: str, variant: str, prompt: str, **extra: Any) -> dict[str, Any]:
    word_id = ws.opaque_word_id(entry["id"])
    item_type = extra.pop("type")
    item = {
        "wordId": word_id,
        **_ids(word_id, kind, variant, prompt),
        "stage": STAGE_FOR_TYPE[item_type],
        "type": item_type,
        "kind": KIND_FOR_TYPE[item_type],
        "prompt": prompt,
        "frame": None,
        "options": None,
        "accepted": [],
        "alternatives": [],
        "lemma": normalize(entry["word"]),
        "inflectionsOk": False,
        "slipOk": False,
        "known": [],
        "hasHint": bool(entry.get("meaningTh")),
        "evidence": item_type != T_MEET,
        "quality": "template-unproven",
    }
    item.update(extra)
    return item


def _pos_label(entry: dict[str, Any]) -> str | None:
    pos = entry.get("pos") or []
    return pos[0] if pos else None


def _build(
    entry: dict[str, Any],
    stage: int,
    pool: list[dict[str, Any]],
    days_since_meet: int,
    usage_checks: list[dict[str, Any]] | None,
    alternatives: list[str] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    items, reasons = _build_core(entry, stage, pool, days_since_meet, usage_checks, alternatives)
    # The learner's own words count as known words for the slip check (kept on the item, never sent to a client).
    known = sorted({t for e in pool for t in tokens(e.get("word", ""))} | set(tokens(entry["word"])))
    for item in items:
        item["known"] = known
    return items, reasons


def _build_core(
    entry: dict[str, Any],
    stage: int,
    pool: list[dict[str, Any]],
    days_since_meet: int,
    usage_checks: list[dict[str, Any]] | None,
    alternatives: list[str] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    target = entry["word"]
    t_norm = normalize(target)
    reasons: list[str] = []
    items: list[dict[str, Any]] = []
    use_for = (entry.get("useFor") or "").strip()
    use_ok = usable_use_for(use_for, target)
    sentence = (entry.get("sentence") or "").strip()
    sentence_ok = bool(sentence) and len(sentence) <= MAX_TEXT and not has_thai(sentence)
    span = _sentence_span(sentence, target) if sentence_ok else None
    pos = _pos_label(entry)
    pos_text = f" ({pos})" if pos else ""
    alts = sorted({normalize(a) for a in (alternatives or []) if normalize(a) and normalize(a) != t_norm})

    if stage == 1:
        items.append(
            _base(
                entry,
                "meet",
                "card",
                "",
                type=T_MEET,
                show=["word", "pos", "sentence", "useFor", "meaningTh"],
                localOnly=["metIn", "originalLine"],
            )
        )
        return items, reasons

    if stage == 2:
        word_set: list[dict[str, Any]] = []
        if use_ok:
            others = _distractor_entries(entry, pool, days_since_meet, need_use_for=True)[:MAX_DISTRACTORS]
            if len(others) >= MIN_DISTRACTORS:
                options = _ordered([use_for] + [o["useFor"].strip() for o in others], entry["id"])
                prompt = f"Which situation fits the word “{target}”?"
                items.append(
                    _base(
                        entry,
                        "grasp",
                        "pick_situation",
                        prompt,
                        type=T_PICK_SITUATION,
                        options=options,
                        accepted=[normalize(use_for)],
                    )  # fmt: skip
                )
            else:
                reasons.append("too_few_distractors")
            word_set = _distractor_entries(entry, pool, days_since_meet, need_use_for=False)[:MAX_DISTRACTORS]
            if len(word_set) >= MIN_DISTRACTORS:
                options = _ordered([target] + [o["word"] for o in word_set], entry["id"])
                prompt = f"Which word fits? {use_for}"
                items.append(
                    _base(
                        entry,
                        "grasp",
                        "pick_word",
                        prompt,
                        type=T_PICK_WORD,
                        options=options,
                        accepted=[t_norm],
                        frame=pos,
                    )  # fmt: skip
                )
            elif "too_few_distractors" not in reasons:
                reasons.append("too_few_distractors")
        else:
            reasons.append("no_clean_use_for")
        if span and span[1] == t_norm:
            everyone = _distractor_entries(entry, pool, days_since_meet, need_use_for=False)
            # Prefer other parts of speech so the grammar of the sentence leaves exactly one fitting word.
            diff = [o for o in everyone if _pos_label(o) != pos or not pos] or everyone
            used = {normalize(o["word"]) for o in word_set}
            fresh = [
                o for o in diff if normalize(o["word"]) not in used
            ]  # a different set than pick_word when possible
            chosen = (fresh if len(fresh) >= MIN_DISTRACTORS else diff)[:MAX_DISTRACTORS]
            if len(chosen) >= MIN_DISTRACTORS:
                options = _ordered([target] + [o["word"] for o in chosen], entry["id"])
                prompt = f"Which word fits the blank? {span[0]}"
                items.append(
                    _base(
                        entry,
                        "grasp",
                        "pick_word_sentence",
                        prompt,
                        type=T_PICK_WORD_SENTENCE,
                        options=options,
                        accepted=[t_norm],
                    )  # fmt: skip
                )
        items = [
            i
            for i in items
            if not (i["type"] in (T_PICK_WORD, T_PICK_WORD_SENTENCE) and leaks_target(i["prompt"], target))
        ]
        if not items and "too_few_distractors" not in reasons and "no_clean_use_for" not in reasons:
            reasons.append("no_stage_2_source")
        return items, reasons

    if stage == 3:
        if span and span[2] == "ambiguous_sentence":
            reasons.append("ambiguous_sentence")
        elif span:
            blanked, surface, _ = span
            prompt = f"Type the missing word{pos_text}: {blanked}"
            if not leaks_target(blanked, target):
                items.append(
                    _base(
                        entry,
                        "recall",
                        "cloze_sentence",
                        prompt,
                        type=T_CLOZE_SENTENCE,
                        frame=pos,
                        accepted=[surface],
                        alternatives=alts,
                        slipOk=True,
                    )  # fmt: skip
                )
            else:
                reasons.append("leak")
        elif sentence:
            reasons.append("sentence_lacks_target")
        else:
            reasons.append("no_sentence")
        if use_ok:
            # Independent of the sentence cloze: the intent plus a part-of-speech-only frame, never the same blank.
            frame_line = f"({pos}) _____" if pos else "_____"
            prompt = f"You want to say: {use_for}\n{frame_line}\nType the word."
            items.append(
                _base(
                    entry,
                    "recall",
                    "cloze_intent",
                    prompt,
                    type=T_CLOZE_INTENT,
                    frame=pos,
                    accepted=[t_norm],
                    alternatives=alts,
                    slipOk=True,
                    inflectionsOk=True,
                )  # fmt: skip
            )
        else:
            reasons.append("no_clean_use_for")
        return items, reasons

    if stage == 4:
        for n, check in enumerate(usage_checks or []):
            item = _usage_item(entry, n, check)
            if item:
                items.append(item)
        if not items:
            reasons.append("no_usage_checks")
        return items, reasons
    raise ValueError("stage must be 1-4")


def _usage_item(entry: dict[str, Any], n: int, check: dict[str, Any]) -> dict[str, Any] | None:
    """A closed usage check authored for this word: {"prompt": str, "options": [str, ...], "answer": int}.
    Rejected unless it has 3+ distinct options, exactly one answer index, and the prompt does not leak the target."""
    prompt, options, answer = check.get("prompt"), check.get("options"), check.get("answer")
    if not isinstance(prompt, str) or not isinstance(options, list) or not isinstance(answer, int):
        return None
    if len(options) < 3 or len({normalize(o) for o in options}) != len(options) or not 0 <= answer < len(options):
        return None
    if has_thai(prompt) or leaks_target(prompt, entry["word"]):
        return None
    return _base(
        entry, "usage", f"u{n}", prompt, type=T_USAGE, options=_ordered(list(options), entry["id"]),
        accepted=[normalize(options[answer])],
    )  # fmt: skip


def _without_excluded_sentence(
    entry: dict[str, Any], stage: int, seen_sentences: frozenset[str], skipped_sentences: frozenset[str]
) -> tuple[dict[str, Any], str | None]:
    from english_engine.sentence_progress import sentence_id

    if stage in (2, 3) and (entry.get("sentence") or "").strip() and (seen_sentences or skipped_sentences):
        sid = sentence_id(entry.get("sentence") or "")
        if sid in skipped_sentences:
            return {**entry, "sentence": ""}, "sentence_skipped"
        if sid in seen_sentences:
            return {**entry, "sentence": ""}, "sentence_seen"
    return entry, None


def build_items(
    entry: dict[str, Any],
    stage: int,
    *,
    pool: list[dict[str, Any]] | None = None,
    days_since_meet: int = 0,
    usage_checks: list[dict[str, Any]] | None = None,
    alternatives: list[str] | None = None,
    seen_sentences: frozenset[str] = frozenset(),
    skipped_sentences: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Items for one word at one stage. `pool` is the learner's other words (distractors); `days_since_meet` gates
    look-alike distractors; `usage_checks` are authored closed usage checks (stage 4 builds nothing without them);
    `alternatives` are other correct words known from a solver or the learner. Every item passes the leak check."""
    entry, _ = _without_excluded_sentence(entry, stage, seen_sentences, skipped_sentences)
    items, _reasons = _build(entry, stage, pool or [], days_since_meet, usage_checks, alternatives)
    return items


def meet_card(entry: dict[str, Any]) -> dict[str, str]:
    """Local display for a stage-1 meet item. Includes the scene fields: render on this computer only, never send
    the result to a model, a log or a report. A Thai gloss is allowed at stage 1."""
    keys = ("word", "sentence", "useFor", "meaningTh", "metIn", "originalLine")
    return {k: entry.get(k, "") or "" for k in keys}


def public_item(item: dict[str, Any]) -> dict[str, Any]:
    """The item without its answer key, accepted alternatives and lemma: the only form a client may receive."""
    return {k: v for k, v in item.items() if k not in _PRIVATE_KEYS}


# --- Checker --------------------------------------------------------------------------------------------------------
def _known_for(item: dict[str, Any], dictionary: set[str] | None) -> set[str]:
    return set(public_words()) | set(item.get("known", [])) | {normalize(w) for w in (dictionary or ())}


def _is_known(answer: str, known: set[str]) -> bool:
    parts = tokens(answer)
    return bool(parts) and all(t in known for t in parts)


def check_detail(item: dict[str, Any], answer: str, dictionary: set[str] | None = None) -> dict[str, str]:
    """Grade an answer: {"result": correct | spelling_slip | valid_alternative | wrong, "note": code}.

    Notes: exact, empty, slip, alternative, wrong_form (another inflection of the target), different_word, wrong.
    Choice items grade by exact option text only. A slip needs an answer that is NOT a known word: the public list
    (`common_words.txt`), the learner's own words (kept on the item) and the optional `dictionary` set. So "than" and
    "them" are wrong for "then", while "reluctnat" is a slip for "reluctant"."""
    if item["type"] == T_MEET:
        raise ValueError("display items have no answer to check")
    given = normalize(answer)
    if not given:
        return {"result": WRONG, "note": "empty"}
    known = _known_for(item, dictionary)
    accepted = {normalize(a) for a in item["accepted"]}
    if item.get("inflectionsOk"):
        for a in list(accepted):
            accepted |= {f for f in forms_of(a) if f in known}  # generated forms must be real words
    if given in accepted:
        return {"result": CORRECT, "note": "exact"}
    if item["options"] is not None:
        return {"result": WRONG, "note": "wrong"}
    if given in {normalize(a) for a in item.get("alternatives", [])}:
        return {"result": ALTERNATIVE, "note": "alternative"}
    family: set[str] = set()
    for a in accepted | {item["lemma"]}:
        family |= forms_of(a)
    if given in family or any(a in forms_of(given) for a in accepted | {item["lemma"]}):
        return {"result": WRONG, "note": "wrong_form"}
    if item.get("slipOk"):
        for a in sorted(accepted):
            if len(a) >= SLIP_MIN_LEN and edit_distance(given, a, 1) == 1:
                if _is_known(given, known):
                    return {"result": WRONG, "note": "different_word"}  # a real word, not a slip
                return {"result": SLIP, "note": "slip"}
    return {"result": WRONG, "note": "wrong"}


def check(item: dict[str, Any], answer: str, dictionary: set[str] | None = None) -> str:
    return check_detail(item, answer, dictionary)["result"]


def to_attempt_result(result: str) -> str:
    """Map a checker result to a `word_stages` attempt result (wrong -> miss)."""
    return _RESULT_FOR_ATTEMPT[result]


def attempt_for(
    item: dict[str, Any],
    result: str,
    *,
    session: str,
    day: str,
    attempt_key: str,
    help: bool = False,
    latency_ms: int | None = None,
    first_try: bool | None = None,
) -> dict[str, Any]:
    """A `word_stages.record_attempt` record for a graded item. `session` and `attempt_key` are caller-made unique
    strings that are hashed here, so no text reaches the record."""
    rec: dict[str, Any] = {
        "attemptId": ws.opaque_id("attemptId", attempt_key),
        "wordId": item["wordId"],
        "itemId": item["itemId"],
        "promptId": item["promptId"],
        "session": ws.opaque_id("session", session),
        "kind": item["kind"],
        "result": to_attempt_result(result),
        "help": bool(help),
        "date": day,
    }
    if latency_ms is not None:
        rec["latencyMs"] = int(latency_ms)
    if first_try is not None:
        rec["firstTry"] = bool(first_try)
    return rec


# --- Fresh items remaining (exhaustion) -----------------------------------------------------------------------------
def seen_ids(store: dict[str, Any], word_id: str) -> tuple[set[str], set[str]]:
    """Item ids and prompt ids already shown for a word (any attempt: a miss shows the answer)."""
    attempts = store.get("words", {}).get(word_id, {}).get("attempts", [])
    return {a["itemId"] for a in attempts}, {a["promptId"] for a in attempts}


def remaining_items(items: list[dict[str, Any]], store: dict[str, Any]) -> list[dict[str, Any]]:
    """Items that are still fresh for their word: neither the item id nor the prompt id has been shown yet.
    This mirrors the freshness rule of `word_stages`, so a used-up item can no longer carry exit evidence."""
    out = []
    for item in items:
        seen_items, seen_prompts = seen_ids(store, item["wordId"])
        if item["itemId"] not in seen_items and item["promptId"] not in seen_prompts:
            out.append(item)
    return out


def fresh_remaining(entry: dict[str, Any], stage: int, store: dict[str, Any], **kwargs: Any) -> int:
    """How many fresh Option A items a word still has at a stage (see `build_items` for the keyword arguments)."""
    return len(remaining_items(build_items(entry, stage, **kwargs), store))


# --- Gap report -----------------------------------------------------------------------------------------------------
def gap_report(
    entries: list[dict[str, Any]],
    *,
    store: dict[str, Any] | None = None,
    usage_checks: dict[str, list[dict[str, Any]]] | None = None,
    days_since_meet: int = NEAR_AFTER_DAYS,
    seen_sentences: frozenset[str] = frozenset(),
    skipped_sentences: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Per opaque word id: items built and fresh items REMAINING per stage (against `store`, the word-stage records),
    the stages with none built, the stages used up (`exhausted_option_a`) and reason codes. Counts and codes only:
    no word, prompt or answer appears. Stage 2 is built as after a day's gap (near words allowed). Without AI
    items a word can run out of fresh items after misses; the report shows where."""
    store = store if store is not None else ws.new_store()
    words: dict[str, Any] = {}
    totals = {str(s): 0 for s in STAGES}
    used_up = {str(s): 0 for s in STAGES if s > 1}
    for entry in sorted(entries, key=lambda e: e["id"]):
        wid = ws.opaque_word_id(entry["id"])
        counts: dict[str, int] = {}
        remaining: dict[str, int] = {}
        why: dict[str, list[str]] = {}
        exhausted: list[int] = []
        for stage in STAGES:
            source, exclusion = _without_excluded_sentence(entry, stage, seen_sentences, skipped_sentences)
            items, reasons = _build(
                source, stage, [e for e in entries if e is not entry], days_since_meet,
                (usage_checks or {}).get(wid), None,
            )  # fmt: skip
            fresh = remaining_items(items, store)
            counts[str(stage)] = len(items)
            remaining[str(stage)] = len(fresh)
            if not items:
                totals[str(stage)] += 1
                why[str(stage)] = sorted(set(reasons) - ({"no_sentence"} if exclusion else set()))
            elif stage > 1 and not fresh:
                exhausted.append(stage)
                used_up[str(stage)] += 1
                why[str(stage)] = ["exhausted_option_a"]
            if exclusion:
                why.setdefault(str(stage), []).append(exclusion)
        words[wid] = {
            "counts": counts,
            "remaining": remaining,
            "missing": [int(s) for s, n in counts.items() if n == 0],
            "exhausted": exhausted,
            "reasons": why,
        }
    return {"words": words, "wordsWithoutItems": totals, "wordsExhausted": used_up, "count": len(words)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="english_engine.word_items", description="Option A item gap report (counts only)."
    )
    parser.add_argument("cmd", choices=["gap"])
    parser.parse_args(argv)
    from english_engine import sentence_progress, vocab_bank

    seen, skipped = sentence_progress.excluded_sentences()
    report = gap_report(
        [e for e in vocab_bank.load_bank()["entries"] if not vocab_bank.is_draft(e)],
        store=ws.load_store(),
        seen_sentences=seen,
        skipped_sentences=skipped,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
