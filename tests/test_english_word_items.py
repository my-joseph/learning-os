"""Tests for the Option A item templates and checker. Synthetic words only: no real vocabulary or learner text."""

import json

import pytest

from english_engine import word_items as wi
from english_engine import word_stages as ws

SCENE_SENTINEL = "SCENE-SENTINEL"
LINE_SENTINEL = "LINE-SENTINEL"


def entry(eid, word, pos="adjective", th="", sentence="", use_for="", **extra):
    return {
        "id": eid,
        "word": word,
        "pos": [pos] if pos else [],
        "meaningTh": th,
        "sentence": sentence,
        "useFor": use_for,
        "metIn": SCENE_SENTINEL,
        "originalLine": LINE_SENTINEL,
        "flags": [],
        **extra,
    }


TARGET = entry(
    "e1",
    "zorbant",
    th="th-one",
    sentence="The old cat was zorbant to leave the box.",
    use_for="to say someone does not want to do a thing",
)
POOL = [
    entry("p1", "glimba", "noun", "th-p1", use_for="a small tool for a garden"),
    entry("p2", "venzil", "verb", "th-p2", use_for="to carry water in a bucket"),
    entry("p3", "okdrun", "noun", "th-p3", use_for="a place where people wait"),
    entry("p4", "tramby", "adjective", "th-p4", use_for="very cold in the morning"),
]


def items(stage, e=TARGET, **kw):
    kw.setdefault("pool", POOL)
    return wi.build_items(e, stage, **kw)


def by_type(found, kind):
    return [i for i in found if i["type"] == kind]


# --- stage 1 -------------------------------------------------------------------------------------------------------
def test_stage_1_is_one_display_item_that_is_not_evidence_and_holds_no_scene_text():
    (item,) = items(1)
    assert item["type"] == wi.T_MEET and item["stage"] == 1 and item["evidence"] is False
    assert item["kind"] == ws.KIND_MEET
    blob = json.dumps(wi.public_item(item))  # what a client may receive
    assert SCENE_SENTINEL not in blob and LINE_SENTINEL not in blob and "zorbant" not in blob
    assert SCENE_SENTINEL not in json.dumps(item) and LINE_SENTINEL not in json.dumps(item)
    card = wi.meet_card(TARGET)  # local display only: may show the scene fields and a Thai gloss
    assert card["metIn"] == SCENE_SENTINEL and card["originalLine"] == LINE_SENTINEL and card["meaningTh"] == "th-one"
    with pytest.raises(ValueError):
        wi.check(item, "anything")


# --- stage 2 -------------------------------------------------------------------------------------------------------
def test_stage_2_builds_choice_items_with_one_accepted_answer_and_english_cues():
    found = items(2)
    assert {i["type"] for i in found} == {wi.T_PICK_SITUATION, wi.T_PICK_WORD, wi.T_PICK_WORD_SENTENCE}
    for item in found:
        assert item["stage"] == 2 and item["kind"] == ws.KIND_GRASP and item["evidence"]
        assert 3 <= len(item["options"]) <= 4 and len(item["accepted"]) == 1
        assert wi.normalize(item["accepted"][0]) in {wi.normalize(o) for o in item["options"]}
        assert not wi.has_thai(item["prompt"] + " ".join(item["options"]))
    pick_word = by_type(found, wi.T_PICK_WORD)[0]
    assert not wi.leaks_target(pick_word["prompt"], "zorbant")
    assert wi.T_PICK_WORD_SENTENCE not in {i["type"] for i in items(2, e={**TARGET, "sentence": "No target here."})}


def test_first_day_distractors_are_never_look_alikes_and_near_words_wait_for_the_gap():
    near = entry("p9", "zorbanta", "adjective", "th-p9", use_for="a quiet kind of day")
    day0 = items(2, pool=POOL + [near], days_since_meet=0)
    for item in by_type(day0, wi.T_PICK_WORD):
        assert "zorbanta" not in item["options"]
    for item in day0:
        assert all(
            not wi.look_alike(o, "zorbant")
            for o in item["options"]
            if wi.normalize(o) != "zorbant" and item["type"] == wi.T_PICK_WORD
        )
    day1 = by_type(items(2, pool=POOL + [near], days_since_meet=1), wi.T_PICK_WORD)[0]
    assert "zorbanta" in day1["options"]  # near words start only after a day's gap
    assert wi.look_alike("zorbant", "zorbanta") and not wi.look_alike("zorbant", "glimba")


