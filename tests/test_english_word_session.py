"""Tests for the "My words" session bridge. Synthetic words only: no real vocabulary, progress or learner text."""

import io
import json

import pytest

from english_engine import sentence_progress as sp
from english_engine import vocab_bank
from english_engine import word_items as wi
from english_engine import word_session as sess
from english_engine import word_stages as ws

DAY1, DAY2, DAY3 = "2030-01-01", "2030-01-02", "2030-01-10"
SCENE = "SCENE-SENTINEL"
LINE = "LINE-SENTINEL"
THAI = "THAI-GLOSS-SENTINEL"
SESSION = "session-aaaaaaaa"
DEVICE = ws.opaque_id("device", "test-device")

WORDS = [
    ("zorbant", "adjective"), ("glimbar", "noun"), ("venzilo", "verb"), ("okdrun", "noun"),
    ("tramby", "adjective"), ("quelmix", "verb"), ("praxon", "noun"), ("sundril", "adjective"),
    ("wopfeld", "verb"), ("yarvish", "noun"), ("jenkort", "adjective"), ("mubleck", "verb"),
    ("harnuvo", "noun"), ("pilzort", "adjective"), ("dexlamp", "verb"), ("fusnick", "noun"),
]  # fmt: skip


def make_entry(i, word, pos):
    return {
        "id": f"synthetic-page-{i:03d}",
        "word": word,
        "rawTitle": word,
        "pos": [pos],
        "meaningTh": f"{THAI}-{i}",
        "sentence": f"The big dog had a {word} day at home.",
        "note": "",
        "metIn": f"{SCENE}-{i}",
        "originalLine": f"{LINE}-{i}",
        "useFor": f"a thing number {chr(97 + i)} for people in a quiet town",
        "source": None,
        "status": None,
        "created": f"2030-01-{i + 1:02d}",
        "flags": [],
    }


def write_bank(entries):
    bank = {"source": {}, "syncedAt": "2030-01-01T00:00:00+00:00", "count": len(entries), "entries": entries}
    vocab_bank.save_bank(bank)


@pytest.fixture()
def bank():
    entries = [make_entry(i, w, p) for i, (w, p) in enumerate(WORDS)]
    write_bank(entries)
    return entries


def wid(entry):
    return ws.opaque_word_id(entry["id"])


def meet_two(bank_entries, day=DAY1):
    ids = [x["wordId"] for x in sess.plan(day)["new"]]
    for n, w in enumerate(ids):
        assert sess.meet(day, w, SESSION, f"meet-key-{day}-{n}-aaaa")["status"] == "recorded"
    return ids


def first_due(plan_out):
    return plan_out["due"][0]


def correct_text(word_id, item_id, today):
    ctx = sess._load(today)
    found = sess._find_item(ctx, word_id, item_id, None)
    if found["options"]:
        return sess._expected_text(ctx, found)
    return found["accepted"][0]


def do_answer(today, word_id, item_id, text, n, **kw):
    return sess.answer(
        today, word_id, item_id, text, session=kw.pop("session", SESSION), attempt_key=f"key-{n:06d}-aaaa", **kw
    )


# --- Empty states ---------------------------------------------------------------------------------------------------
def test_no_bank_and_empty_bank_states():
    assert sess.plan(DAY1)["state"] == "no_bank"
    assert sess.summary(DAY1)["state"] == "no_bank"
    write_bank([])
    out = sess.plan(DAY1)
    assert out["state"] == "empty_bank" and out["due"] == [] and out["new"] == []


def test_fresh_plan_offers_at_most_two_new_words_and_nothing_due(bank):
    out = sess.plan(DAY1)
    assert out["state"] == "ok" and out["due"] == [] and len(out["new"]) == ws.MAX_NEW_PER_DAY
    assert out["caps"]["maxNewPerDay"] == 2 and out["caps"]["maxDueItems"] == 12
    assert not out["nothing"]


def test_draft_words_are_never_offered_and_other_statuses_are_unaffected():
    entries = [make_entry(i, w, p) for i, (w, p) in enumerate(WORDS)]
    statuses = ["Draft", " draft ", "Learning", "New word", "Pending review", None]
    for entry, status in zip(entries, statuses):
        entry["status"] = status
    write_bank(entries)
    offered = {x["wordId"] for x in sess.plan(DAY1)["new"]}
    assert offered == {wid(entries[2]), wid(entries[3])}  # drafts at 0 and 1 are skipped, order is kept
    for draft in entries[:2]:
        assert wid(draft) not in offered
        with pytest.raises(sess.BridgeError, match="unknown_word"):
            sess.meet(DAY1, wid(draft), SESSION, "meet-key-draft-aaaa")
    assert sess.summary(DAY1)["inBank"] == len(entries) - 2
    # Once the learner finishes it in Notion and the bank is synced, the word becomes normal.
    entries[0]["status"] = "New word"
    write_bank(entries)
    assert wid(entries[0]) in {x["wordId"] for x in sess.plan(DAY1)["new"]}


