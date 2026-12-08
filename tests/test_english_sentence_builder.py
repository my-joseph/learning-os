import json
import subprocess
import sys
from datetime import date, timedelta

import pytest

from english_engine import sentence_builder as sb
from english_engine import sentence_progress as sp
from english_engine import sentence_session as ss
from english_engine import vocab_bank as vb
from english_engine import word_items as wi
from english_engine import word_session as words
from english_engine import word_stages as ws

DAY = "2030-01-01"
NOW = 2_000_000
SESSION = "sentence-test-session"


def entry(word, sentence, key="sample", **extra):
    return {"id": key, "word": word, "sentence": sentence, "useFor": "", "pos": [], "flags": [], **extra}


def ask(cmd, session=SESSION, today=DAY, now=NOW, **fields):
    return ss.dispatch({"cmd": cmd, "session": session, "today": today, **fields}, now=now)


def next_day(day=DAY, offset=1):
    return (date.fromisoformat(day) + timedelta(days=offset)).isoformat()


def choose(card, choice="confirm", **params):
    assert card["kind"] == "confirm"
    assert ask("confirm", itemId=card["itemId"], choice=choice, **params) == {"kind": "confirmed"}
    return ask("next", **params)


def confirm_round(card, choice="confirm", **params):
    """Advance through write items in round 1 and confirm/skip end-of-round confirm cards."""
    confirmed = []
    while card["kind"] != "done":
        if card["kind"] == "write":
            ask("write", itemId=card["itemId"], text="I wrote a short clear sentence.", **params)
            card = ask("next", **params)
        elif card["kind"] == "confirm":
            confirmed.append(card["sentence"])
            card = choose(card, choice=choice, **params)
        else:
            pytest.fail(f"unexpected card during confirmation round: {card}")
    return confirmed


def permutation(card, item):
    remaining = list(enumerate(card["chunks"]))
    result = []
    for text in item.order:
        index = next(i for i, (_, label) in enumerate(remaining) if label == text)
        result.append(remaining.pop(index)[0])
    return result


@pytest.mark.parametrize(
    ("target", "sentence", "expected"),
    [
        ("cat", "The cat saw the cat.", None),
        ("saw", "The cat saw the cat.", "saw"),
        ("look up", "I look up new words every day.", "look up"),
        ("bright", "Bright stars lit the garden path.", "bright"),
        ("well-known", "“I’m a well-known writer today!”", "well-known"),
        ("I'm", "“I’m a quiet writer today!”", "I’m"),
        ("writer", '"I\'m a part-time writer now."', "part-time"),
    ],
)
def test_chunk_boundaries_and_distinct_shuffle(target, sentence, expected):
    item = sb.chunk_item(entry(target, sentence))
    if expected is None:
        assert item is None
        return
    assert item is not None
    assert sb.MIN_CHUNKS <= len(item.order) <= sb.MAX_CHUNKS
    assert any(expected in label for label in item.order)
    assert all(not label.rstrip('"”').endswith((".", "!", "?")) for label in item.order)
    if target == "look up":
        assert "look up" in item.order and "look" not in item.order and "up" not in item.order
    if target == "bright":
        assert item.order[0] == "bright"
        assert "Bright" not in item.shuffled(DAY)
    for offset in range(30):
        day = (date.fromisoformat(DAY) + timedelta(days=offset)).isoformat()
        shown = item.shuffled(day)
        assert sorted(shown) == sorted(item.order)
        assert not item.accepts(tuple(shown))
        assert shown == item.shuffled(day)


@pytest.mark.parametrize(
    ("target", "sentence"),
    [
        ("walk", "We walk home."),
        ("look up", "I look up new words."),
        ("cat", "The cat has ลูก cats here."),
        ("cat", "We heard a cat และ left."),
        ("cat", "We saw a cat " + "a" * wi.MAX_TEXT),
        ("cat", "My category has four titles."),
        ("known", "I am a well-known baker."),
    ],
)
def test_ineligible_chunks(target, sentence):
    assert sb.chunk_item(entry(target, sentence)) is None