def test_too_few_distractors_gives_no_choice_item_and_same_thai_meaning_is_excluded():
    assert items(2, pool=POOL[:1]) == []
    twin = [{**p, "meaningTh": "th-one"} for p in POOL]  # same Thai meaning as the target: likely synonyms
    assert items(2, pool=twin) == []


def test_stage_2_needs_a_clean_use_for_or_gives_no_situation_items():
    for bad in ("", "ใช้เมื่อไม่อยากทำ", "to be zorbant about it"):
        found = items(2, e={**TARGET, "useFor": bad, "sentence": ""})
        assert found == []


# --- stage 3 -------------------------------------------------------------------------------------------------------
def test_stage_3_has_two_different_typed_prompts_with_distinct_ids():
    found = items(3)
    assert {i["type"] for i in found} == {wi.T_CLOZE_SENTENCE, wi.T_CLOZE_INTENT}
    assert len({i["itemId"] for i in found}) == 2 and len({i["promptId"] for i in found}) == 2
    for item in found:
        assert item["stage"] == 3 and item["kind"] == ws.KIND_RECALL and item["options"] is None
        assert "_____" in item["prompt"] or item["type"] == wi.T_CLOZE_INTENT
        assert not wi.leaks_target(item["prompt"], "zorbant")
    sentence_item = by_type(found, wi.T_CLOZE_SENTENCE)[0]
    assert sentence_item["accepted"] == ["zorbant"] and sentence_item["frame"] == "adjective"


def test_cloze_accepts_only_the_form_that_fits_the_blank():
    e = {**TARGET, "sentence": "She was zorbantly shy."}
    item = by_type(items(3, e=e), wi.T_CLOZE_SENTENCE)[0]
    assert item["accepted"] == ["zorbantly"]
    assert wi.check_detail(item, "zorbant") == {"result": wi.WRONG, "note": "wrong_form"}
    assert wi.check(item, "zorbantly") == wi.CORRECT


def test_ambiguous_or_missing_sentence_never_builds_a_sentence_cloze():
    twice = {**TARGET, "sentence": "A zorbant cat and a zorbantly cat."}
    assert by_type(items(3, e=twice), wi.T_CLOZE_SENTENCE) == []
    for sentence in ("", "A sentence without it.", "ประโยคภาษาไทย"):
        found = items(3, e={**TARGET, "sentence": sentence})
        assert by_type(found, wi.T_CLOZE_SENTENCE) == []
        assert by_type(found, wi.T_CLOZE_INTENT)  # the intent item still exists from useFor


def test_open_intent_without_a_sentence_frame_accepts_inflections_but_marks_it():
    e = {**TARGET, "sentence": ""}
    (item,) = items(3, e=e)
    assert item["type"] == wi.T_CLOZE_INTENT and item["inflectionsOk"] is True
    assert wi.check(item, "Zorbantly") == wi.WRONG  # generated forms must be real words: unknown here
    assert wi.check_detail(item, "Zorbantly")["note"] == "wrong_form"
    (known_form,) = wi.build_items(e, 3, pool=POOL + [entry("p9", "zorbantly", "adverb", "th-p9")])
    assert wi.check(known_form, "Zorbantly") == wi.CORRECT  # a word the learner has (or the public list has)
    assert wi.check(known_form, "zorbants") == wi.WRONG  # still not a real word


def test_use_for_empty_thai_or_leaking_falls_back_to_sentence_or_no_item():
    for bad in ("", "ใช้เมื่อไม่อยากทำ", "someone who is zorbant", "a zorban kind of feeling"):
        found = items(3, e={**TARGET, "useFor": bad})
        assert [i["type"] for i in found] == [wi.T_CLOZE_SENTENCE]
        assert items(3, e={**TARGET, "useFor": bad, "sentence": ""}) == []


# --- stage 4 -------------------------------------------------------------------------------------------------------
GOOD_USAGE = {"prompt": "Pick the best partner word: a ___ answer", "options": ["alpha", "beta", "gamma"], "answer": 1}