def test_a_bank_of_only_drafts_is_an_empty_bank():
    entries = [make_entry(i, w, p) for i, (w, p) in enumerate(WORDS[:3])]
    for entry in entries:
        entry["status"] = "Draft"
    write_bank(entries)
    assert sess.plan(DAY1)["state"] == "empty_bank"
    assert sess.plan(DAY1)["onlyDrafts"] is True
    assert sess.summary(DAY1) == {"state": "empty_bank", "today": DAY1, "onlyDrafts": True}
    write_bank([])
    assert "onlyDrafts" not in sess.plan(DAY1) and "onlyDrafts" not in sess.summary(DAY1)


def test_nothing_due_and_no_new_words_is_an_empty_state():
    write_bank([make_entry(i, w, p) for i, (w, p) in enumerate(WORDS[:2])])
    ids = meet_two([])
    assert len(ids) == 2
    out = sess.plan(DAY1)  # both are started; with two words there are no choice items, and the cap is used up
    assert out["due"] == [] and out["new"] == [] and out["outOfItems"] == 2 and out["nothing"] is True


# --- Privacy of the plan and of items ----------------------------------------------------------------------------------
def test_plan_and_summary_carry_no_text(bank):
    meet_two(bank)
    blobs = json.dumps([sess.plan(DAY2), sess.summary(DAY2)])
    for entry in bank:
        assert entry["word"] not in blobs and entry["useFor"] not in blobs
    for needle in (SCENE, LINE, THAI, "accepted", "alternatives"):
        assert needle not in blobs


def test_item_has_no_key_and_only_meet_card_has_scene_fields(bank):
    ids = meet_two(bank)
    meet_out = sess.item(DAY1, ids[0], None, 1)
    assert meet_out["card"]["originalLine"].startswith(LINE) and meet_out["card"]["metIn"].startswith(SCENE)
    assert meet_out["item"]["type"] == wi.T_MEET
    assert "originalLine" not in json.dumps(meet_out["item"]).replace('"localOnly": ["metIn", "originalLine"]', "")
    due = sess.plan(DAY2)["due"]
    assert due
    out = sess.item(DAY2, due[0]["wordId"], due[0]["itemId"])
    blob = json.dumps(out)
    for key in ("accepted", "alternatives", "lemma", "inflectionsOk", "slipOk", "known"):
        assert key not in out["item"]
    for needle in (SCENE, LINE, THAI):
        assert needle not in blob


def test_unknown_word_and_stale_item_are_short_codes(bank):
    assert sess.dispatch({"cmd": "item", "today": DAY1, "wordId": ws.opaque_id("wordId", "nope"), "stage": 1}) == {
        "error": "unknown_word"
    }
    some = wid(bank[0])
    assert sess.dispatch({"cmd": "item", "today": DAY1, "wordId": some, "itemId": ws.opaque_id("itemId", "x")}) == {
        "error": "stale_item"
    }


# --- Meet and caps --------------------------------------------------------------------------------------------------
def test_meet_starts_the_word_and_the_cap_holds(bank):
    first, second = meet_two(bank)
    store = ws.load_store()
    assert set(store["words"]) == {first, second}
    third = next(wid(e) for e in bank if wid(e) not in store["words"])
    with pytest.raises(sess.BridgeError) as exc:
        sess.meet(DAY1, third, SESSION, "meet-key-third-aaaa")
    assert exc.value.code == "cap"
    assert third not in ws.load_store()["words"]
    assert sess.meet(DAY1, first, SESSION, "meet-key-again-aaaa")["status"] == "exists"
    assert len(ws.load_store()["words"][first]["attempts"]) == 1


def test_started_words_are_due_for_a_same_day_retest(bank):
    ids = meet_two(bank)
    due = {d["wordId"] for d in sess.plan(DAY1)["due"]}
    assert due == set(ids)


