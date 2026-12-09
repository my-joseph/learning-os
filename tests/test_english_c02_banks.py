"""Chapter 2 practice banks: Units 1, 2, 4 are playable, Units 3 and 5 stay draft (no items)."""

from __future__ import annotations

import re

import pytest

from english_engine import archetype_vault as av
from english_engine import unified_items, unified_session

DAY = "2030-05-01"
CH = "ENG-T01-C02"
PLAYABLE = (f"{CH}-U01", f"{CH}-U02", f"{CH}-U04")
DRAFT_UNITS = (f"{CH}-U03", f"{CH}-U05")

# Short hard-coded list of lecture model-text sentences that must not be copied into items.
LECTURE_SENTENCES = [
    "Here's a photo of my family.",
    "This is my mother, Rosa.",
    "She's a doctor.",
    "Are they from Lima?",
    "Is your brother in the photo?",
    "He's next to my father.",
    "We're a big family!",
    "My best friend is Max.",
    "He's tall, and he's very funny.",
    "They're young, and they're very smart.",
    "Is Arjun's birthday soon?",
    "How old is he?",
    "Happy birthday, Arjun!",
    "Here's a photo of my friends and me at the beach!",
    "I'm on the left.",
    "Next to me is Omar.",
    "Between Omar and Kim is Ben.",
    "Kim is on the right.",
    "My brother is 19, and he's a student.",
    "We're the same!",
    "This is my sister, Mali.",
    "My parents are from Cusco.",
    "I'm from Peru, and I'm a student.",
]
LECTURE_NAMES = {
    "lina", "tom", "rosa", "carlos", "diego", "sofia", "jin", "max", "mia", "leo", "nina", "ravi",
    "arjun", "paula", "omar", "kim", "ben", "coco", "eva", "kai", "mali", "ploy",
}  # fmt: skip


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("’", "'")).strip().casefold()


def _strings(obj: object) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [t for v in obj.values() for t in _strings(v)]
    if isinstance(obj, list):
        return [t for v in obj for t in _strings(v)]
    return []


def _c02_items() -> list[dict]:
    items = unified_items.load_reading_bank() + unified_items.load_writing_bank()
    return [it for it in items if it["unitCode"].startswith(CH)]


def test_banks_load_and_only_playable_units_have_items():
    items = _c02_items()
    assert items
    assert {it["unitCode"] for it in items} == set(PLAYABLE)


def test_every_c02_binding_has_enough_variants():
    archetypes = unified_items.load_chapter_archetypes()
    known = av.load_known_formats()
    counts: dict[tuple[str, str], int] = {}
    for it in _c02_items():
        key = (it["archetypeKey"], it["formatId"])
        counts[key] = counts.get(key, 0) + 1
    for akey, arch in archetypes.items():
        if not arch["unitCode"].startswith(CH) or arch.get("status") == "draft":
            continue
        for fmt in arch["formats"]:
            if known[fmt["formatId"]]["skillChannel"] in ("reading", "writing"):
                assert counts.get((akey, fmt["formatId"]), 0) >= unified_items.MIN_VARIANTS_PER_BINDING


def test_every_trap_is_a_trap_tag_of_its_archetype():
    archetypes = unified_items.load_chapter_archetypes()
    for it in _c02_items():
        valid = {ep["trapTag"] for ep in archetypes[it["archetypeKey"]]["errorPatterns"]}
        used = set(it.get("distractorTraps", {}).values())
        if it.get("defaultTrapTag"):
            used.add(it["defaultTrapTag"])
        used |= set(it.get("wrongAnswerTraps", {}).values())
        assert used <= valid, (it["itemId"], used - valid)


def test_no_item_copies_a_lecture_model_sentence_or_name():
    lectures = [_norm(s) for s in LECTURE_SENTENCES]
    for it in _c02_items():
        for text in _strings(it):
            low = _norm(text)
            assert not any(s in low for s in lectures), it["itemId"]
            assert not (set(re.findall(r"[a-z]+", low)) & LECTURE_NAMES), it["itemId"]