def test_stage_4_builds_nothing_without_authored_usage_checks():
    assert items(4) == []
    (item,) = items(4, usage_checks=[GOOD_USAGE])
    assert item["type"] == wi.T_USAGE and item["stage"] == 4 and item["kind"] == ws.KIND_USAGE
    assert wi.check(item, "beta") == wi.CORRECT and wi.check(item, "alpha") == wi.WRONG


@pytest.mark.parametrize(
    "bad",
    [
        {**GOOD_USAGE, "options": ["alpha", "beta"]},
        {**GOOD_USAGE, "options": ["alpha", "ALPHA", "gamma"]},
        {**GOOD_USAGE, "answer": 5},
        {**GOOD_USAGE, "prompt": "Use zorbant here ___"},
        {**GOOD_USAGE, "prompt": "Use zorbanty here ___"},
        {**GOOD_USAGE, "prompt": "ใช้คำไหน ___"},
        {"prompt": "x", "options": "abc", "answer": 0},
    ],
)
def test_malformed_or_leaking_usage_checks_are_rejected(bad):
    assert items(4, usage_checks=[bad]) == []


# --- leak probes ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "she is zorbant today",
        "ZORBANT!",
        "a zorbantly shy cat",
        "zorbants everywhere",
        "a zorban kind of day",  # 6-letter stem of a 7-letter target
        "zorbanti",
    ],
)
def test_leak_check_catches_target_forms_and_long_stems(text):
    assert wi.leaks_target(text, "zorbant")


@pytest.mark.parametrize("text", ["a zorb of corn", "a quiet kind of day", "the zo club"])
def test_leak_check_allows_unrelated_and_short_shared_prefixes(text):
    assert not wi.leaks_target(text, "zorbant")


def test_leak_check_for_a_multi_word_target_looks_at_its_content_word():
    assert wi.leaks_target("Please zib up now", "zib up")
    assert wi.leaks_target("She zibbed it", "zib up") is True  # doubled-letter form of the content word
    assert wi.leaks_target("a zibbing day", "zib up")
    assert not wi.leaks_target("Please stand up now", "zib up")  # "up" alone is not a leak


def test_multi_word_target_cloze_blanks_the_whole_phrase_and_checks_exact_phrase():
    e = entry("m1", "zib up", "phrasal verb", sentence="They will zib up the old box.", use_for="to make a box shut")
    item = by_type(items(3, e=e), wi.T_CLOZE_SENTENCE)[0]
    assert "_____ the old box" in item["prompt"] and item["accepted"] == ["zib up"]
    assert wi.check(item, "  ZIB   UP ") == wi.CORRECT
    assert wi.check(item, "zib") == wi.WRONG
    assert wi.check(item, "zib upp") == wi.SLIP


def test_no_item_of_any_stage_leaks_the_target_or_uses_scene_fields():
    for stage in (1, 2, 3, 4):
        for item in items(stage, usage_checks=[GOOD_USAGE], days_since_meet=1):
            blob = json.dumps(item)
            assert SCENE_SENTINEL not in blob and LINE_SENTINEL not in blob
            if item["type"] not in (wi.T_PICK_SITUATION, wi.T_MEET):
                assert not wi.leaks_target(item["prompt"], "zorbant")


# --- checker probes ------------------------------------------------------------------------------------------------
@pytest.fixture
def typed():
    return by_type(items(3), wi.T_CLOZE_SENTENCE)[0]


def test_checker_exact_case_whitespace_and_punctuation(typed):
    for given in ("zorbant", "  ZORBANT  ", "Zorbant.", "\tzorbant\n"):
        assert wi.check(typed, given) == wi.CORRECT


def test_checker_inflection_is_the_wrong_form_unless_allowed(typed):
    for given in ("zorbantly", "zorbants", "zorbanted"):
        assert wi.check_detail(typed, given) == {"result": wi.WRONG, "note": "wrong_form"}
    allowed = {**typed, "inflectionsOk": True, "known": ["zorbantly"]}
    assert wi.check(allowed, "zorbantly") == wi.CORRECT
    assert wi.check({**allowed, "known": []}, "zorbantly") == wi.WRONG