# --- Answers --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("given", ["", "\u001c\u0085\t", "［？！］", "‘ … ’"])
def test_empty_normalized_answer_does_not_reveal_or_reserve(bank, given):
    word_id = seed_stage(bank, 0, 2)
    item_id = stage3_item(bank[0])["itemId"]
    before = ws.load_store()
    request = {
        "cmd": "answer",
        "today": DAY2,
        "wordId": word_id,
        "itemId": item_id,
        "answer": given,
        "session": SESSION,
        "attemptKey": "empty-answer-key",
    }
    assert sess.dispatch(request) == {"error": "empty_answer"}
    assert ws.load_store() == before
    assert "daily" not in sp.load()
    accepted = do_answer(DAY2, word_id, item_id, correct_text(word_id, item_id, DAY2), 81)
    assert accepted["result"] == "correct"


def test_correct_answer_is_recorded_without_text(bank):
    meet_two(bank)
    d = first_due(sess.plan(DAY2))
    out = do_answer(DAY2, d["wordId"], d["itemId"], correct_text(d["wordId"], d["itemId"], DAY2), 1, latency_ms=900)
    assert out["result"] == "correct" and out["recorded"] == "recorded" and "expected" not in out
    rec = ws.load_store()["words"][d["wordId"]]["attempts"][-1]
    assert rec["result"] == "correct" and rec["latencyMs"] == 900
    assert set(rec) <= ws.ATTEMPT_KEYS


def test_wrong_answer_shows_the_answer_and_is_a_miss_that_does_not_drop(bank):
    meet_two(bank)
    d = first_due(sess.plan(DAY2))
    out = do_answer(DAY2, d["wordId"], d["itemId"], "definitely not it", 2)
    assert out["result"] == "wrong" and out["expected"]
    assert out["stageBefore"] == out["stageAfter"]
    assert ws.load_store()["words"][d["wordId"]]["attempts"][-1]["result"] == "miss"
    # The retest uses the same item (not fresh now): the client requeues it by id and it is still gradable.
    again = do_answer(DAY2, d["wordId"], d["itemId"], out["expected"], 3, first_try=False)
    assert again["result"] == "correct" and again["stageAfter"] >= 1


def stage3_item(entry, n=0):
    """A typed stage-3 item for a word (fixture helper: items are rebuilt on demand)."""
    ctx = sess._load(DAY2)
    return sess._build(ctx, wid(entry), 3)[n]


def seed_stage(entries, index, stage):
    """Put a synthetic word at stage 2 or 3 through the engine, in dates well before the test days."""
    assert stage in (2, 3)
    e = entries[index]
    store = ws.load_store()
    word_id = wid(e)
    n = len(store["words"]) * 10
    ws.introduce_word(store, word_id, "2029-12-01")
    pool = [x for x in entries if x is not e]

    def rec(item, day, k):
        assert (
            ws.record_attempt(
                store,
                wi.attempt_for(item, "correct", session=f"seed-{day}-aaaa", day=day, attempt_key=f"seed-{n}-{k}-aaaa"),
            )
            == "recorded"
        )

    rec(wi.build_items(e, 1)[0], "2029-12-01", 0)
    grasp = wi.build_items(e, 2, pool=pool, days_since_meet=10)
    rec(grasp[0], "2029-12-01", 1)
    rec(grasp[1], "2029-12-03", 2)
    rec(grasp[2], "2029-12-03", 3)
    if stage == 3:
        recall = wi.build_items(e, 3, pool=pool, days_since_meet=10)
        rec(recall[0], "2029-12-05", 4)
        rec(recall[1], "2029-12-07", 5)
    ws.save_store(store)
    assert ws.word_status(store, word_id)["stage"] == stage
    return word_id


def typo(word):
    return word[:-1] + ("x" if word[-1] != "x" else "y")


def test_spelling_slip_is_neutral_and_retry_is_not_recorded(bank):
    word_id = seed_stage(bank, 0, 2)
    entry = bank[0]
    item = stage3_item(entry)
    out = do_answer(DAY2, word_id, item["itemId"], typo(entry["word"]), 4)
    assert out["result"] == "spelling_slip" and "expected" not in out
    assert out["stageBefore"] == out["stageAfter"]
    assert ws.load_store()["words"][word_id]["attempts"][-1]["result"] == "spelling_slip"
    count = len(ws.load_store()["words"][word_id]["attempts"])
    retry = do_answer(DAY2, word_id, item["itemId"], "still wrong", 5, mode="retry")
    assert retry["result"] == "wrong" and retry["recorded"] == "not_recorded" and retry["expected"]
    ok = do_answer(DAY2, word_id, item["itemId"], entry["word"], 6, mode="retry")
    assert ok["result"] == "correct"
    assert len(ws.load_store()["words"][word_id]["attempts"]) == count