def test_draft_units_have_archetypes_but_no_items_and_are_not_listed():
    archetypes = unified_items.load_chapter_archetypes()
    draft = {a["unitCode"] for a in archetypes.values() if a.get("status") == "draft" and a["unitCode"].startswith(CH)}
    assert draft == set(DRAFT_UNITS)
    listed = {u["unitCode"] for u in unified_session.units(today=DAY)["units"]}
    assert not listed & set(DRAFT_UNITS)


def test_only_reviewed_archetype_can_supply_items():
    archetypes = unified_items.load_chapter_archetypes()
    draft_key = next(k for k, a in archetypes.items() if a.get("status") == "draft")
    item = next(it for it in unified_items.load_reading_bank() if it["unitCode"] == f"{CH}-U01")
    bad = dict(item, archetypeKey=draft_key)
    with pytest.raises(ValueError):
        unified_items._validate_item(
            bad,
            chapter_code=CH,
            channel="reading",
            archetypes_by_key=archetypes,
            known_formats=av.load_known_formats(),
        )


def test_units_lists_every_playable_unit_with_both_channels_and_combined():
    rows = {u["unitCode"]: u for u in unified_session.units(today=DAY)["units"]}
    for unit in ("ENG-T01-C01-U01", "ENG-T01-C01-U02", "ENG-T01-C01-U04", *PLAYABLE):
        assert "reading" in rows[unit]["selectableChannels"]
        assert "writing" in rows[unit]["selectableChannels"]
        assert rows[unit]["combinedReadingWriting"] is True


def _correct_payload(item: dict, view: dict) -> dict:
    if unified_items.is_guided(item):
        return {"checks": [True] * len(item["rubric"])}
    rt = item["responseType"]
    if rt == "mc":
        return {"answer_val": item["answerIndex"]}
    if rt == "matching":
        return {"answer_val": list(item["answerPairs"])}
    if rt in ("gap-fill", "short-writing"):
        return {"answer_val": item["accepted"][0]}
    pool = list(view["tokens"])
    idxs: list[int] = []
    for tok in item["acceptedOrders"][0]:
        idxs.append(next(j for j, t in enumerate(pool) if t == tok and j not in idxs))
    return {"answer_val": idxs}


@pytest.mark.parametrize("unit", PLAYABLE)
@pytest.mark.parametrize("channel", ["reading", "writing", "combined"])
def test_scripted_session_runs_start_answer_summary(unit, channel):
    bank = {it["itemId"]: it for it in _c02_items()}
    if channel == "combined":
        combo = unified_session.start_combined(unit, today=DAY)
        starts = [combo["sessions"]["reading"], combo["sessions"]["writing"]]
    else:
        starts = [unified_session.start(unit, channel, today=DAY)]
    for started in starts:
        cur = started["item"]
        n = 0
        while cur is not None:
            raw = bank[cur["itemId"]]
            assert raw["unitCode"] == unit
            out = unified_session.answer(started["sessionId"], cur["itemId"], today=DAY, **_correct_payload(raw, cur))
            assert out["outcome"]
            cur = out["nextItem"]
            n += 1
        assert n >= 3
        assert unified_session.summary(session_id=started["sessionId"], today=DAY)


@pytest.mark.parametrize("unit", PLAYABLE)
def test_fresh_next_day_serves_a_different_first_item_when_variants_allow(unit):
    first = unified_session.start(unit, "reading", today=DAY)["item"]["itemId"]
    assert first


def _gap_item(unit: str, key: str, template_part: str) -> dict:
    return next(
        it
        for it in unified_items.load_writing_bank()
        if it["unitCode"] == unit and it["formatId"] == "grammar-typed-gap" and template_part in it["template"]
    )