def test_checker_spelling_slip_is_edit_distance_one_only(typed):
    for given in ("zorbent", "zorbnt", "zorbbant", "zorbatn"):  # substitution, deletion, insertion, swap
        assert wi.check(typed, given) == wi.SLIP
    assert wi.check(typed, "zorbxxt") == wi.WRONG  # two letters off
    short = {**typed, "accepted": ["cat"], "lemma": "cat"}
    assert wi.check(short, "car") == wi.WRONG  # short words one letter off may be another word


def test_checker_slip_is_not_given_to_a_different_real_word(typed):
    assert wi.check_detail(typed, "zorbent", dictionary={"zorbent"})["note"] == "different_word"
    assert wi.check(typed, "zorbent", dictionary={"other"}) == wi.SLIP


def test_checker_valid_alternative_comes_only_from_the_items_list():
    e = {**TARGET}
    item = by_type(items(3, e=e, alternatives=["Quinty", "zorbant", " blorn "]), wi.T_CLOZE_SENTENCE)[0]
    assert item["alternatives"] == ["blorn", "quinty"]  # the target itself is not an alternative
    assert wi.check(item, "QUINTY") == wi.ALTERNATIVE
    assert wi.check(item, "blorn") == wi.ALTERNATIVE
    assert wi.check(item, "mmmm") == wi.WRONG
    assert wi.check(item, "zorbant") == wi.CORRECT  # accepted wins over alternatives


def test_checker_empty_and_blank_answers_are_wrong(typed):
    for given in ("", "   ", "\n", None):
        assert wi.check_detail(typed, given) == {"result": wi.WRONG, "note": "empty"}


def test_choice_items_grade_exact_option_text_only():
    pick = by_type(items(2), wi.T_PICK_WORD)[0]
    assert wi.check(pick, "ZORBANT ") == wi.CORRECT
    assert wi.check(pick, "zorbent") == wi.WRONG  # no slip credit on options
    assert (
        wi.check(pick, pick["options"][0] if wi.normalize(pick["options"][0]) != "zorbant" else pick["options"][1])
        == wi.WRONG
    )


# --- plugging into word_stages -------------------------------------------------------------------------------------
def test_checker_results_map_to_attempt_results_and_record_cleanly():
    assert {r: wi.to_attempt_result(r) for r in (wi.CORRECT, wi.SLIP, wi.ALTERNATIVE, wi.WRONG)} == {
        "correct": ws.RESULT_CORRECT,
        "spelling_slip": ws.RESULT_SLIP,
        "valid_alternative": ws.RESULT_ALT,
        "wrong": ws.RESULT_MISS,
    }
    store = ws.new_store()
    item = by_type(items(3), wi.T_CLOZE_SENTENCE)[0]
    assert ws.introduce_word(store, item["wordId"], "2030-01-01") == "introduced"
    for n, result in enumerate((wi.CORRECT, wi.SLIP, wi.WRONG, wi.ALTERNATIVE)):
        rec = wi.attempt_for(
            item, result, session="sess-1", day="2030-01-01", attempt_key=f"k{n}", latency_ms=500, first_try=True
        )
        assert ws.record_attempt(store, rec) == "recorded"
    meet = items(1)[0]
    assert (
        ws.record_attempt(store, wi.attempt_for(meet, wi.CORRECT, session="sess-1", day="2030-01-01", attempt_key="k9"))
        == "recorded"
    )
    kinds = {a["kind"] for a in store["words"][item["wordId"]]["attempts"]}
    assert kinds == {ws.KIND_RECALL, ws.KIND_MEET}
    ws.validate_store(store)  # no text anywhere in the records


# --- ids, key hygiene, determinism ---------------------------------------------------------------------------------
def test_ids_are_opaque_typed_and_stable_and_the_key_is_stripped_for_clients():
    first, second = items(3), items(3)
    assert first == second  # deterministic
    for item in first:
        assert ws.ID_PATTERNS["itemId"].match(item["itemId"]) and ws.ID_PATTERNS["promptId"].match(item["promptId"])
        assert ws.ID_PATTERNS["wordId"].match(item["wordId"]) and item["wordId"] == ws.opaque_word_id("e1")
        public = wi.public_item(item)
        assert not ({"accepted", "alternatives", "lemma", "inflectionsOk", "slipOk"} & set(public))
        assert "zorbant" not in json.dumps({k: v for k, v in public.items() if k != "options"}).lower().replace(
            "_____", ""
        )