def test_retry_is_not_an_answer_oracle(bank):
    word_id = seed_stage(bank, 0, 2)
    entry = bank[0]
    first, second = stage3_item(entry, 0), stage3_item(entry, 1)
    before = ws.load_store()
    # An unseen item: rejected, no answer returned, nothing recorded.
    with pytest.raises(sess.BridgeError) as exc:
        do_answer(DAY2, word_id, first["itemId"], "guess", 40, mode="retry")
    assert exc.value.code == "retry_not_allowed"
    assert sess.dispatch(
        {
            "cmd": "answer",
            "today": DAY2,
            "wordId": word_id,
            "itemId": first["itemId"],
            "answer": "guess",
            "session": SESSION,
            "attemptKey": "key-000041-aaaa",
            "mode": "retry",
        }
    ) == {"error": "retry_not_allowed"}
    assert ws.load_store() == before
    # A slip on one item does not open a retry on another, nor in another session.
    do_answer(DAY2, word_id, first["itemId"], typo(entry["word"]), 42)
    for item_id, session in ((second["itemId"], SESSION), (first["itemId"], "another-session-aaaa")):
        with pytest.raises(sess.BridgeError) as exc:
            do_answer(DAY2, word_id, item_id, "guess", 43, mode="retry", session=session)
        assert exc.value.code == "retry_not_allowed"
    # After a wrong answer the item is not retryable either (the answer was already shown).
    do_answer(DAY2, word_id, second["itemId"], "nope", 44)
    with pytest.raises(sess.BridgeError):
        do_answer(DAY2, word_id, second["itemId"], "guess", 45, mode="retry")


def test_only_the_target_stage_item_is_accepted(bank):
    ids = meet_two(bank)
    word_id = ids[0]
    entry = next(e for e in bank if wid(e) == word_id)
    before = ws.load_store()
    for mode in ("due", "speed"):
        with pytest.raises(
            sess.BridgeError
        ) as exc:  # a stage-1 word works toward stage 2, not toward the stage-3 recall
            do_answer(DAY2, word_id, stage3_item(entry)["itemId"], entry["word"], 50, mode=mode)
        assert exc.value.code == "not_target"
    with pytest.raises(sess.BridgeError) as exc:
        sess.hint(DAY2, word_id, stage3_item(entry)["itemId"], SESSION)
    assert exc.value.code == "not_target"
    assert ws.load_store() == before
    target = sess.plan(DAY2)["due"]
    assert any(d["wordId"] == word_id for d in target)


def test_hints_are_tracked_by_the_server_per_session_and_item(bank):
    ids = meet_two(bank)
    d = first_due(sess.plan(DAY2))
    other = next(w for w in ids if w != d["wordId"])
    out = sess.hint(DAY2, d["wordId"], d["itemId"], SESSION)
    assert out["hint"].startswith(THAI)
    assert [ws.opaque_id("session", SESSION), d["itemId"]] in sess._load_hints()
    # The client has no say: a "help" field in the request is ignored; the hint record decides.
    req = {
        "cmd": "answer",
        "today": DAY2,
        "wordId": d["wordId"],
        "itemId": d["itemId"],
        "answer": "x",
        "session": SESSION,
        "attemptKey": "key-000051-aaaa",
        "help": False,
    }
    assert "error" not in sess.dispatch(req)
    assert ws.load_store()["words"][d["wordId"]]["attempts"][-1]["help"] is True
    # Another session, or an item that had no hint, is not helped even if the client claims it.
    other_due = next(x for x in sess.plan(DAY2)["due"] if x["wordId"] == other)
    req2 = {**req, "wordId": other, "itemId": other_due["itemId"], "attemptKey": "key-000052-aaaa", "help": True}
    assert "error" not in sess.dispatch(req2)
    assert ws.load_store()["words"][other]["attempts"][-1]["help"] is False
    req3 = {
        **req,
        "session": "another-session-aaaa",
        "attemptKey": "key-000053-aaaa",
        "wordId": d["wordId"],
        "itemId": d["itemId"],
    }
    assert "error" not in sess.dispatch(req3)
    assert ws.load_store()["words"][d["wordId"]]["attempts"][-1]["help"] is False
    raw = (ws.english_dir() / "hints.json").read_text()
    for needle in (THAI, SCENE, LINE, *[b["word"] for b in bank]):
        assert needle not in raw
    with pytest.raises(sess.BridgeError):
        sess.hint(DAY2, d["wordId"], d["itemId"], "short")