def test_closed_alternatives_and_comma():
    for sentence in ("Yesterday, I carried the basket.", "I carried the basket yesterday."):
        item = sb.chunk_item(entry("basket", sentence))
        assert item is not None
        assert item.alternative is not None
        assert item.accepts(item.alternative)
        assert not any("," in chunk for chunk in item.order)
        assert not item.accepts(tuple(reversed(item.order)))
    place = sb.chunk_item(entry("bread", "At home, I bake bread every week."))
    assert place.alternative is not None
    subject = sb.chunk_item(entry("day", "Today is a beautiful day."))
    assert subject.alternative is None
    punctuated = sb.chunk_item(entry("basket", "I carried the basket, yesterday."))
    assert punctuated.alternative is None


def test_writing_limited_checks():
    assert sb.NEAR_COPY_THRESHOLD == 0.75
    reference = "We carry fresh fruit home."
    # Three of the original four adjacent pairs remain, even with extra words.
    at_threshold = "We carry fresh fruit upstairs after school."
    assert not sb.check_writing(at_threshold, "carry", reference)["ownSentence"]
    assert sb.check_writing("We carry green apples home.", "carry", reference)["ownSentence"]
    assert not sb.check_writing(reference + " We left later too.", "carry", reference)["ownSentence"]
    assert not sb.check_writing("Cat um er hmm.", "cat", "")["wordCount"]
    assert not sb.check_writing("Cats sleep sleep sleep.", "cat", "")["wordCount"]
    assert not sb.check_writing("Cats um cats um cats um cats.", "cat", "")["wordCount"]
    assert not sb.check_writing("Cats x y z.", "cat", "")["wordCount"]
    assert sb.check_writing("Cats chase cats today.", "cat", "")["wordCount"]
    for text in ["A category can have labels.", "We have a copycat here.", "The cat-like figure is blue."]:
        assert not sb.check_writing(text, "cat", "")["containsWord"]
    assert sb.check_writing("The cats sat outside.", "cat", "")["containsWord"]
    assert sb.check_writing("We took off early today.", "take off", "")["containsWord"]
    assert not sb.check_writing("We took, off we went.", "take off", "")["containsWord"]
    assert sb.check_writing("My well-known cousin takes photos.", "well-known", "")["containsWord"]
    for text in ["วันนี้ฉันกินข้าวแล้ว", "The cat sat ตรงนี้.", "The cat sat здесь."]:
        assert not sb.check_writing(text, "cat", "")["english"]
    assert not sb.check_writing(" ".join(["these are basic words"] * 6), "word", "")["wordCount"]