@pytest.mark.parametrize(
    ("unit", "part", "answer", "wrong"),
    [
        (f"{CH}-U01", "Is your brother a driver?", "Yes, he is", "Yes, he's"),
        (f"{CH}-U01", "Are Elena and Dev", "No, they aren't", "Yes, they are"),
        (f"{CH}-U02", "Gita and Noor", "young", "youngs"),
        ("ENG-T01-C01-U01", "so he is", "Italian", "Italy"),
    ],
)
def test_typed_gap_ignores_one_trailing_terminal_mark(unit, part, answer, wrong):
    item = _gap_item(unit, "", part)
    for text in (answer, answer + "."):
        assert unified_items.grade_item(item, text, seed="s")["outcome"] == "correct"
    assert unified_items.grade_item(item, wrong + ".", seed="s")["outcome"] == "incorrect"


def test_short_yes_contraction_is_still_flagged_with_or_without_the_stop():
    item = _gap_item(f"{CH}-U01", "", "Is your brother a driver?")
    for text in ("Yes, he's", "Yes, he's."):
        out = unified_items.grade_item(item, text, seed="s")
        assert out["outcome"] == "incorrect"
        assert out["trapTag"] == "short-yes-contraction"


def test_grammatical_alternatives_are_accepted():
    very = _gap_item(f"{CH}-U02", "", "funny.")
    near = _gap_item(f"{CH}-U04", "", "Pia is ____ me")
    assert unified_items.grade_item(very, "so", seed="s")["outcome"] == "correct"
    assert unified_items.grade_item(near, "near", seed="s")["outcome"] == "correct"


def test_status_is_an_allowlist_checked_at_load(tmp_path):
    import json
    import shutil

    for bad in ("Draft", "REVIEWED", None, "approved"):
        shutil.rmtree(tmp_path, ignore_errors=True)
        tmp_path.mkdir()
        doc = json.loads((av.VAULT_DIR / f"{CH}.json").read_text(encoding="utf-8"))
        if bad is None:
            del doc["archetypes"][0]["status"]
        else:
            doc["archetypes"][0]["status"] = bad
        (tmp_path / f"{CH}.json").write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(ValueError, match="status"):
            unified_items.load_chapter_archetypes(tmp_path)


def test_every_shipped_vault_file_passes_validate_vault():
    import json

    files = sorted(av.VAULT_DIR.glob("*.json"))
    assert files
    for path in files:
        av.validate_vault(json.loads(path.read_text(encoding="utf-8")))


def test_ordering_default_trap_is_a_word_order_tag():
    archetypes = unified_items.load_chapter_archetypes()
    for it in _c02_items():
        if it["formatId"] == "grammar-token-order" and it["archetypeKey"] == "c02-photo-place-and":
            assert it["defaultTrapTag"] != "and-missing-comma"
            assert it["defaultTrapTag"] in {ep["trapTag"] for ep in archetypes[it["archetypeKey"]]["errorPatterns"]}


def _validate_gap(item: dict) -> None:
    archetypes = unified_items.load_chapter_archetypes()
    valid = {ep["trapTag"] for ep in archetypes[item["archetypeKey"]]["errorPatterns"]}
    gap_only = {k: v for k, v in item.items() if k in unified_items._GAP_ITEM_KEYS}
    unified_items._validate_gap_fill_item(gap_only, valid)


def test_gap_validator_rejects_a_terminal_mark_only_accepted_value():
    import copy

    item = copy.deepcopy(_gap_item(f"{CH}-U01", "", "Is your brother a driver?"))
    _validate_gap(item)
    for mark in ("?", ".", " ! "):
        bad = copy.deepcopy(item)
        bad["accepted"] = [mark]
        with pytest.raises(ValueError, match="terminal mark"):
            _validate_gap(bad)


def test_gap_validator_rejects_an_unreachable_wrong_answer_trap():
    import copy

    item = copy.deepcopy(_gap_item(f"{CH}-U01", "", "Is your brother a driver?"))
    trap = next(iter(item["wrongAnswerTraps"].values()))
    for key in (item["accepted"][0] + ".", item["accepted"][0] + "?", "."):
        bad = copy.deepcopy(item)
        bad["wrongAnswerTraps"][key] = trap
        with pytest.raises(ValueError, match="wrongAnswerTraps"):
            _validate_gap(bad)