def test_valid_alternative_is_neutral(bank, monkeypatch):
    word_id = seed_stage(bank, 0, 2)
    entry = bank[0]
    base = sess._build

    def with_alt(ctx, w, stage):
        items = base(ctx, w, stage)
        for it in items:
            it["alternatives"] = ["gleeb"]
        return items

    monkeypatch.setattr(sess, "_build", with_alt)
    item = stage3_item(entry)
    out = do_answer(DAY2, word_id, item["itemId"], "gleeb", 7)
    assert out["result"] == "valid_alternative" and out["expected"] == entry["word"]
    assert out["stageBefore"] == out["stageAfter"]


def test_lapse_counts_separate_local_days_not_page_loads(bank):
    word_id = seed_stage(bank, 0, 2)
    entry = bank[0]
    a, b = stage3_item(entry, 0), stage3_item(entry, 1)
    # A miss, a reload (a new session token) and a miss on a fresh item the same day: no drop.
    do_answer(DAY2, word_id, a["itemId"], "nope", 8, session="session-before-reload")
    do_answer(DAY2, word_id, b["itemId"], "nope", 9, session="session-after-reload")
    status = ws.word_status(ws.load_store(), word_id)
    assert status["drops"] == 0 and status["stage"] == 2
    # A miss on a second local day: dropped one stage.
    do_answer(DAY3, word_id, a["itemId"], "nope", 10, session="session-day-ten-aaa")
    status = ws.word_status(ws.load_store(), word_id)
    assert status["drops"] == 1 and status["stage"] == 1


def test_bad_input_is_rejected_without_echoing_text(bank):
    ids = meet_two(bank)
    d = first_due(sess.plan(DAY1))
    with pytest.raises(sess.BridgeError):
        do_answer(DAY1, d["wordId"], d["itemId"], "x" * 500, 10)
    with pytest.raises(sess.BridgeError):
        sess.answer(DAY1, d["wordId"], d["itemId"], "a", session="short", attempt_key="key-000011-aaaa")
    with pytest.raises(sess.BridgeError):
        do_answer(DAY1, d["wordId"], d["itemId"], "a", 11, mode="nope")
    with pytest.raises(sess.BridgeError):
        do_answer(DAY1, d["wordId"], d["itemId"], "a", 12, latency_ms=-5)
    with pytest.raises(sess.BridgeError):
        do_answer(DAY1, d["wordId"], d["itemId"], "a", 13, device="my-laptop")
    out = sess.dispatch(
        {
            "cmd": "answer",
            "today": DAY1,
            "wordId": ids[0],
            "itemId": "nope",
            "answer": entry_word(bank),
            "session": SESSION,
            "attemptKey": "key-000014-aaaa",
        }
    )
    assert set(out) == {"error"} and entry_word(bank) not in json.dumps(out)


def entry_word(bank):
    return bank[0]["word"]