def test_a_changed_prompt_text_gives_a_new_prompt_id_but_the_same_item_id():
    a = by_type(items(3), wi.T_CLOZE_INTENT)[0]
    b = by_type(items(3, e={**TARGET, "useFor": "to say a person is slow to act"}), wi.T_CLOZE_INTENT)[0]
    assert a["itemId"] == b["itemId"] and a["promptId"] != b["promptId"]


# --- gap report ----------------------------------------------------------------------------------------------------
def test_gap_report_has_counts_and_codes_only():
    sparse = entry("g1", "blimmer", "noun", "th-g1")  # no sentence, no useFor
    report = wi.gap_report([TARGET, sparse] + POOL)
    wid = ws.opaque_word_id("g1")
    assert report["words"][wid]["missing"] == [2, 3, 4]
    assert report["words"][wid]["reasons"]["3"] == ["no_clean_use_for", "no_sentence"]
    assert report["words"][ws.opaque_word_id("e1")]["counts"]["3"] == 2
    assert report["words"][ws.opaque_word_id("e1")]["missing"] == [4]
    assert report["count"] == 6 and report["wordsWithoutItems"]["1"] == 0
    blob = json.dumps(report)
    for text in ("zorbant", "blimmer", "glimba", SCENE_SENTINEL, LINE_SENTINEL, "th-one"):
        assert text not in blob


def test_gap_cli_prints_counts_only(tmp_path, monkeypatch, capsys):
    from english_engine import vocab_bank

    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "progress"))
    vocab_bank.save_bank({"entries": [TARGET] + POOL})
    assert wi.main(["gap"]) == 0
    out = capsys.readouterr().out
    assert "zorbant" not in out and SCENE_SENTINEL not in out and '"count": 5' in out


# --- review round 1 ------------------------------------------------------------------------------------------------
def plain(word, *, sentence="", use_for="", pos="adjective"):
    return entry("x-" + word, word, pos, "th-x-" + word, sentence=sentence, use_for=use_for)


def typed_item(word):
    e = plain(word, sentence=f"It was very {word} to see.")
    return by_type(wi.build_items(e, 3, pool=[]), wi.T_CLOZE_SENTENCE)[0]


def test_slip_is_not_given_to_other_known_words():
    then = typed_item("then")
    for other in ("than", "them", "thin", "when", "the"):
        assert wi.check(then, other) == wi.WRONG, other
    assert wi.check_detail(then, "than")["note"] == "different_word"
    assert wi.check(typed_item("reluctant"), "reluctnat") == wi.SLIP
    assert wi.check(typed_item("reluctant"), "reluctent") == wi.SLIP


def test_slip_treats_the_learners_own_words_as_known():
    item = by_type(
        wi.build_items(TARGET, 3, pool=POOL + [entry("p9", "zorbent", "adjective", "th-p9")]), wi.T_CLOZE_SENTENCE
    )[0]
    assert wi.check(item, "zorbent") == wi.WRONG  # another word in the learner's bank
    assert wi.check(by_type(items(3), wi.T_CLOZE_SENTENCE)[0], "zorbent") == wi.SLIP
    assert "known" not in wi.public_item(item)


def test_multi_word_slip_needs_an_unknown_token():
    e = entry("m2", "zib up", "phrasal verb", sentence="They will zib up the box.", use_for="to close a box")
    item = by_type(wi.build_items(e, 3, pool=[]), wi.T_CLOZE_SENTENCE)[0]
    assert wi.check(item, "zib op") == wi.SLIP
    assert wi.check(item, "zib us") == wi.WRONG  # "us" is a known word: a different phrase


@pytest.mark.parametrize(
    ("text", "target"),
    [
        ("They gave up quickly", "give up"),
        ("She had given it away", "give up"),
        ("He ran home", "run"),
        ("A running cat", "run"),
        ("She went home", "go"),
        ("An unhappy day", "happy"),
        ("It was happily done", "happy"),
        ("Better days", "good"),
    ],
)
def test_leak_check_covers_irregular_forms_and_contained_targets(text, target):
    assert wi.leaks_target(text, target)


def test_leak_check_does_not_flag_unrelated_text_for_those_targets():
    assert not wi.leaks_target("They stopped early", "give up")
    assert not wi.leaks_target("A fast cat", "run")


