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


def choose(card, choice="confirm", **params):
    assert card["kind"] == "confirm"
    assert ask("confirm", itemId=card["itemId"], choice=choice, **params) == {"kind": "confirmed"}
    return ask("next", **params)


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


def test_confirmation_freshness_and_stage_isolation():
    sample = entry("basket", "Yesterday, I carried the basket.", useFor="Holding loose apples on a walk")
    duplicate = entry("carry", "yesterday, i carried the basket!", "duplicate")
    vb.save_bank({"entries": [sample]})
    wid = ws.opaque_word_id(sample["id"])
    before = ws.evaluate_word({})
    assert wi.T_CLOZE_SENTENCE in {i["type"] for i in wi.build_items(sample, 3)}
    pool = [entry(w, "", w) for w in ("spoon", "window", "hammer")]
    assert wi.T_PICK_WORD_SENTENCE in {i["type"] for i in wi.build_items(sample, 2, pool=pool)}
    card = choose(ask("start"))
    item = sb.chunk_item(sample)
    assert set(card) == {"kind", "itemId", "chunks"}
    assert card["kind"] == "order" and card["itemId"] != item.item_id
    assert sorted(card["chunks"]) == sorted(item.order)
    assert ask("next") == card
    with pytest.raises(words.BridgeError, match="bad_request"):
        ask("order", itemId=card["itemId"], order=[0] * len(card["chunks"]))
    order = permutation(card, item)
    assert ask("order", itemId=card["itemId"], order=order) == {
        "kind": "ordered",
        "matched": True,
        "sentence": sample["sentence"],
    }
    with pytest.raises(words.BridgeError, match="stale_item"):
        ask("order", itemId=card["itemId"], order=order)
    vb.save_bank({"entries": [sample, duplicate, *pool]})
    assert sp.sentence_id(sample["sentence"]) in sp.seen_sentences()
    assert sp.sentence_id(duplicate["sentence"]) in sp.seen_sentences()
    ctx = words._load(DAY)
    for e in (sample, duplicate):
        key = ws.opaque_word_id(e["id"])
        assert wi.T_CLOZE_SENTENCE not in {i["type"] for i in words._build(ctx, key, 3)}
        assert wi.T_PICK_WORD_SENTENCE not in {i["type"] for i in words._build(ctx, key, 2)}
    report = wi.gap_report([{**sample, "useFor": ""}, *pool], seen_sentences=sp.seen_sentences())
    assert "sentence_seen" in report["words"][wid]["reasons"]["2"]
    card = ask("next")
    assert card["kind"] == "write"
    submitted = "SYNTHETIC TRANSIENT DRAFT FOR PRIVACY"
    assert ask("write", itemId=card["itemId"], text=submitted)["kind"] == "written"
    with pytest.raises(words.BridgeError, match="stale_item"):
        ask("write", itemId=card["itemId"], text=submitted)
    assert ws.evaluate_word(ws.load_store()["words"].get(wid, {})) == before
    assert not ws.store_path().exists()
    records = sp.store_path().read_text()
    assert all(value not in records for value in (sample["sentence"], submitted))
    assert set(sp.load()["writing"][0]) == {"day", "session", "itemId", "checks"}


def test_skip_is_global_and_does_not_show_or_use_the_sentence_again():
    sample = entry("basket", "I carried the basket outside.")
    vb.save_bank({"entries": [sample]})
    card = choose(ask("start"), "skip")
    assert card["kind"] == "write"
    assert ask("write", itemId=card["itemId"], text=sample["sentence"])["checks"]["ownSentence"]
    assert sp.load()["choices"] == {sp.sentence_id(sample["sentence"]): "skip"}
    assert not sp.seen_sentences()
    dupe = entry("outside", "I carried the basket outside!", "another-entry", useFor=sample["sentence"])
    vb.save_bank({"entries": [sample, dupe]})
    card = ask("start", session="another-session")
    assert card["kind"] == "write" and not card["scene"] and "sentence" not in card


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
    assert ws.load_store() == original
    assert ws.evaluate_word(ws.load_store()["words"][wid]) == before


def test_word_started_after_order_is_served_cannot_be_checked():
    sample = entry("basket", "I carried the basket outside.")
    vb.save_bank({"entries": [sample]})
    card = choose(ask("start"))
    words.meet(DAY, ws.opaque_word_id(sample["id"]), "words-session", "meet-attempt-123")
    with pytest.raises(words.BridgeError, match="stale_item"):
        ask("order", itemId=card["itemId"], order=list(range(len(card["chunks"]))))
    assert ask("next")["kind"] == "write"


def test_independent_review_dates_and_no_same_day_retry():
    vb.save_bank({"entries": [entry("basket", "I carried the basket outside.")]})
    card = choose(ask("start"))
    assert ask("order", itemId=card["itemId"], order=list(range(len(card["chunks"]))))["matched"] is False
    assert ask("start", session="same-day-other")["kind"] == "write"
    due = (date.fromisoformat(DAY) + timedelta(days=sb.REVIEW_GAPS[0])).isoformat()
    card = ask("start", session="next-day-session", today=due)
    assert card["kind"] == "order"
    ask("order", session="next-day-session", today=due, itemId=card["itemId"], order=list(range(len(card["chunks"]))))
    [review] = sp.load()["review"].values()
    assert review["due"] == (date.fromisoformat(due) + timedelta(days=sb.REVIEW_GAPS[1])).isoformat()


@pytest.mark.parametrize("word_due", [0, ws.MAX_DUE_ITEMS_PER_SESSION - 1, ws.MAX_DUE_ITEMS_PER_SESSION])
def test_session_caps_including_my_words(word_due):
    entries = [
        entry(word, f"We carried a {word} all day.", str(i))
        for i, word in enumerate(("basket", "bottle", "camera", "guitar", "hammer", "ladder", "pillow"))
    ]
    vb.save_bank({"entries": entries})
    budget = ws.MAX_DUE_ITEMS_PER_SESSION - word_due
    card = ask("start", wordDue=word_due)
    ordered = written = 0
    while card["kind"] != "done":
        if card["kind"] == "confirm":
            card = choose(card)
        if card["kind"] == "order":
            ordered += 1
            ask("order", itemId=card["itemId"], order=list(range(len(card["chunks"]))))
        elif card["kind"] == "write":
            written += 1
            ask("write", itemId=card["itemId"], text="I wrote a short sentence.")
        else:
            pytest.fail("unexpected card")
        card = ask("next")
    assert ordered == min(sb.MAX_S1_PER_SESSION, budget)
    assert written == min(sb.MAX_S2_PER_SESSION, budget - ordered)


def test_shared_deadline_survives_reload():
    vb.save_bank({"entries": [entry("basket", "I carried the basket outside.")]})
    assert ask("start", startedAt=NOW - ss.SESSION_MS + 1)["kind"] == "confirm"
    assert ask("start", now=NOW + 1) == {"kind": "done", "reason": "time"}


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