# --- Caps and exhaustion --------------------------------------------------------------------------------------------
def test_due_items_are_capped_at_twelve(bank):
    # Introduce 14 words over 7 days with the 2-a-day cap, each with its meet record.
    store = ws.new_store()
    days = [f"2030-02-{d:02d}" for d in range(1, 8)]
    n = 0
    for k, entry in enumerate(bank[:14]):
        day = days[k // 2]
        assert ws.introduce_word(store, wid(entry), day) == "introduced"
        item = wi.build_items(entry, 1)[0]
        n += 1
        assert (
            ws.record_attempt(
                store,
                wi.attempt_for(item, "correct", session=f"sess-{n:04d}-aaaa", day=day, attempt_key=f"key-{n:06d}-aaaa"),
            )
            == "recorded"
        )
    ws.save_store(store)
    out = sess.plan("2030-02-20")
    assert len(out["due"]) == ws.MAX_DUE_ITEMS_PER_SESSION
    assert out["deferred"] == 2
    assert len(out["new"]) == 2


def test_summary_counts_stages_and_flags_words_out_of_fresh_items(bank):
    ids = meet_two(bank)
    word_id = ids[0]
    entry = next(e for e in bank if wid(e) == word_id)
    ctx = sess._load(DAY2)
    store = ws.load_store()
    for n, it in enumerate(sess._build(ctx, word_id, 2)):  # a miss shows the answer: the item is used up
        ws.record_attempt(
            store, wi.attempt_for(it, "wrong", session=SESSION, day=DAY2, attempt_key=f"used-{n:06d}-aaaa")
        )
    ws.save_store(store)
    out = sess.summary(DAY2)
    assert out["started"] == 2 and out["byStage"]["1"] == 2 and out["fluent"] == 0
    assert out["exhausted"] == 1 and out["needsItems"] is True and out["notStarted"] == len(bank) - 2
    plan_out = sess.plan(DAY2)
    assert plan_out["outOfItems"] == 1 and word_id not in {d["wordId"] for d in plan_out["due"]}
    listed = sess.words(DAY2, "exhausted")["words"]
    assert listed == [{"wordId": word_id, "word": entry["word"]}]
    with pytest.raises(sess.BridgeError):
        sess.words(DAY2, "everything")


def test_summary_slipping_lists_recent_misses(bank):
    meet_two(bank)
    d = first_due(sess.plan(DAY2))
    do_answer(DAY2, d["wordId"], d["itemId"], "nope", 20)
    assert sess.summary(DAY2)["slipping"] == 1


# --- Speed and calibration ------------------------------------------------------------------------------------------
def test_calibration_counts_trials_and_needs_three(bank):
    for n, ms in enumerate((420, 380, 400), start=1):
        out = sess.calibrate(DAY1, DEVICE, ms)
        assert out["trials"] == n and out["ready"] == (n >= 3)
    with pytest.raises(sess.BridgeError):
        sess.calibrate(DAY1, "my-laptop", 400)
    with pytest.raises(sess.BridgeError):
        sess.calibrate(DAY1, DEVICE, 0)
    assert list(ws.english_dir().glob("*.tmp")) == []


def test_speed_round_offers_only_stage_four_words_with_fresh_typed_items(bank, monkeypatch):
    ids = meet_two(bank)
    real = ws.evaluate_word

    def stage_four_for_first(word, baselines=None):
        out = real(word, baselines)
        if word is ws.load_store()["words"].get(ids[0]) or word["attempts"] and word["attempts"][0]["wordId"] == ids[0]:
            return {**out, "stage": 4}
        return out

    monkeypatch.setattr(ws, "evaluate_word", stage_four_for_first)
    out = sess.plan(DAY2, DEVICE)
    assert out["speed"]["eligible"] == 1 and [r["wordId"] for r in out["speed"]["ready"]] == [ids[0]]
    assert out["speed"]["calibrationNeeded"] == 3
    entry = next(e for e in bank if wid(e) == ids[0])
    item_id = out["speed"]["ready"][0]["itemId"]
    blob = json.dumps(out)
    assert entry["word"] not in blob
    request = {"cmd": "item", "today": DAY2, "wordId": ids[0], "itemId": item_id}
    assert sess.dispatch({**request, "mode": "speed"})["item"]["itemId"] == item_id
    state = sp.load()
    assert not state["daily"]["wordDue"]
    state["daily"]["wordDue"] = [ws.opaque_id("itemId", str(i)) for i in range(ws.MAX_DUE_ITEMS_PER_SESSION - 2)]
    state["daily"]["round"] = {"order": ["first"], "write": ["second"]}
    with sess._locked():
        sp.save(state)
    assert sess.dispatch(request) == {"error": "cap"}
    assert sess.dispatch({**request, "mode": "speed"})["item"]["itemId"] == item_id
    assert sp.load() == state
    res = do_answer(
        DAY2, ids[0], item_id, entry["word"], 30, mode="speed", latency_ms=700, device=DEVICE, tab_switch=True
    )
    assert res["result"] == "correct"
    rec = ws.load_store()["words"][ids[0]]["attempts"][-1]
    assert rec["kind"] == "speed" and rec["device"] == DEVICE and rec["tabSwitch"] is True
    miss = do_answer(DAY2, ids[0], stage3_item(entry)["itemId"], "nope", 31, mode="speed", device=DEVICE)
    assert miss["result"] == "wrong" and miss["recorded"] == "recorded"
    assert sp.load() == state
    state["daily"]["expires"] = 0
    with sess._locked():
        sp.save(state)
    assert sess.dispatch({**request, "mode": "speed"}) == {"error": "time_box"}


@pytest.mark.parametrize("name", ["vocab.json", "word_stages.json", "hints.json", ".word_stages.lock"])
def test_english_files_refuse_symlinks_even_within_progress(name):
    target = ws.english_dir() / "synthetic.json"
    ws.english_dir().mkdir(parents=True)
    marker = json.dumps({"entries": [], "words": {}, "hints": []})
    target.write_text(marker, encoding="utf-8")
    (ws.english_dir() / name).symlink_to(target)
    with pytest.raises(ValueError):
        if name == "vocab.json":
            vocab_bank.load_bank()
        elif name == "word_stages.json":
            ws.load_store()
        elif name == "hints.json":
            sess._load_hints()
        else:
            with sess._locked():
                pytest.fail("unsafe lock opened")
    assert target.read_text(encoding="utf-8") == marker


def test_english_directory_cannot_redirect_reads_or_new_word_writes(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / sess.USAGE_FILE).write_text('{"version": 1, "checks": {}}', encoding="utf-8")
    ws.english_dir().parent.mkdir()
    ws.english_dir().symlink_to(outside, target_is_directory=True)
    assert sess._load_usage({}) == ({}, "invalid")
    with pytest.raises(ValueError):
        vocab_bank.add_word({"word": "zorbant"}, dry_run=True)
    assert sorted(p.name for p in outside.iterdir()) == [sess.USAGE_FILE]


@pytest.mark.parametrize("name", ["vocab.tmp", "word_stages.json.tmp", "hints.json.tmp"])
def test_english_writes_ignore_old_fixed_temp_names(tmp_path, name):
    target = tmp_path / "outside.txt"
    target.write_text("sentinel", encoding="utf-8")
    ws.english_dir().mkdir(parents=True)
    old_temp = ws.english_dir() / name
    old_temp.symlink_to(target)
    with sess._locked():
        if name == "vocab.tmp":
            write_bank([])
            assert vocab_bank.load_bank()["entries"] == []
        elif name == "word_stages.json.tmp":
            ws.save_store(ws.new_store())
            assert ws.load_store() == ws.new_store()
        else:
            sess._save_hints([])
            assert sess._load_hints() == []
    assert old_temp.is_symlink()
    assert target.read_text(encoding="utf-8") == "sentinel"


# --- CLI ------------------------------------------------------------------------------------------------------------
def run_cli(monkeypatch, capsys, payload):
    monkeypatch.setattr("sys.stdin", io.StringIO(payload if isinstance(payload, str) else json.dumps(payload)))
    code = sess.main([])
    return code, json.loads(capsys.readouterr().out)


def test_cli_round_trip_and_error_codes(bank, monkeypatch, capsys):
    code, out = run_cli(monkeypatch, capsys, {"cmd": "plan", "today": DAY1})
    assert code == 0 and out["state"] == "ok"
    code, out = run_cli(monkeypatch, capsys, "not json")
    assert code == 2 and out == {"error": "bad_request"}
    code, out = run_cli(monkeypatch, capsys, {"cmd": "nope"})
    assert code == 2 and out == {"error": "bad_request"}
    code, out = run_cli(
        monkeypatch, capsys, {"cmd": "item", "today": DAY1, "wordId": ws.opaque_id("wordId", "x"), "stage": 1}
    )
    assert code == 3 and out == {"error": "unknown_word"}


def test_lock_file_stays_inside_the_english_folder(bank):
    meet_two(bank)
    base = ws.english_dir().resolve()
    assert (base / ".word_stages.lock").exists()
    assert all(p.resolve().is_relative_to(base) for p in base.rglob("*"))


# --- Learner-authored usage checks (stage 4) ------------------------------------------------------------------------
def usage_file():
    return ws.english_dir() / "usage_checks.json"


def check(n, answer=0):
    return {
        "prompt": f"Which sentence uses the new word in a natural way? (set {n})",
        "options": [f"She felt it on day {n}.", f"It stood in the box {n}.", f"We ran to {n} and back."],
        "answer": answer,
    }


def write_usage(payload):
    ws.english_dir().mkdir(parents=True, exist_ok=True)
    usage_file().write_text(payload if isinstance(payload, str) else json.dumps(payload))


def stage_four_ids(word_id):
    ctx = sess._load(DAY2)
    return [i["itemId"] for i in sess._build(ctx, word_id, 4)]


def test_stage_four_has_no_items_without_the_usage_file(bank):
    word_id = seed_stage(bank, 0, 3)
    plan = sess.plan(DAY2)
    assert plan["usageChecks"] == "missing"
    assert word_id not in {d["wordId"] for d in plan["due"]}
    assert plan["outOfItems"] == 1
    assert sess.summary(DAY2)["usageChecks"] == {"status": "missing", "words": 0}
    assert stage_four_ids(word_id) == []


@pytest.mark.parametrize("key_kind", ["word", "id"])
def test_authored_usage_checks_give_stage_four_items_and_move_the_word(bank, key_kind):
    word_id = seed_stage(bank, 0, 3)
    key = "Zorbant" if key_kind == "word" else word_id  # a word key ignores case
    write_usage({"version": 1, "checks": {key: [check(1), check(2, 2), check(3, 1)]}})
    plan = sess.plan(DAY2)
    assert plan["usageChecks"] == "ok"
    due = {d["wordId"]: d["itemId"] for d in plan["due"]}
    assert word_id in due
    shown = sess.item(DAY2, word_id, due[word_id])["item"]
    assert shown["type"] == "usage_choice" and shown["stage"] == 4
    blob = json.dumps(shown)
    for name in ("accepted", "alternatives", "lemma", "answer"):
        assert name not in shown
    assert len(shown["options"]) == 3 and blob.count("Which sentence") == 1
    ids = stage_four_ids(word_id)
    assert len(ids) == 3 and len(set(ids)) == 3
    for n, item_id in enumerate(ids):
        found = sess._find_item(sess._load(DAY2), word_id, item_id, None)
        out = do_answer(DAY2, word_id, item_id, sess._expected_text(sess._load(DAY2), found), 60 + n)
        assert out["result"] == "correct"
    assert ws.word_status(ws.load_store(), word_id)["stage"] == 4
    assert ws.load_store()["words"][word_id]["attempts"][-1]["kind"] == "usage"
    # Stage-4 words are eligible for the speed round, but it needs a fresh typed item: with both recall items used it
    # offers nothing yet (more fresh items need the later AI step), so no calibration is asked either.
    speed = sess.plan(DAY2, DEVICE)["speed"]
    assert speed["eligible"] == 1 and speed["ready"] == [] and speed["calibrationNeeded"] == 0


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        [],
        {"version": 2, "checks": {}},
        {"checks": {}},
        {"version": 1, "checks": [], "extra": 1},
        {"version": 1, "checks": {"zorbant": "text"}},
        {"version": 1, "checks": {"zorbant": []}},
        {"version": 1, "checks": {"zorbant": [{"prompt": "p", "options": ["a", "b"], "answer": 0}]}},
        {"version": 1, "checks": {"zorbant": [{"prompt": "p", "options": ["a", "b", "c"], "answer": 3}]}},
        {"version": 1, "checks": {"zorbant": [{"prompt": "p", "options": ["a", "b", "c"], "answer": True}]}},
        {"version": 1, "checks": {"zorbant": [{"prompt": "p", "options": ["a", "b", "c"], "answer": 0, "why": "x"}]}},
        {"version": 1, "checks": {"zorbant": [{"prompt": "p", "options": ["a", "b", 3], "answer": 0}]}},
        {"version": 1, "checks": {"zorbant": [{"prompt": "x" * 400, "options": ["a", "b", "c"], "answer": 0}]}},
        {"version": 1, "checks": {"": [check(1)]}},
    ],
)
def test_a_malformed_usage_file_is_refused_as_a_whole(bank, payload):
    word_id = seed_stage(bank, 0, 3)
    write_usage(payload)
    plan = sess.plan(DAY2)
    assert plan["state"] == "ok" and plan["usageChecks"] == "invalid"
    assert sess.summary(DAY2)["usageChecks"] == {"status": "invalid", "words": 0}
    assert stage_four_ids(word_id) == []