def test_confirmation_batch_then_next_day_order_and_stage_isolation():
    sample = entry("basket", "Yesterday, I carried the basket.", useFor="Holding loose apples on a walk")
    duplicate = entry("carry", "yesterday, i carried the basket!", "duplicate")
    vb.save_bank({"entries": [sample]})
    wid = ws.opaque_word_id(sample["id"])
    before = ws.evaluate_word({})
    assert wi.T_CLOZE_SENTENCE in {i["type"] for i in wi.build_items(sample, 3)}
    pool = [entry(w, "", w) for w in ("spoon", "window", "hammer")]
    assert wi.T_PICK_WORD_SENTENCE in {i["type"] for i in wi.build_items(sample, 2, pool=pool)}

    # Round 1 (DAY): unconfirmed sentence is NOT served for ordering; writing comes first, then end-of-round confirm.
    card = ask("start")
    assert card["kind"] == "write"
    submitted = "SYNTHETIC TRANSIENT DRAFT FOR PRIVACY"
    assert ask("write", itemId=card["itemId"], text=submitted)["kind"] == "written"
    with pytest.raises(words.BridgeError, match="stale_item"):
        ask("write", itemId=card["itemId"], text=submitted)

    confirm_card = ask("next")
    assert confirm_card["kind"] == "confirm"
    assert confirm_card["sentence"] == sample["sentence"]
    # Probe: confirm -> order same-round / same-day path is impossible.
    item = sb.chunk_item(sample)
    round_state = sp.load()["daily"]["round"]
    forged_order_id = ss._item_token(item, round_state, "order")
    with pytest.raises(words.BridgeError, match="stale_item"):
        ask("order", itemId=forged_order_id, order=list(range(len(item.order))))
    assert ask("confirm", itemId=confirm_card["itemId"], choice="confirm") == {"kind": "confirmed"}
    with pytest.raises(words.BridgeError, match="stale_item"):
        ask("order", itemId=forged_order_id, order=list(range(len(item.order))))
    assert ask("next") == {"kind": "done", "reason": "finished"}
    assert ask("start", session="same-day-reopen") == {"kind": "done", "reason": "finished"}
    assert not sp.excluded_sentences()[0]
    assert set(sp.load()["writing"][0]) == {"day", "itemId", "checks"}

    # Round 2 (next local day): previously confirmed sentence is now served for ordering.
    day2 = next_day(DAY, 1)
    card = ask("start", today=day2, session="day2-session")
    assert set(card) == {"kind", "itemId", "chunks"}
    assert card["kind"] == "order" and card["itemId"] != item.item_id
    assert sorted(card["chunks"]) == sorted(item.order)
    assert ask("next", today=day2, session="day2-session") == card
    with pytest.raises(words.BridgeError, match="bad_request"):
        ask("order", today=day2, session="day2-session", itemId=card["itemId"], order=[0] * len(card["chunks"]))
    order = permutation(card, item)
    assert ask("order", today=day2, session="day2-session", itemId=card["itemId"], order=order) == {
        "kind": "ordered",
        "matched": True,
        "sentence": sample["sentence"],
    }
    with pytest.raises(words.BridgeError, match="stale_item"):
        ask("order", today=day2, session="day2-session", itemId=card["itemId"], order=order)

    vb.save_bank({"entries": [sample, duplicate, *pool]})
    seen, skipped = sp.excluded_sentences()
    assert sp.sentence_id(sample["sentence"]) in seen
    assert sp.sentence_id(duplicate["sentence"]) in seen
    assert not skipped
    ctx = words._load(day2)
    for e in (sample, duplicate):
        key = ws.opaque_word_id(e["id"])
        assert wi.T_CLOZE_SENTENCE not in {i["type"] for i in words._build(ctx, key, 3)}
        assert wi.T_PICK_WORD_SENTENCE not in {i["type"] for i in words._build(ctx, key, 2)}
    report = wi.gap_report([{**sample, "useFor": ""}, *pool], seen_sentences=seen, skipped_sentences=skipped)
    assert "sentence_seen" in report["words"][wid]["reasons"]["2"]
    assert "sentence_seen" in report["words"][wid]["reasons"]["3"]
    assert ws.evaluate_word(ws.load_store()["words"].get(wid, {})) == before
    assert not ws.store_path().exists()
    records = sp.store_path().read_text()
    assert all(value not in records for value in (sample["sentence"], submitted))


def test_confirm_batch_cap_and_same_round_order_impossible():
    entries = [
        entry(word, f"We carried a {word} all day.", str(i))
        for i, word in enumerate(("basket", "bottle", "camera", "guitar", "hammer", "ladder", "pillow"))
    ]
    vb.save_bank({"entries": entries})
    card = ask("start")
    confirmed = confirm_round(card)
    assert len(confirmed) == sb.MAX_CONFIRM_PER_ROUND
    assert ss.dispatch({"cmd": "plan"})["caps"]["maxConfirm"] == sb.MAX_CONFIRM_PER_ROUND
    # Re-opening the same day does not allow ordering any of the confirmed sentences.
    assert ask("start", session="same-day-again") == {"kind": "done", "reason": "finished"}
    day2 = next_day(DAY, 1)
    day2_card = ask("start", today=day2, session="day2-session")
    assert day2_card["kind"] == "order"