def test_cloze_intent_does_not_reuse_the_blanked_sentence():
    found = items(3)
    sentence_item = by_type(found, wi.T_CLOZE_SENTENCE)[0]
    intent = by_type(found, wi.T_CLOZE_INTENT)[0]
    assert "leave the box" in sentence_item["prompt"] and "leave the box" not in intent["prompt"]
    assert "(adjective) _____" in intent["prompt"] and intent["frame"] == "adjective"
    no_pos = wi.build_items({**TARGET, "pos": []}, 3, pool=POOL)
    assert "\n_____\n" in by_type(no_pos, wi.T_CLOZE_INTENT)[0]["prompt"]


def test_pick_word_and_pick_word_for_sentence_use_different_distractors_when_possible():
    big = POOL + [
        entry("p5", "brunda", "noun", "th-p5", use_for="a loud sound in the night"),
        entry("p6", "quilot", "noun", "th-p6", use_for="a thing for a long walk"),
        entry("p7", "snavel", "noun", "th-p7", use_for="a person who sells bread"),
    ]
    found = wi.build_items(TARGET, 2, pool=big)
    pick = {wi.normalize(o) for o in by_type(found, wi.T_PICK_WORD)[0]["options"]} - {"zorbant"}
    sent = {wi.normalize(o) for o in by_type(found, wi.T_PICK_WORD_SENTENCE)[0]["options"]} - {"zorbant"}
    assert len(pick) == 3 and len(sent) >= 2 and not (pick & sent)
    small = wi.build_items(TARGET, 2, pool=POOL[:3])  # not enough words for two disjoint sets: reuse is allowed
    assert by_type(small, wi.T_PICK_WORD) and by_type(small, wi.T_PICK_WORD_SENTENCE)


def test_public_word_list_is_small_public_data():
    words = wi.public_words()
    assert {"then", "than", "them", "happy", "gave", "ran"} <= words
    assert "zorbant" not in words and "reluctant" not in words
    text = wi.COMMON_WORDS_PATH.read_text(encoding="utf-8")
    assert len(text) < 20_000 and text.lstrip().startswith("#")


# --- exhaustion ----------------------------------------------------------------------------------------------------
def test_remaining_items_drop_as_they_are_used_and_the_report_flags_exhaustion():
    store = ws.new_store()
    built = items(3)
    wid = built[0]["wordId"]
    ws.introduce_word(store, wid, "2030-01-01")
    assert len(wi.remaining_items(built, store)) == 2 and wi.fresh_remaining(TARGET, 3, store, pool=POOL) == 2
    wi_report = wi.gap_report([TARGET] + POOL, store=store)["words"][wid]
    assert wi_report["remaining"]["3"] == 2 and wi_report["exhausted"] == []
    wi_attempt = wi.attempt_for(built[0], wi.WRONG, session="s1", day="2030-01-01", attempt_key="e1")
    assert ws.record_attempt(store, wi_attempt) == "recorded"
    assert wi.fresh_remaining(TARGET, 3, store, pool=POOL) == 1  # a miss shows the answer: that item is used up
    ws.record_attempt(store, wi.attempt_for(built[1], wi.CORRECT, session="s2", day="2030-01-02", attempt_key="e2"))
    assert wi.fresh_remaining(TARGET, 3, store, pool=POOL) == 0
    report = wi.gap_report([TARGET] + POOL, store=store)
    row = report["words"][wid]
    assert row["counts"]["3"] == 2 and row["remaining"]["3"] == 0
    assert row["exhausted"] == [3] and row["reasons"]["3"] == ["exhausted_option_a"] and 3 not in row["missing"]
    assert report["wordsExhausted"]["3"] == 1
    other = report["words"][ws.opaque_word_id("p1")]
    assert other["exhausted"] == []  # other words are untouched
    assert "zorbant" not in json.dumps(report)


def test_stage_4_without_authored_checks_still_reports_no_usage_checks():
    row = wi.gap_report([TARGET] + POOL)["words"][ws.opaque_word_id("e1")]
    assert row["reasons"]["4"] == ["no_usage_checks"] and 4 in row["missing"]
    with_checks = wi.gap_report([TARGET] + POOL, usage_checks={ws.opaque_word_id("e1"): [GOOD_USAGE]})
    assert with_checks["words"][ws.opaque_word_id("e1")]["counts"]["4"] == 1