def test_an_oversized_usage_file_is_refused(bank):
    write_usage({"version": 1, "checks": {"zorbant": [check(1)]}, "pad": "x" * (sess.MAX_USAGE_BYTES + 10)})
    assert sess.plan(DAY2)["usageChecks"] == "invalid"


def test_a_usage_file_outside_the_english_folder_is_refused(bank, tmp_path):
    outside = tmp_path / "elsewhere.json"
    outside.write_text(json.dumps({"version": 1, "checks": {"zorbant": [check(1)]}}))
    ws.english_dir().mkdir(parents=True, exist_ok=True)
    usage_file().symlink_to(outside)
    word_id = seed_stage(bank, 0, 3)
    assert sess.plan(DAY2)["usageChecks"] == "invalid"
    assert stage_four_ids(word_id) == []


def test_a_check_that_leaks_the_word_is_skipped_not_fatal(bank):
    word_id = seed_stage(bank, 0, 3)
    leaky = {**check(9), "prompt": "Which sentence uses zorbant in a natural way?"}
    write_usage({"version": 1, "checks": {"zorbant": [leaky, check(1)]}})
    assert sess.plan(DAY2)["usageChecks"] == "ok"
    assert len(stage_four_ids(word_id)) == 1


def test_usage_checks_for_unknown_words_are_ignored(bank):
    write_usage({"version": 1, "checks": {"not-in-the-bank": [check(1)], "w_" + "e" * 16: [check(2)]}})
    out = sess.summary(DAY2)
    assert out["usageChecks"] == {"status": "ok", "words": 0}