def test_skip_is_honoured_everywhere_including_my_words_and_gap_report(monkeypatch, capsys):
    sample = entry("basket", "I carried the basket outside.", useFor="A woven container for carrying goods")
    pool = [entry(w, "", w, useFor=f"Use for {w} today") for w in ("spoon", "window", "hammer")]
    vb.save_bank({"entries": [sample, *pool]})
    wid = ws.opaque_word_id(sample["id"])
    confirm_round(ask("start"), choice="skip")
    seen, skipped = sp.excluded_sentences()
    assert sp.sentence_id(sample["sentence"]) in skipped
    assert not seen
    assert sp.load()["choices"] == {sp.sentence_id(sample["sentence"]): {"choice": "skip", "day": DAY}}

    dupe = entry("outside", "I carried the basket outside!", "another-entry", useFor=sample["sentence"])
    vb.save_bank({"entries": [sample, dupe, *pool]})
    day2 = next_day(DAY, 1)
    card = ask("start", today=day2, session="another-session")
    seen_words = []
    while card["kind"] != "done":
        assert card["kind"] == "write" and not card["scene"] and "sentence" not in card
        seen_words.append(card["word"])
        assert ask("write", today=day2, session="another-session", itemId=card["itemId"], text=sample["sentence"])[
            "checks"
        ]["ownSentence"]
        card = ask("next", today=day2, session="another-session")
    assert len(seen_words) == sb.MAX_S2_PER_DAY

    # Skipped sentences stop stage 2 pick_word_for_sentence, stage 3 cloze_sentence, and stage 1 meet card in My words.
    monkeypatch.setattr(words.time, "time_ns", lambda: NOW * 1_000_000)
    ctx = words._load(day2)
    for e in (sample, dupe):
        key = ws.opaque_word_id(e["id"])
        assert wi.T_PICK_WORD_SENTENCE not in {i["type"] for i in words._build(ctx, key, 2)}
        assert wi.T_CLOZE_SENTENCE not in {i["type"] for i in words._build(ctx, key, 3)}
    meet_card = words.item(day2, wid, stage=1)["card"]
    assert meet_card["sentence"] == ""

    report = wi.gap_report([{**sample, "useFor": ""}, *pool], seen_sentences=seen, skipped_sentences=skipped)
    assert "sentence_skipped" in report["words"][wid]["reasons"]["2"]
    assert "sentence_skipped" in report["words"][wid]["reasons"]["3"]
    assert "sentence_seen" not in report["words"][wid]["reasons"]["2"]
    assert wi.main(["gap"]) == 0
    cli_report = json.loads(capsys.readouterr().out)
    assert "sentence_skipped" in cli_report["words"][wid]["reasons"]["2"]


def test_draft_words_are_not_served_by_sentence_builder_or_the_gap_report(capsys):
    sample = entry("basket", "I carried the basket outside.", useFor="A woven container for carrying goods")
    vb.save_bank({"entries": [{**sample, "status": "Draft"}]})
    assert ask("start") == {"kind": "done", "reason": "no_words"}
    vb.save_bank({"entries": [{**sample, "status": "New word"}]})  # finished in Notion and synced
    assert ask("start", today=next_day(), session="after-sync")["kind"] == "write"
    vb.save_bank({"entries": [{**sample, "status": "Draft"}]})
    assert wi.main(["gap"]) == 0
    assert json.loads(capsys.readouterr().out)["words"] == {}


def test_started_word_is_ineligible_even_if_it_has_no_attempts():
    sample = entry("basket", "I carried the basket outside.")
    vb.save_bank({"entries": [sample]})
    original = ws.new_store()
    wid = ws.opaque_word_id(sample["id"])
    ws.introduce_word(original, wid, DAY)
    ws.save_store(original)
    before = ws.evaluate_word(original["words"][wid])
    card = ask("start")
    assert card["kind"] == "write"
    ask("write", itemId=card["itemId"], text="We had baskets near the doors.")
    assert ask("next") == {"kind": "done", "reason": "finished"}
    assert ws.load_store() == original
    assert ws.evaluate_word(ws.load_store()["words"][wid]) == before


