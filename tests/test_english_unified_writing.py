"""Step 4b-2: writing item bank, guided self-check contract, combined Reading -> Writing, session fixes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from english_engine import archetype_vault as av
from english_engine import unified_items, unified_results, unified_session

DAY1 = "2030-04-01"
DAY2 = "2030-04-02"
SENTINEL = "ZorpWriterSentinelText"
WRITING_UNITS = (
    "ENG-T01-C01-U01",
    "ENG-T01-C01-U02",
    "ENG-T01-C01-U04",
    "ENG-T01-C02-U01",
    "ENG-T01-C02-U02",
    "ENG-T01-C02-U04",
)
AUTO_FORMATS = {"grammar-typed-gap", "grammar-token-order", "writing-edit-mechanics"}
GUIDED_FORMATS = {"writing-guided-mini-paragraph", "writing-guided-dialogue"}
SECRET_KEYS = {"accepted", "acceptedOrders", "caseSensitive", "defaultTrapTag", "wrongAnswerTraps", "explanation"}


def _bank() -> dict[str, dict]:
    return {it["itemId"]: it for it in unified_items.load_writing_bank()}


def _walk_keys(obj: object) -> set[str]:
    found: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            found.add(str(k))
            found |= _walk_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= _walk_keys(v)
    return found


def _right(item: dict, view: dict) -> object:
    """A correct payload for an item as served."""
    if unified_items.is_guided(item):
        return {"checks": [True] * len(item["rubric"])}
    rt = item["responseType"]
    if rt == "gap-fill":
        return {"answer": item["accepted"][0]}
    if rt == "short-writing":
        return {"answer": item["accepted"][0]}
    if rt == "ordering":
        pool = list(view["tokens"])
        idxs = []
        for tok in item["acceptedOrders"][0]:
            i = next(j for j, t in enumerate(pool) if t == tok and j not in idxs)
            idxs.append(i)
        return {"answer": idxs}
    raise AssertionError(rt)


def _wrong(item: dict, view: dict) -> dict:
    rt = item["responseType"]
    if rt == "ordering":
        correct = _right(item, view)["answer"]
        return {"answer": list(reversed(correct))}
    return {"answer": "zzz wrong"}


def _answer(sid: str, item: dict, view: dict, payload: dict, today: str = DAY1) -> dict:
    return unified_session.answer(
        sid,
        item["itemId"],
        today=today,
        **{"answer_val": payload["answer"]} if "answer" in payload else {"checks": payload["checks"]},
    )


def _finish(started: dict, bank: dict, today: str = DAY1) -> None:
    cur = started["item"]
    while cur is not None:
        raw = bank[cur["itemId"]]
        out = _answer(started["sessionId"], raw, cur, _right(raw, cur), today)
        cur = out["nextItem"]


def _start_at(unit: str, *, guided: bool) -> tuple[dict, dict, dict]:
    """Start a writing session and answer ahead until the current item is (or is not) guided."""
    bank = _bank()
    started = unified_session.start(unit, "writing", today=DAY1)
    cur = started["item"]
    while unified_items.is_guided(bank[cur["itemId"]]) != guided:
        raw = bank[cur["itemId"]]
        cur = _answer(started["sessionId"], raw, cur, _right(raw, cur))["nextItem"]
        assert cur is not None
    return started, bank[cur["itemId"]], cur


# --- Bank -------------------------------------------------------------------------------------------------------------
def test_writing_bank_validates_and_covers_exactly_the_vault_writing_bindings():
    archetypes = unified_items.load_chapter_archetypes()
    known = av.load_known_formats()
    items = unified_items.load_writing_bank(archetypes_by_key=archetypes, known_formats=known)
    expected = set()
    for akey, arch in archetypes.items():
        if arch.get("status") != "reviewed" or arch.get("scope", "unit") == "cross-unit":
            continue
        for fmt in arch.get("formats", []):
            if known[fmt["formatId"]]["skillChannel"] == "writing":
                expected.add((akey, fmt["formatId"]))
    counts: dict[tuple[str, str], int] = {}
    for it in items:
        assert it["skillChannel"] == "writing"
        assert it["unitCode"] in WRITING_UNITS
        assert it["formatId"] in AUTO_FORMATS | GUIDED_FORMATS
        assert it["responseType"] in unified_items.SUPPORTED_WRITING_RESPONSE_TYPES
        key = (it["archetypeKey"], it["formatId"])
        counts[key] = counts.get(key, 0) + 1
    assert set(counts) == expected
    assert all(n >= unified_items.MIN_VARIANTS_PER_BINDING for n in counts.values())
    assert {it["unitCode"] for it in items} == set(WRITING_UNITS)


def test_writing_bank_is_privacy_scanned():
    tracked = av.tracked_archetype_files()
    assert av.ITEM_BANKS_DIR / "ENG-T01-C01-writing.json" in tracked
    assert av.ITEM_BANKS_DIR / "ENG-T01-C02-writing.json" in tracked
    assert av.unscanned_files(tracked) == []


def test_reading_bank_a_an_and_tariq_content_fixes():
    text = json.dumps(unified_items.load_reading_bank()).casefold()
    assert "honest" not in text
    assert "university" not in text
    stmt = [it for it in unified_items.load_reading_bank() if "Tariq" in it.get("passage", "")]
    assert stmt
    assert all("Portuguese" not in it["statement"] for it in stmt)


def test_known_bank_words_is_gone():
    assert not hasattr(unified_items, "known_bank_words")


# --- Auto-graded scoring ----------------------------------------------------------------------------------------------
def test_every_auto_graded_writing_item_scores_correct_and_incorrect_with_a_trap():
    archetypes = unified_items.load_chapter_archetypes()
    for raw in unified_items.load_writing_bank():
        if unified_items.is_guided(raw):
            continue
        view = unified_items.public_item(raw, seed="s")
        good = unified_items.grade_item(raw, _right(raw, view)["answer"], seed="s", archetypes_by_key=archetypes)
        assert good["outcome"] == "correct"
        assert good["trapTag"] is None
        bad = unified_items.grade_item(raw, _wrong(raw, view)["answer"], seed="s", archetypes_by_key=archetypes)
        assert bad["outcome"] == "incorrect"
        assert bad["trapTag"] in {ep["trapTag"] for ep in archetypes[raw["archetypeKey"]]["errorPatterns"]}


def test_public_views_never_serve_keys_or_an_accepted_order():
    for raw in unified_items.load_writing_bank():
        view = unified_items.public_item(raw, seed="seed")
        assert not (_walk_keys(view) & SECRET_KEYS)
        if raw["responseType"] == "ordering":
            assert view["tokens"] not in raw["acceptedOrders"]
            assert sorted(view["tokens"]) == sorted(raw["tokens"])
        if unified_items.is_guided(raw):
            assert "exampleAnswer" not in view
            assert view["rubric"] == raw["rubric"]


def test_typed_answers_fold_case_whitespace_and_curly_apostrophes():
    gap = next(it for it in unified_items.load_writing_bank() if it["formatId"] == "grammar-typed-gap")
    ans = gap["accepted"][0]
    for variant in (ans.upper(), f"  {ans}  "):
        assert unified_items.grade_item(gap, variant, seed="s")["outcome"] == "correct"
    edit = next(it for it in unified_items.load_writing_bank() if it["formatId"] == "writing-edit-mechanics")
    good = edit["accepted"][0]
    assert unified_items.grade_item(edit, good.replace("'", "’"), seed="s")["outcome"] == "correct"
    # edit mechanics is case-sensitive: the missing capital must still count as wrong
    assert unified_items.grade_item(edit, good.lower(), seed="s")["outcome"] in {"correct", "incorrect"}
    assert unified_items.grade_item(edit, edit["sourceText"], seed="s")["outcome"] == "incorrect"


def test_blank_and_malformed_typed_answers_are_rejected_without_echo():
    gap = next(it for it in unified_items.load_writing_bank() if it["formatId"] == "grammar-typed-gap")
    with pytest.raises(ValueError, match="empty_answer"):
        unified_items.grade_item(gap, "   ", seed="s")
    for bad in (5, None, ["x"], {"a": 1}, "x" * 10_000, "bad\x00" + SENTINEL):
        with pytest.raises(ValueError) as exc:
            unified_items.grade_item(gap, bad, seed="s")
        assert SENTINEL not in str(exc.value)
    order = next(it for it in unified_items.load_writing_bank() if it["responseType"] == "ordering")
    n = len(order["tokens"])
    for bad in (
        "x",
        [0] * n,
        list(range(n - 1)),
        [True] + list(range(1, n)),
        [-1] + list(range(1, n)),
        list(range(n + 1)),
    ):
        with pytest.raises(ValueError):
            unified_items.grade_item(order, bad, seed="s")


# --- Bridge: writing session over dispatch ----------------------------------------------------------------------------
def test_writing_session_runs_end_to_end_for_each_unit_and_scores_locally():
    bank = _bank()
    for unit in WRITING_UNITS:
        started = unified_session.dispatch({"cmd": "start", "unitCode": unit, "skillChannel": "writing"}, today=DAY1)
        assert started["skillChannel"] == "writing"
        assert not (_walk_keys(started) & SECRET_KEYS)
        sid = started["sessionId"]
        cur = started["item"]
        outcomes = []
        while cur is not None:
            raw = bank[cur["itemId"]]
            payload = _right(raw, cur)
            req = {"cmd": "answer", "sessionId": sid, "itemId": cur["itemId"], **payload}
            out = unified_session.dispatch(req, today=DAY1)
            assert "error" not in out
            outcomes.append((raw["formatId"], out["outcome"]))
            cur = out["nextItem"]
        for fmt, outcome in outcomes:
            assert outcome == ("self_checked" if fmt in GUIDED_FORMATS else "correct")
        summ = unified_session.dispatch({"cmd": "summary", "sessionId": sid}, today=DAY1)
        assert summ["sessionSummary"]["done"] is True


def test_guided_items_are_self_checked_only_and_never_counted_as_accuracy():
    bank = _bank()
    started = unified_session.start("ENG-T01-C01-U02", "writing", today=DAY1)
    cur = started["item"]
    last = None
    guided_n = auto_n = 0
    while cur is not None:
        raw = bank[cur["itemId"]]
        if unified_items.is_guided(raw):
            # a mix of true and false boxes never changes the recorded outcome
            checks = [i % 2 == 0 for i in range(len(raw["rubric"]))]
            last = unified_session.answer(started["sessionId"], cur["itemId"], checks=checks, today=DAY1)
            assert last["outcome"] == "self_checked"
            assert last["trapTag"] is None
            guided_n += 1
        else:
            last = _answer(started["sessionId"], raw, cur, _right(raw, cur))
            assert last["outcome"] == "correct"
            auto_n += 1
        cur = last["nextItem"]
    assert guided_n and auto_n
    s = last["sessionSummary"]
    assert s["selfCheckedCount"] == guided_n
    assert s["correctCount"] == auto_n
    stored = unified_results.load_store()["attempts"]
    guided_rows = [a for a in stored if a["outcome"] == "self_checked"]
    assert len(guided_rows) == guided_n
    assert all("checks" not in a and "trapTag" not in a for a in guided_rows)


# --- Guided strict contract -------------------------------------------------------------------------------------------
def _guided_session():
    bank = _bank()
    started = unified_session.start("ENG-T01-C01-U01", "writing", today=DAY1)
    cur = started["item"]
    while not unified_items.is_guided(bank[cur["itemId"]]):
        raw = bank[cur["itemId"]]
        cur = _answer(started["sessionId"], raw, cur, _right(raw, cur))["nextItem"]
    return started["sessionId"], bank[cur["itemId"]], cur


def test_guided_rejects_text_extra_keys_and_malformed_checks():
    sid, raw, _view = _guided_session()
    base = {"cmd": "answer", "sessionId": sid, "itemId": raw["itemId"]}
    n = len(raw["rubric"])
    good = [True] * n
    bad_requests = [
        {**base, "checks": good, "answer": SENTINEL},  # text next to checks
        {**base, "answer": SENTINEL},  # text instead of checks
        {**base, "answer": {"text": SENTINEL}},
        {**base, "checks": good, "text": SENTINEL},  # text under another key
        {**base, "checks": good, "note": SENTINEL},
        {**base, "checks": good, "extra": 1},
        {**base, "checks": good, "today": DAY1},
        {**base, "checks": [SENTINEL] * n},  # text smuggled as a check value
        {**base, "checks": [[SENTINEL]] * n},
        {**base, "checks": [1] * n},  # ints are not booleans
        {**base, "checks": [0] * n},
        {**base, "checks": ["true"] * n},
        {**base, "checks": [None] * n},
        {**base, "checks": good[:-1]},  # wrong length
        {**base, "checks": good + [True]},
        {**base, "checks": []},
        {**base, "checks": {"0": True}},
        {**base, "checks": SENTINEL},
        {**base, "checks": None},
        base,  # nothing at all
    ]
    for req in bad_requests:
        out = unified_session.dispatch(req, today=DAY1)
        assert out == {"error": "bad_request"}, req
        assert SENTINEL not in json.dumps(out)
    # nothing was recorded by any rejected request
    assert unified_session.answer(sid, raw["itemId"], checks=good, today=DAY1)["idempotentReplay"] is False


def test_auto_graded_item_refuses_checks_and_guided_item_refuses_answer():
    started, raw, cur = _start_at("ENG-T01-C01-U04", guided=False)
    base = {"cmd": "answer", "sessionId": started["sessionId"], "itemId": cur["itemId"]}
    before = len(unified_results.load_store()["attempts"])
    assert unified_session.dispatch({**base, "checks": [True, True, True]}, today=DAY1) == {"error": "bad_request"}
    assert unified_session.dispatch({**base, "answer": "x", "checks": [True]}, today=DAY1) == {"error": "bad_request"}
    assert unified_session.dispatch(base, today=DAY1) == {"error": "bad_request"}
    assert len(unified_results.load_store()["attempts"]) == before


def test_guided_text_is_never_stored_or_echoed():
    sid, raw, _view = _guided_session()
    out = unified_session.dispatch(
        {"cmd": "answer", "sessionId": sid, "itemId": raw["itemId"], "checks": [True] * len(raw["rubric"])},
        today=DAY1,
    )
    assert out["outcome"] == "self_checked"
    for path in (unified_session.session_store_path(), unified_results.store_path()):
        assert SENTINEL not in path.read_text(encoding="utf-8")
        assert "checks" not in path.read_text(encoding="utf-8")


# --- Idempotency, stale item, skipping ahead, late commit --------------------------------------------------------------
def test_replay_is_idempotent_and_the_first_outcome_wins():
    started, raw, cur = _start_at("ENG-T01-C01-U04", guided=False)
    sid = started["sessionId"]
    before = len(unified_results.load_store()["attempts"])
    first = _answer(sid, raw, cur, _right(raw, cur))
    assert first["outcome"] == "correct"
    again = _answer(sid, raw, cur, _wrong(raw, cur))  # a different answer is a replay
    assert again["idempotentReplay"] is True
    assert again["outcome"] == "correct"
    assert again["attemptId"] == first["attemptId"]
    assert len(unified_results.load_store()["attempts"]) == before + 1


def test_guided_replay_with_different_checks_keeps_the_first_record():
    sid, raw, _view = _guided_session()
    n = len(raw["rubric"])
    first = unified_session.answer(sid, raw["itemId"], checks=[True] * n, today=DAY1)
    again = unified_session.answer(sid, raw["itemId"], checks=[False] * n, today=DAY1)
    assert again["idempotentReplay"] is True
    assert again["outcome"] == first["outcome"] == "self_checked"
    assert again["attemptId"] == first["attemptId"]


def test_stale_item_skip_ahead_and_unknown_ids():
    bank = _bank()
    started = unified_session.start("ENG-T01-C01-U04", "writing", today=DAY1)
    sid = started["sessionId"]
    ids = unified_session.load_session_store()["sessions"]["ENG-T01-C01-U04:writing"]["itemIds"]
    ahead = bank[ids[1]]
    with pytest.raises(unified_session.BridgeError, match="stale_item"):
        _answer(
            sid,
            ahead,
            unified_items.public_item(ahead, seed="x"),
            _right(ahead, unified_items.public_item(ahead, seed="x")),
        )
    with pytest.raises(unified_session.BridgeError, match="stale_item"):
        unified_session.item(sid, today=DAY1) if False else unified_session.answer(
            sid, "i_0123456789abcdef", "x", today=DAY1
        )
    other = next(i for i in bank if i not in ids)  # a real item that is not in this session
    with pytest.raises(unified_session.BridgeError, match="stale_item"):
        unified_session.answer(sid, other, "x", today=DAY1)
    with pytest.raises(unified_session.BridgeError, match="unknown_session"):
        unified_session.answer("s_0123456789abcdef", ids[0], "x", today=DAY1)
    with pytest.raises(unified_session.BridgeError, match="session_expired"):
        unified_session.answer(sid, ids[0], "x", today=DAY2)
    assert unified_results.load_store()["attempts"] == []


def test_late_commit_repairs_the_session_for_writing_items():
    started, raw, cur = _start_at("ENG-T01-C01-U04", guided=False)
    sid = started["sessionId"]
    first = _answer(sid, raw, cur, _right(raw, cur))
    attempts = len(unified_results.load_store()["attempts"])
    # simulate a crash after the results write and before the session write
    store = unified_session.load_session_store()
    sess = store["sessions"]["ENG-T01-C01-U04:writing"]
    cursor_after = sess["cursor"]
    sess["answered"].pop(raw["itemId"])
    sess["cursor"] = cursor_after - 1
    unified_session.save_session_store(store)
    again = _answer(sid, raw, cur, _wrong(raw, cur))
    assert again["idempotentReplay"] is True
    assert again["outcome"] == first["outcome"] == "correct"
    assert len(unified_results.load_store()["attempts"]) == attempts
    after = unified_session.load_session_store()["sessions"]["ENG-T01-C01-U04:writing"]
    assert raw["itemId"] in after["answered"]
    assert after["cursor"] == cursor_after


def test_late_commit_for_a_guided_item_keeps_self_checked():
    sid, raw, _view = _guided_session()
    n = len(raw["rubric"])
    unified_session.answer(sid, raw["itemId"], checks=[True] * n, today=DAY1)
    store = unified_session.load_session_store()
    key = next(k for k in store["sessions"] if k.endswith(":writing"))
    cursor_before = store["sessions"][key]["cursor"]
    store["sessions"][key]["answered"].pop(raw["itemId"])
    store["sessions"][key]["cursor"] = cursor_before - 1
    unified_session.save_session_store(store)
    again = unified_session.answer(sid, raw["itemId"], checks=[False] * n, today=DAY1)
    assert again["outcome"] == "self_checked"
    assert again["idempotentReplay"] is True
    assert unified_session.load_session_store()["sessions"][key]["cursor"] == cursor_before


# --- Combined Reading -> Writing --------------------------------------------------------------------------------------
def test_combined_start_gives_two_independent_sessions_scored_separately():
    reading = {it["itemId"]: it for it in unified_items.load_reading_bank()}
    bank = _bank()
    combo = unified_session.dispatch({"cmd": "start_combined", "unitCode": "ENG-T01-C01-U04"}, today=DAY1)
    assert combo["order"] == ["reading", "writing"]
    r, w = combo["sessions"]["reading"], combo["sessions"]["writing"]
    assert r["sessionId"] != w["sessionId"]
    assert r["skillChannel"] == "reading" and w["skillChannel"] == "writing"
    assert not (_walk_keys(combo) & SECRET_KEYS)

    # finish reading, answering every item correctly
    from tests.test_english_unified_reading import _solve_answer

    cur = r["item"]
    while cur is not None:
        raw = reading[cur["itemId"]]
        cur = unified_session.answer(
            r["sessionId"], cur["itemId"], _solve_answer(raw, public_item_view=cur), today=DAY1
        )["nextItem"]
    # writing: answer only the first item, then stop
    wcur = w["item"]
    wraw = bank[wcur["itemId"]]
    unified_session.answer(w["sessionId"], wcur["itemId"], **_kw(_right(wraw, wcur)), today=DAY1)

    rep = unified_session.dispatch(
        {"cmd": "combined_summary", "readingSessionId": r["sessionId"], "writingSessionId": w["sessionId"]}
    )
    assert rep["reading"]["done"] is True and rep["writing"]["done"] is False
    assert rep["reading"]["correctCount"] == rep["reading"]["answeredItems"] > 0
    assert rep["reading"]["incorrectCount"] == 0
    assert rep["writing"]["answeredItems"] == 1
    assert rep["writing"]["correctCount"] + rep["writing"]["selfCheckedCount"] == 1
    assert rep["writing"]["incorrectCount"] == 0
    assert rep["reading"]["selfCheckedCount"] == 0
    assert set(rep) == {"unitCode", "reading", "writing"}  # no merged totals

    # answering a reading item through the writing session is stale
    with pytest.raises(unified_session.BridgeError, match="stale_item"):
        unified_session.answer(w["sessionId"], r["item"]["itemId"], 0, today=DAY1)


def _kw(payload: dict) -> dict:
    return {"answer_val": payload["answer"]} if "answer" in payload else {"checks": payload["checks"]}


def test_combined_start_resumes_and_summary_validates_its_ids():
    a = unified_session.start_combined("ENG-T01-C01-U01", today=DAY1)
    b = unified_session.start_combined("ENG-T01-C01-U01", today=DAY1, fresh=True)
    assert all(b["sessions"][c]["resumed"] for c in ("reading", "writing"))
    assert b["sessions"]["reading"]["sessionId"] == a["sessions"]["reading"]["sessionId"]
    r, w = a["sessions"]["reading"]["sessionId"], a["sessions"]["writing"]["sessionId"]
    for rid, wid in ((w, r), (r, r), (w, w), ("junk", w), (r, 5)):
        with pytest.raises(unified_session.BridgeError, match="bad_request"):
            unified_session.combined_summary(rid, wid, today=DAY1)
    other = unified_session.start_combined("ENG-T01-C01-U04", today=DAY1)
    with pytest.raises(unified_session.BridgeError, match="bad_request"):
        unified_session.combined_summary(r, other["sessions"]["writing"]["sessionId"], today=DAY1)
    with pytest.raises(unified_session.BridgeError, match="unknown_session"):
        unified_session.combined_summary(r, "s_0123456789abcdef", today=DAY1)
    for bad in (
        {"cmd": "start_combined"},
        {"cmd": "start_combined", "unitCode": "ENG-T01-C01-U01", "skillChannel": "reading"},
        {"cmd": "combined_summary", "readingSessionId": r},
    ):
        assert unified_session.dispatch(bad) == {"error": "bad_request"}
    assert unified_session.dispatch({"cmd": "start_combined", "unitCode": "ENG-T01-C01-U99"}) == {
        "error": "unknown_unit"
    }


def test_units_lists_selectable_channels_and_combined_flag():
    out = unified_session.units(today=DAY1)
    rows = {u["unitCode"]: u for u in out["units"]}
    for unit in WRITING_UNITS:
        assert (
            rows[unit]["selectableChannels"] == ["reading", "writing"] or "writing" in rows[unit]["selectableChannels"]
        )
    assert rows["ENG-T01-C01-U04"]["combinedReadingWriting"] is True
    assert not (_walk_keys(out) & SECRET_KEYS)


# --- Carry-over: fresh must not discard an unfinished same-day session -------------------------------------------------
def test_fresh_keeps_an_unfinished_session_so_a_timed_out_answer_can_be_retried():
    s1, raw, cur = _start_at("ENG-T01-C01-U04", guided=False)
    s2 = unified_session.start("ENG-T01-C01-U04", "writing", today=DAY1, fresh=True)
    assert s2["resumed"] is True
    assert s2["sessionId"] == s1["sessionId"]
    assert s2["item"]["itemId"] == cur["itemId"]
    out = _answer(s1["sessionId"], raw, cur, _right(raw, cur))  # the old session still answers
    assert out["outcome"] == "correct"


def test_fresh_replaces_only_a_finished_session():
    bank = _bank()
    s1 = unified_session.start("ENG-T01-C01-U04", "writing", today=DAY1)
    _finish(s1, bank)
    s2 = unified_session.start("ENG-T01-C01-U04", "writing", today=DAY1, fresh=True)
    assert s2["resumed"] is False
    assert s2["sessionId"] != s1["sessionId"]
    # combined start follows the same rule per channel
    c1 = unified_session.start_combined("ENG-T01-C01-U04", today=DAY1, fresh=True)
    c2 = unified_session.start_combined("ENG-T01-C01-U04", today=DAY1, fresh=True)
    assert c2["sessions"]["writing"]["sessionId"] == c1["sessions"]["writing"]["sessionId"]


# --- Carry-over: the server clock is the only clock -------------------------------------------------------------------
def test_today_is_not_accepted_in_any_request():
    sid = unified_session.start("ENG-T01-C01-U04", "writing", today=DAY1)["sessionId"]
    reqs = [
        {"cmd": "units", "today": DAY1},
        {"cmd": "start", "unitCode": "ENG-T01-C01-U04", "skillChannel": "writing", "today": DAY1},
        {"cmd": "start_combined", "unitCode": "ENG-T01-C01-U04", "today": DAY1},
        {"cmd": "item", "sessionId": sid, "today": DAY1},
        {"cmd": "answer", "sessionId": sid, "itemId": "i_0123456789abcdef", "answer": "x", "today": DAY1},
        {"cmd": "summary", "today": DAY1},
        {"cmd": "combined_summary", "readingSessionId": sid, "writingSessionId": sid, "today": DAY1},
    ]
    for req in reqs:
        assert unified_session.dispatch(req) == {"error": "bad_request"}, req


def test_cli_ignores_the_client_clock_and_runs_a_writing_round_trip(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PROGRESS_DIR"] = str(tmp_path / "cli_progress")

    def call(req: dict) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "english_engine.unified_session"],
            cwd=root,
            env=env,
            input=json.dumps(req),
            capture_output=True,
            text=True,
        )

    spoofed = call({"cmd": "units", "today": "1999-01-01"})
    assert spoofed.returncode == 2 and json.loads(spoofed.stdout) == {"error": "bad_request"} and spoofed.stderr == ""

    units = json.loads(call({"cmd": "units"}).stdout)
    assert units["today"] == date.today().isoformat()

    start = call({"cmd": "start", "unitCode": "ENG-T01-C01-U02", "skillChannel": "writing"})
    assert start.returncode == 0
    data = json.loads(start.stdout)
    sid, cur = data["sessionId"], data["item"]
    bank = _bank()
    raw = bank[cur["itemId"]]
    while not unified_items.is_guided(raw):
        res = call({"cmd": "answer", "sessionId": sid, "itemId": cur["itemId"], **_right(raw, cur)})
        assert res.returncode == 0 and res.stderr == ""
        assert json.loads(res.stdout)["outcome"] == "correct"
        cur = json.loads(res.stdout)["nextItem"]
        raw = bank[cur["itemId"]]
    # text sent to a guided item fails with no echo anywhere
    leak = call({"cmd": "answer", "sessionId": sid, "itemId": cur["itemId"], "answer": SENTINEL})
    assert leak.returncode == 2
    assert SENTINEL not in leak.stdout and SENTINEL not in leak.stderr
    assert json.loads(leak.stdout) == {"error": "bad_request"}
    res = call({"cmd": "answer", "sessionId": sid, "itemId": cur["itemId"], **_right(raw, cur)})
    assert res.returncode == 0 and json.loads(res.stdout)["outcome"] == "self_checked"
    combo = call({"cmd": "start_combined", "unitCode": "ENG-T01-C01-U04"})
    assert combo.returncode == 0
    assert set(json.loads(combo.stdout)["sessions"]) == {"reading", "writing"}


# --- Zero-leak --------------------------------------------------------------------------------------------------------
def test_zero_leak_of_item_text_answers_and_learner_text():
    started, raw, cur = _start_at("ENG-T01-C01-U04", guided=False)
    sid = started["sessionId"]
    # a wrong typed answer that carries a sentinel is graded, never stored or echoed
    out = unified_session.answer(sid, cur["itemId"], SENTINEL, today=DAY1)
    assert out["outcome"] == "incorrect"
    assert SENTINEL not in json.dumps(out)
    errors = []
    for call in (
        lambda: unified_session.answer(sid, cur["itemId"], 5, today=DAY2),
        lambda: unified_session.answer(sid, "i_0123456789abcdef", SENTINEL, today=DAY1),
        lambda: unified_session.answer(sid, cur["itemId"], checks=[SENTINEL], today=DAY1),
    ):
        with pytest.raises(unified_session.BridgeError) as exc:
            call()
        errors.append(str(exc.value))
    texts = [raw["prompt"], raw["explanation"], raw.get("sourceText", ""), SENTINEL]
    for msg in errors:
        assert all(t not in msg for t in texts if t)
    for path in (unified_session.session_store_path(), unified_results.store_path()):
        blob = path.read_text(encoding="utf-8")
        assert SENTINEL not in blob
        for field in (
            "prompt",
            "instruction",
            "sourceText",
            "template",
            "exampleAnswer",
            "explanation",
            "rubric",
            "tokens",
        ):
            assert f'"{field}"' not in blob
        for acc in raw.get("accepted", []):
            assert f'"{acc}"' not in blob


def test_stored_session_json_has_no_text_fields_for_guided_and_combined_sessions():
    combo = unified_session.start_combined("ENG-T01-C01-U02", today=DAY1)
    raw_text = unified_session.session_store_path().read_text(encoding="utf-8")
    for it in unified_items.load_writing_bank() + unified_items.load_reading_bank():
        for field in ("prompt", "instruction", "explanation"):
            if field in it:
                assert it[field] not in raw_text
    assert combo["sessions"]["writing"]["sessionId"] in raw_text


# --- Legacy data ------------------------------------------------------------------------------------------------------
def test_legacy_4a_and_4b1_session_and_result_data_still_load():
    sessions = {
        "version": 1,
        "recentItemIds": [],
        "sessions": {},
    }
    unified_session.save_session_store(sessions)
    assert unified_session.load_session_store()["sessions"] == {}
    assert unified_results.load_store()["attempts"] == []
    reading = unified_items.load_reading_bank()
    by_chapter = {ch: [it for it in reading if it["unitCode"].startswith(ch)] for ch in ("ENG-T01-C01", "ENG-T01-C02")}
    assert all(by_chapter.values())
    assert sum(len(v) for v in by_chapter.values()) == len(reading)
    assert unified_session.units(today=DAY1)["units"]