def test_word_started_after_order_is_served_cannot_be_checked():
    sample = entry("basket", "I carried the basket outside.")
    vb.save_bank({"entries": [sample]})
    confirm_round(ask("start", now=None))
    day2 = next_day(DAY, 1)
    card = ask("start", today=day2, session="day2-session", now=None)
    assert card["kind"] == "order"
    words.meet(day2, ws.opaque_word_id(sample["id"]), "words-session", "meet-attempt-123")
    with pytest.raises(words.BridgeError, match="stale_item"):
        ask(
            "order",
            today=day2,
            session="day2-session",
            itemId=card["itemId"],
            order=list(range(len(card["chunks"]))),
            now=None,
        )
    assert ask("next", today=day2, session="day2-session", now=None)["kind"] == "write"


def test_independent_review_dates_and_no_same_day_retry():
    vb.save_bank({"entries": [entry("basket", "I carried the basket outside.")]})
    confirm_round(ask("start"))
    day2 = next_day(DAY, 1)
    card = ask("start", today=day2, session="day2-session")
    assert card["kind"] == "order"
    assert (
        ask("order", today=day2, session="day2-session", itemId=card["itemId"], order=list(range(len(card["chunks"]))))[
            "matched"
        ]
        is False
    )
    assert ask("start", today=day2, session="same-day-other")["kind"] == "write"
    due = next_day(day2, sb.REVIEW_GAPS[0])
    card = ask("start", session="next-day-session", today=due)
    assert card["kind"] == "order"
    ask("order", session="next-day-session", today=due, itemId=card["itemId"], order=list(range(len(card["chunks"]))))
    [review] = sp.load()["review"].values()
    assert review["due"] == next_day(due, sb.REVIEW_GAPS[1])


@pytest.mark.parametrize("word_due_count", [0, ws.MAX_DUE_ITEMS_PER_SESSION - 1, ws.MAX_DUE_ITEMS_PER_SESSION])
def test_daily_caps_shared_with_my_words_and_repeated_opens_continue_same_budget(word_due_count):
    entries = [
        entry(word, f"We carried a {word} all day.", str(i))
        for i, word in enumerate(("basket", "bottle", "camera", "guitar", "hammer", "ladder", "pillow"))
    ]
    vb.save_bank({"entries": entries})
    # Confirm first 5 on DAY, then remaining 2 on DAY2 so all 7 are confirmed by DAY3.
    confirm_round(ask("start", today=DAY))
    day2 = next_day(DAY, 1)
    card = ask("start", today=day2)
    while card["kind"] != "done":
        if card["kind"] == "order":
            ask("order", today=day2, itemId=card["itemId"], order=list(range(len(card["chunks"]))))
        elif card["kind"] == "write":
            ask("write", today=day2, itemId=card["itemId"], text="I wrote a short sentence.")
        elif card["kind"] == "confirm":
            card = choose(card, today=day2)
            continue
        card = ask("next", today=day2)

    day3 = next_day(DAY, 2)
    state = sp.load()
    day_state = sp.practice_day(state, day3, NOW, start=True)
    day_state["wordDue"] = [ws.opaque_id("itemId", f"due-{i}") for i in range(word_due_count)]
    sp.save(state)

    budget = ws.MAX_DUE_ITEMS_PER_SESSION - word_due_count
    card = ask("start", today=day3, session="open-1")
    ordered = written = 0
    while card["kind"] != "done":
        if card["kind"] == "order":
            ordered += 1
            # Re-opening mid-round continues from the same budget and caps.
            if ordered == 2:
                resumed = ask("start", today=day3, session="open-mid-round")
                assert resumed == card
            ask("order", today=day3, session="open-1", itemId=card["itemId"], order=list(range(len(card["chunks"]))))
        elif card["kind"] == "write":
            written += 1
            ask("write", today=day3, session="open-1", itemId=card["itemId"], text="I wrote a short sentence.")
        else:
            pytest.fail(f"unexpected card: {card}")
        card = ask("next", today=day3, session="open-1")
    assert ordered == min(sb.MAX_S1_PER_DAY, budget)
    assert written == min(sb.MAX_S2_PER_DAY, budget - ordered)
    # Repeated page open on the same day never resets the 5+2 caps (no 5+5+2).
    assert ask("start", today=day3, session="open-again") == {"kind": "done", "reason": "finished"}


def test_shared_time_box_with_my_words_and_writing_pruned_by_day(monkeypatch):
    entries = [
        entry(word, f"We carried a {word} all day.", str(i), useFor=f"Using a {word} outside")
        for i, word in enumerate(("basket", "bottle", "camera", "guitar"))
    ]
    vb.save_bank({"entries": entries})
    # Day 1: Sentence Builder starts the 10-minute box and writes up to 2 writing records.
    card = ask("start", today=DAY, now=NOW)
    assert card["kind"] == "write"
    ask("write", today=DAY, now=NOW, itemId=card["itemId"], text="I wrote one sentence today.")
    assert len(sp.load()["writing"]) == 1
    assert sp.load()["writing"][0]["day"] == DAY

    # My words sees the SAME daily deadline and rejects once expired.
    monkeypatch.setattr(words.time, "time_ns", lambda: (NOW + sp.PRACTICE_MS - 500) * 1_000_000)
    assert words.dispatch({"cmd": "start", "today": DAY}) == {"remainingMs": 500}
    monkeypatch.setattr(words.time, "time_ns", lambda: (NOW + sp.PRACTICE_MS) * 1_000_000)
    assert words.dispatch({"cmd": "start", "today": DAY}) == {"error": "time_box"}
    assert ask("start", today=DAY, now=NOW + sp.PRACTICE_MS, session="reopen-expired") == {
        "kind": "done",
        "reason": "time",
    }

    # Day 2: starting a new day prunes Day 1 writing records so state["writing"] does not grow without limit.
    day2 = next_day(DAY, 1)
    card = ask("start", today=day2, now=NOW + sp.PRACTICE_MS + 1_000)
    assert all(record["day"] == day2 for record in sp.load()["writing"])
    assert len(sp.load()["writing"]) == 0
    assert card["kind"] == "write"
    ask("write", today=day2, now=NOW + sp.PRACTICE_MS + 2_000, itemId=card["itemId"], text="Another day new sentence.")
    assert len(sp.load()["writing"]) == 1
    assert sp.load()["writing"][0]["day"] == day2


def test_private_fields_are_not_accessed(monkeypatch):
    class PrivateFields(dict):
        def get(self, key, default=None):
            assert key not in {"originalLine", "metIn"}
            return super().get(key, default)

        def __getitem__(self, key):
            assert key not in {"originalLine", "metIn"}
            return super().__getitem__(key)

    sample = entry("basket", "I carried the basket outside.", metIn="PRIVATE", originalLine="PRIVATE")
    vb.save_bank({"entries": [sample]})
    monkeypatch.setattr(ss.json, "loads", lambda _: {"entries": [PrivateFields(sample)]})
    [projected] = ss._entries().values()
    assert set(projected) == {"id", "word", "sentence", "useFor"}


def test_sentence_store_cannot_resolve_to_word_stages():
    ws.save_store(ws.new_store())
    sp.store_path().symlink_to(ws.store_path())
    with pytest.raises(ValueError, match="symlink"):
        ask("start")
    assert ws.load_store() == ws.new_store()


def test_cli_errors_and_writing_never_echo_private_text():
    private = "SYNTHETIC PRIVATE ERROR MARKER"
    vb.save_bank({"entries": [entry("basket", "", metIn=private, originalLine=private)]})
    card = ask("start", today=date.today().isoformat(), now=None)
    command = [sys.executable, "-m", "english_engine.sentence_session"]
    for request, expected in [
        ({"cmd": "write", "itemId": card["itemId"], "text": private}, {"kind"}),
        ({"cmd": "write", "itemId": card["itemId"], "text": private}, {"error"}),
        ({"cmd": private}, {"error"}),
    ]:
        result = subprocess.run(
            command, input=json.dumps({**request, "session": SESSION}), capture_output=True, text=True, check=False
        )
        assert not result.stderr
        assert set(json.loads(result.stdout)) >= expected
        assert private not in result.stdout
    assert private not in sp.store_path().read_text()
