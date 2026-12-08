"""Tests for English unified practice reading item bank, builder, and session bridge (Step 4b-1)."""

from __future__ import annotations

import copy
import inspect
import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from english_engine import archetype_vault as av
from english_engine import progress_files, unified_items, unified_results, unified_session, vocab_bank
from english_engine import word_stages as ws

DAY1 = "2030-04-01"
DAY2 = "2030-04-02"
SENTINEL = "ZorpSecretSentinelValue"
SECRET_FORBIDDEN_KEYS = frozenset(
    {
        "answerIndex",
        "answerPairs",
        "accepted",
        "caseSensitive",
        "distractorTraps",
        "defaultTrapTag",
        "explanation",
        "variantId",
    }
)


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


def _solve_answer(item: dict, *, public_item_view: dict) -> object:
    rt = item["responseType"]
    if rt == "mc":
        return item["answerIndex"]
    if rt == "matching":
        canonical_right = item["right"]
        served_right = public_item_view["right"]
        return [served_right.index(canonical_right[c_idx]) for c_idx in item["answerPairs"]]
    if rt == "structured-fields":
        return {f["key"]: f["accepted"][0] for f in item["fields"]}
    raise AssertionError(f"unexpected responseType: {rt}")


def _wrong_answer(item: dict, *, public_item_view: dict) -> object:
    rt = item["responseType"]
    if rt == "mc":
        return next(i for i in range(len(item["options"])) if i != item["answerIndex"])
    if rt == "matching":
        correct = _solve_answer(item, public_item_view=public_item_view)
        assert isinstance(correct, list)
        return [correct[1], correct[0], *correct[2:]]
    if rt == "structured-fields":
        wrong = {f["key"]: "WRONG-VALUE" for f in item["fields"]}
        return wrong
    raise AssertionError(f"unexpected responseType: {rt}")


# --- Bank validation & privacy scan coverage --------------------------------------------------------------------------
def test_real_reading_bank_validates_and_covers_all_chapter_reading_bindings():
    archetypes = unified_items.load_chapter_archetypes()
    known_formats = av.load_known_formats()
    items = unified_items.load_reading_bank(archetypes_by_key=archetypes, known_formats=known_formats)
    assert items

    expected_bindings: set[tuple[str, str]] = set()
    for arch_key, arch in archetypes.items():
        if arch.get("status") == "retired" or arch.get("scope", "unit") == "cross-unit":
            continue
        for fmt in arch.get("formats", []):
            fid = fmt["formatId"]
            if known_formats[fid]["skillChannel"] == "reading":
                expected_bindings.add((arch_key, fid))

    counts: dict[tuple[str, str], int] = {}
    seen_ids: set[str] = set()
    for it in items:
        assert unified_results._is_id("itemId", it["itemId"])
        assert it["itemId"] not in seen_ids
        seen_ids.add(it["itemId"])
        assert it["skillChannel"] == "reading"
        assert it["responseType"] in unified_items.SUPPORTED_READING_RESPONSE_TYPES
        traps = {ep["trapTag"] for ep in archetypes[it["archetypeKey"]]["errorPatterns"]}
        if it["responseType"] == "mc":
            assert set(it["distractorTraps"].values()) <= traps
        else:
            assert it["defaultTrapTag"] in traps
        bkey = (it["archetypeKey"], it["formatId"])
        counts[bkey] = counts.get(bkey, 0) + 1

    assert set(counts) == expected_bindings
    assert all(n >= unified_items.MIN_VARIANTS_PER_BINDING for n in counts.values())

    judgements = {it["options"][it["answerIndex"]] for it in items if it["formatId"] == "reading-statement-check"}
    assert judgements == set(unified_items.READING_STATEMENT_OPTIONS)


def test_item_bank_privacy_scan_coverage_and_synthetic_leak_detection(tmp_path):
    tracked = av.tracked_archetype_files()
    bank_file = av.ITEM_BANKS_DIR / "ENG-T01-C01-reading.json"
    assert bank_file in tracked
    assert av.unscanned_files(tracked) == []

    # Synthetic unscanned detection when a new item bank file appears
    item_banks = tmp_path / "item_banks"
    vault_dir = tmp_path / "language_vault"
    fixtures = tmp_path / "fixtures"
    item_banks.mkdir()
    vault_dir.mkdir()
    fixtures.mkdir()
    (item_banks / "bank_a.json").write_text("{}", encoding="utf-8")
    scanned = av.tracked_archetype_files(vault_dir, fixtures, item_banks)
    assert av.unscanned_files(scanned, vault_dir, fixtures, item_banks) == []
    (item_banks / "bank_late.json").write_text("{}", encoding="utf-8")
    missed = av.unscanned_files(scanned, vault_dir, fixtures, item_banks)
    assert [p.name for p in missed] == ["bank_late.json"]

    # Synthetic vocab bank scan against tracked item bank
    clean_bank = tmp_path / "vocab.json"
    clean_bank.write_text(
        json.dumps(
            {"entries": [{"word": "zorbant", "sentence": "Unique synthetic bank sentence 123.", "meaningTh": "x"}]}
        ),
        encoding="utf-8",
    )
    counts = av.scan_tracked_files_against_bank(tracked, clean_bank)
    assert counts is not None and counts["fragmentMatches"] == 0

    leaked_item_bank = item_banks / "leaked.json"
    leaked_item_bank.write_text(
        json.dumps({"prompt": "Unique synthetic bank sentence 123."}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError) as exc:
        av.scan_tracked_files_against_bank([leaked_item_bank], clean_bank)
    assert "zorbant" not in str(exc.value).casefold()
    assert "fragmentMatches" in str(exc.value)


def test_negative_bank_validation_rejects_broken_banks(tmp_path):
    archetypes = unified_items.load_chapter_archetypes()
    known_formats = av.load_known_formats()
    real_doc = json.loads((av.ITEM_BANKS_DIR / "ENG-T01-C01-reading.json").read_text(encoding="utf-8"))

    def write_and_load(doc: dict, *, archs: dict | None = None) -> None:
        p = tmp_path / "bad_bank.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        unified_items.load_reading_bank(p, archetypes_by_key=archs or archetypes, known_formats=known_formats)

    # Retired archetype
    retired_archs = copy.deepcopy(archetypes)
    retired_archs["c01-a-an-job"]["status"] = "retired"
    with pytest.raises(ValueError, match="retired"):
        write_and_load(copy.deepcopy(real_doc), archs=retired_archs)

    # Fewer than MIN_VARIANTS_PER_BINDING variants
    under = copy.deepcopy(real_doc)
    u04_indices = [i for i, it in enumerate(under["items"]) if it["unitCode"] == "ENG-T01-C01-U04"]
    for idx in reversed(u04_indices[:2]):
        under["items"].pop(idx)
    with pytest.raises(ValueError, match="MIN_VARIANTS_PER_BINDING"):
        write_and_load(under)

    # Writing format rejected in reading bank
    bad_fmt = copy.deepcopy(real_doc)
    bad_fmt["items"][0]["formatId"] = "grammar-typed-gap"
    with pytest.raises(ValueError, match="not bound|reading skillChannel"):
        write_and_load(bad_fmt)

    # Unbound format/role/content
    bad_role = copy.deepcopy(real_doc)
    bad_role["items"][0]["role"] = "produce"
    with pytest.raises(ValueError, match="not bound"):
        write_and_load(bad_role)

    # Wrong unitCode
    bad_unit = copy.deepcopy(real_doc)
    bad_unit["items"][0]["unitCode"] = "ENG-T01-C01-U04"
    with pytest.raises(ValueError, match="unitCode"):
        write_and_load(bad_unit)

    # Invalid trapTag
    bad_trap = copy.deepcopy(real_doc)
    mc_item = next(it for it in bad_trap["items"] if it["responseType"] == "mc")
    first_key = next(iter(mc_item["distractorTraps"]))
    mc_item["distractorTraps"][first_key] = "nonexistent-trap"
    with pytest.raises(ValueError, match="errorPatterns"):
        write_and_load(bad_trap)

    # Non-bijection answerPairs
    bad_match = copy.deepcopy(real_doc)
    match_item = next(it for it in bad_match["items"] if it["responseType"] == "matching")
    match_item["answerPairs"] = [0, 0, 1]
    with pytest.raises(ValueError, match="bijection"):
        write_and_load(bad_match)

    # Wrong options on reading-statement-check
    bad_stmt = copy.deepcopy(real_doc)
    stmt_item = next(it for it in bad_stmt["items"] if it["formatId"] == "reading-statement-check")
    stmt_item["options"] = ["Yes", "No", "Maybe"]
    with pytest.raises(ValueError, match="Supported"):
        write_and_load(bad_stmt)

    # Answer key leaked in prompt (mc, matching, structured-fields)
    leak_mc = copy.deepcopy(real_doc)
    leak_mc_item = next(it for it in leak_mc["items"] if it["responseType"] == "mc")
    leak_mc_item["prompt"] = f"Pick: {leak_mc_item['options'][leak_mc_item['answerIndex']]}"
    with pytest.raises(ValueError, match="leaked"):
        write_and_load(leak_mc)

    leak_match = copy.deepcopy(real_doc)
    leak_match_item = next(it for it in leak_match["items"] if it["responseType"] == "matching")
    leak_match_item["instruction"] = f"Match {leak_match_item['right'][0]}"
    with pytest.raises(ValueError, match="leaked"):
        write_and_load(leak_match)

    leak_sf = copy.deepcopy(real_doc)
    leak_sf_item = next(it for it in leak_sf["items"] if it["responseType"] == "structured-fields")
    leak_sf_item["prompt"] = f"Enter {leak_sf_item['fields'][0]['accepted'][0]} below."
    with pytest.raises(ValueError, match="leaked"):
        write_and_load(leak_sf)


# --- Zero-leak, error safety, and no-network checks ---------------------------------------------------------------------
def test_zero_leak_on_all_bridge_views_and_disk_store():
    units_out = unified_session.units(today=DAY1)
    assert not (_walk_keys(units_out) & SECRET_FORBIDDEN_KEYS)

    start_out = unified_session.start("ENG-T01-C01-U01", "reading", today=DAY1)
    assert not (_walk_keys(start_out) & SECRET_FORBIDDEN_KEYS)
    assert start_out["item"] is not None
    assert "items" not in start_out

    sid = start_out["sessionId"]
    item_out = unified_session.item(sid, today=DAY1)
    assert not (_walk_keys(item_out) & SECRET_FORBIDDEN_KEYS)

    summary_out = unified_session.summary(session_id=sid, today=DAY1)
    assert not (_walk_keys(summary_out) & SECRET_FORBIDDEN_KEYS)
    assert "sessionId" not in json.dumps(summary_out)

    on_disk = json.loads(unified_session.session_store_path().read_text(encoding="utf-8"))
    disk_keys = _walk_keys(on_disk)
    assert not (disk_keys & SECRET_FORBIDDEN_KEYS)
    assert not (disk_keys & {"prompt", "options", "left", "right", "sourceText", "answer", "passage", "statement"})


def test_error_messages_never_echo_learner_input():
    start_out = unified_session.start("ENG-T01-C01-U02", "reading", today=DAY1)
    sid = start_out["sessionId"]
    all_items = {it["itemId"]: it for it in unified_items.load_reading_bank()}

    # Find the structured-fields item in U02 or construct direct grade_item calls
    sf_item = next(it for it in all_items.values() if it["responseType"] == "structured-fields")
    mc_item = next(it for it in all_items.values() if it["responseType"] == "mc")
    match_item = next(it for it in all_items.values() if it["responseType"] == "matching")

    errors: list[str] = []
    bad_inputs = [
        (mc_item, SENTINEL),
        (match_item, [SENTINEL, 1, 2]),
        (sf_item, {sf_item["fields"][0]["key"]: SENTINEL, "extra": "x"}),
        (sf_item, {f["key"]: f"{SENTINEL}\x00" for f in sf_item["fields"]}),
    ]
    for item_obj, bad_ans in bad_inputs:
        with pytest.raises(ValueError) as exc:
            unified_items.grade_item(item_obj, bad_ans, seed="seed1")
        errors.append(str(exc.value))

    resp = unified_session.dispatch(
        {
            "cmd": "answer",
            "sessionId": sid,
            "itemId": start_out["item"]["itemId"],
            "answer": {SENTINEL: "val"},
            "today": DAY1,
        }
    )
    assert resp == {"error": "bad_request"}
    assert SENTINEL not in json.dumps(resp)
    assert all(SENTINEL.casefold() not in msg.casefold() for msg in errors)


def test_modules_make_no_network_or_model_calls():
    for mod in (unified_items, unified_session):
        src = inspect.getsource(mod)
        for banned in (
            "import requests",
            "urllib",
            "http.client",
            "socket",
            "subprocess",
            "import anthropic",
            "import openai",
        ):
            assert banned not in src


# --- All 4 reading formats end-to-end ---------------------------------------------------------------------------------
def test_all_four_reading_formats_end_to_end_grading_and_feedback():
    archetypes = unified_items.load_chapter_archetypes()
    all_items = {it["itemId"]: it for it in unified_items.load_reading_bank(archetypes_by_key=archetypes)}

    # 1. U04 (grammar-form-choice / mc): verify correct and distractor trapTags + feedback
    u04_items = [it for it in all_items.values() if it["unitCode"] == "ENG-T01-C01-U04"]
    for it in u04_items:
        ok = unified_items.grade_item(it, it["answerIndex"], seed="s1", archetypes_by_key=archetypes)
        assert ok["outcome"] == "correct"
        assert ok["trapTag"] is None
        assert ok["feedback"] is None
        assert ok["reveal"]["answerIndex"] == it["answerIndex"]

        for wrong_idx_str, expected_trap in it["distractorTraps"].items():
            bad = unified_items.grade_item(it, int(wrong_idx_str), seed="s1", archetypes_by_key=archetypes)
            assert bad["outcome"] == "incorrect"
            assert bad["trapTag"] == expected_trap
            assert bad["feedback"] is not None and len(bad["feedback"]) > 0

        with pytest.raises(ValueError):
            unified_items.grade_item(it, True, seed="s1", archetypes_by_key=archetypes)

    # 2. U01 (grammar-form-choice + reading-statement-check)
    u01_stmt = [it for it in all_items.values() if it["formatId"] == "reading-statement-check"]
    for it in u01_stmt:
        pub = unified_items.public_item(it, seed="s1")
        assert pub["options"] == list(unified_items.READING_STATEMENT_OPTIONS)
        assert "passage" in pub and "statement" in pub
        res = unified_items.grade_item(it, it["answerIndex"], seed="s1", archetypes_by_key=archetypes)
        assert res["outcome"] == "correct"
        wrong_idx = next(i for i in range(3) if i != it["answerIndex"])
        res_bad = unified_items.grade_item(it, wrong_idx, seed="s1", archetypes_by_key=archetypes)
        assert res_bad["outcome"] == "incorrect"
        assert res_bad["trapTag"] in {"overlooks-stated-detail", "infers-unstated-fact", "home-vs-origin"}
        assert res_bad["feedback"]

    # 3. U02 matching (deterministic right-side shuffle across seeds + unshuffle grading)
    match_item = next(it for it in all_items.values() if it["responseType"] == "matching")
    pub_a1 = unified_items.public_item(match_item, seed="seed-alpha")
    pub_a2 = unified_items.public_item(match_item, seed="seed-alpha")
    assert pub_a1["right"] == pub_a2["right"]
    orders = {tuple(unified_items.public_item(match_item, seed=f"seed-{k}")["right"]) for k in range(12)}
    assert len(orders) > 1

    correct_guess = _solve_answer(match_item, public_item_view=pub_a1)
    graded_ok = unified_items.grade_item(match_item, correct_guess, seed="seed-alpha", archetypes_by_key=archetypes)
    assert graded_ok["outcome"] == "correct"
    assert graded_ok["reveal"]["answerPairs"] == correct_guess

    wrong_guess = _wrong_answer(match_item, public_item_view=pub_a1)
    graded_bad = unified_items.grade_item(match_item, wrong_guess, seed="seed-alpha", archetypes_by_key=archetypes)
    assert graded_bad["outcome"] == "incorrect"
    assert graded_bad["trapTag"] == "field-mismatch"
    assert graded_bad["feedback"]

    for invalid in ([0, 0, 1], [0, 1], [True, 1, 2], [0, 1, 99]):
        with pytest.raises(ValueError):
            unified_items.grade_item(match_item, invalid, seed="seed-alpha", archetypes_by_key=archetypes)

    # 4. U02 structured-fields (whitespace normalization, caseSensitive true/false, alt accepted, empty_answer)
    sf_v3 = next(
        it
        for it in all_items.values()
        if it["formatId"] == "writing-transfer-record-to-form" and it["variantId"] == "v3"
    )
    res_norm = unified_items.grade_item(
        sf_v3,
        {"surname": "  Patel  ", "email": " R.PATEL@EXAMPLE.TEST ", "room": "  room   204 "},
        seed="s1",
        archetypes_by_key=archetypes,
    )
    assert res_norm["outcome"] == "correct"
    assert res_norm["trapTag"] is None

    # caseSensitive=true field rejects wrong case
    res_case = unified_items.grade_item(
        sf_v3,
        {"surname": "patel", "email": "r.patel@example.test", "room": "204"},
        seed="s1",
        archetypes_by_key=archetypes,
    )
    assert res_case["outcome"] == "incorrect"
    assert res_case["trapTag"] == "field-mismatch"
    assert res_case["feedback"]

    # All-blank raises empty_answer
    with pytest.raises(ValueError, match="empty_answer"):
        unified_items.grade_item(
            sf_v3,
            {"surname": "   ", "email": "", "room": "\t"},
            seed="s1",
            archetypes_by_key=archetypes,
        )

    # All-blank structured-fields through bridge returns empty_answer without recording attempt
    u02_sess = unified_session.start("ENG-T01-C01-U02", "reading", today=DAY1)
    u02_cur = u02_sess["item"]
    while u02_cur is not None and u02_cur["responseType"] != "structured-fields":
        raw_cur = all_items[u02_cur["itemId"]]
        u02_step = unified_session.answer(
            u02_sess["sessionId"],
            u02_cur["itemId"],
            _solve_answer(raw_cur, public_item_view=u02_cur),
            today=DAY1,
        )
        u02_cur = u02_step["nextItem"]
    assert u02_cur is not None
    blank_payload = {f["key"]: "   " for f in u02_cur["fields"]}
    assert unified_session.dispatch(
        {
            "cmd": "answer",
            "sessionId": u02_sess["sessionId"],
            "itemId": u02_cur["itemId"],
            "answer": blank_payload,
            "today": DAY1,
        }
    ) == {"error": "empty_answer"}


# --- Freshness & session lifecycle ------------------------------------------------------------------------------------
def test_freshness_prefers_unseen_items_and_covers_all_bindings():
    all_items = {it["itemId"]: it for it in unified_items.load_reading_bank()}

    # U01 has 2 bindings x 4 variants = 8 items; 2 sessions of 4 cover all 8 without repeats.
    s1 = unified_session.start("ENG-T01-C01-U01", "reading", today=DAY1)
    s1_store = unified_session.load_session_store()["sessions"]["ENG-T01-C01-U01:reading"]
    s1_formats = [all_items[iid]["formatId"] for iid in s1_store["itemIds"]]
    assert set(s1_formats) == {"grammar-form-choice", "reading-statement-check"}
    assert len(set(s1_store["itemIds"])) == 4

    s2 = unified_session.start("ENG-T01-C01-U01", "reading", today=DAY1, fresh=True)
    s2_store = unified_session.load_session_store()["sessions"]["ENG-T01-C01-U01:reading"]
    assert s2["sessionId"] != s1["sessionId"]
    assert set(s1_store["itemIds"]).isdisjoint(set(s2_store["itemIds"]))
    assert set(all_items[iid]["formatId"] for iid in s2_store["itemIds"]) == {
        "grammar-form-choice",
        "reading-statement-check",
    }

    # Session 3 wraps cleanly once all 8 have been seen, still covering both bindings
    unified_session.start("ENG-T01-C01-U01", "reading", today=DAY1, fresh=True)
    s3_store = unified_session.load_session_store()["sessions"]["ENG-T01-C01-U01:reading"]
    assert len(s3_store["itemIds"]) == 4
    assert set(all_items[iid]["formatId"] for iid in s3_store["itemIds"]) == {
        "grammar-form-choice",
        "reading-statement-check",
    }


def test_session_lifecycle_resume_expiry_fresh_and_stale_item():
    all_items = {it["itemId"]: it for it in unified_items.load_reading_bank()}

    s1 = unified_session.start("ENG-T01-C01-U04", "reading", today=DAY1)
    assert s1["resumed"] is False
    sid1 = s1["sessionId"]

    # Same-day start resumes unfinished session
    s1_resumed = unified_session.start("ENG-T01-C01-U04", "reading", today=DAY1)
    assert s1_resumed["resumed"] is True
    assert s1_resumed["sessionId"] == sid1
    assert s1_resumed["item"]["itemId"] == s1["item"]["itemId"]

    # Out-of-order peek rejected with stale_item
    store_sess = unified_session.load_session_store()["sessions"]["ENG-T01-C01-U04:reading"]
    second_id = store_sess["itemIds"][1]
    with pytest.raises(unified_session.BridgeError, match="stale_item"):
        unified_session.answer(sid1, second_id, 0, today=DAY1)

    # Complete all items in s1
    cur = s1["item"]
    while cur is not None:
        raw = all_items[cur["itemId"]]
        ans = _solve_answer(raw, public_item_view=cur)
        step = unified_session.answer(sid1, cur["itemId"], ans, today=DAY1)
        cur = step["nextItem"]
    assert step["done"] is True

    # item() on completed session returns done: true, item: null, sessionSummary
    done_view = unified_session.item(sid1, today=DAY1)
    assert done_view["done"] is True
    assert done_view["item"] is None
    assert done_view["sessionSummary"]["answeredItems"] == done_view["totalItems"]

    # Next-day item() / answer() rejects with session_expired
    with pytest.raises(unified_session.BridgeError, match="session_expired"):
        unified_session.item(sid1, today=DAY2)
    with pytest.raises(unified_session.BridgeError, match="session_expired"):
        unified_session.answer(sid1, store_sess["itemIds"][0], 0, today=DAY2)

    # Finished session on same day starts a fresh session without needing fresh=True
    s2 = unified_session.start("ENG-T01-C01-U04", "reading", today=DAY1)
    assert s2["resumed"] is False
    assert s2["sessionId"] != sid1

    # Next-day start creates a new session
    s3 = unified_session.start("ENG-T01-C01-U04", "reading", today=DAY2)
    assert s3["resumed"] is False
    assert s3["sessionId"] != s2["sessionId"]

    # Unknown session
    with pytest.raises(unified_session.BridgeError, match="unknown_session"):
        unified_session.item("s_0123456789abcdef", today=DAY1)

    # recentItemIds stays capped at MAX_RECENT_ITEM_IDS across repeated fresh sessions
    for _ in range(20):
        unified_session.start("ENG-T01-C01-U01", "reading", today=DAY1, fresh=True)
    assert len(unified_session.load_session_store()["recentItemIds"]) == unified_session.MAX_RECENT_ITEM_IDS


# --- Idempotency, late-commit & single-lock concurrency ---------------------------------------------------------------
def test_idempotency_late_commit_crash_recovery_and_no_nested_lock(monkeypatch):
    all_items = {it["itemId"]: it for it in unified_items.load_reading_bank()}

    # Install non-reentrant lock check to prove no nested progress_files.locked() deadlock
    real_locked = progress_files.locked
    lock_depth = 0

    @contextmanager
    def non_reentrant_lock():
        nonlocal lock_depth
        assert lock_depth == 0, "nested progress_files.locked() would deadlock on macOS!"
        lock_depth += 1
        try:
            with real_locked():
                yield
        finally:
            lock_depth -= 1

    monkeypatch.setattr(progress_files, "locked", non_reentrant_lock)

    s1 = unified_session.start("ENG-T01-C01-U02", "reading", today=DAY1)
    sid = s1["sessionId"]
    item1 = s1["item"]
    raw1 = all_items[item1["itemId"]]

    # Answer item 1 wrong first
    wrong_ans1 = _wrong_answer(raw1, public_item_view=item1)
    r1 = unified_session.answer(sid, item1["itemId"], wrong_ans1, today=DAY1)
    assert r1["idempotentReplay"] is False
    assert r1["outcome"] == "incorrect"
    assert r1["trapTag"] == "field-mismatch"
    assert r1["cursor"] == 1

    # Replay item 1 with a CORRECT answer -> returns original stored outcome, zero disk writes, cursor unchanged
    writes = 0
    real_atomic = progress_files.atomic_write

    def counting_atomic(path, text):
        nonlocal writes
        writes += 1
        return real_atomic(path, text)

    monkeypatch.setattr(progress_files, "atomic_write", counting_atomic)
    right_ans1 = _solve_answer(raw1, public_item_view=item1)
    r1_replay = unified_session.answer(sid, item1["itemId"], right_ans1, today=DAY1)
    assert r1_replay["idempotentReplay"] is True
    assert r1_replay["outcome"] == "incorrect"
    assert r1_replay["trapTag"] == "field-mismatch"
    assert r1_replay["attemptId"] == r1["attemptId"]
    assert r1_replay["cursor"] == 1
    assert writes == 0
    assert len(unified_results.load_store()["attempts"]) == 1

    # Simulated crash after unified_results.json write succeeds, BEFORE unified_sessions.json updates
    monkeypatch.setattr(progress_files, "atomic_write", real_atomic)
    item2 = r1["nextItem"]
    assert item2 is not None
    raw2 = all_items[item2["itemId"]]
    real_save_sess = unified_session._save_session_store_unlocked

    def crash_on_session_save(store, path=None):
        raise TimeoutError("simulated crash after unified_results write")

    monkeypatch.setattr(unified_session, "_save_session_store_unlocked", crash_on_session_save)
    right_ans2 = _solve_answer(raw2, public_item_view=item2)
    with pytest.raises(TimeoutError, match="simulated crash"):
        unified_session.answer(sid, item2["itemId"], right_ans2, today=DAY1)

    # Confirm partial state on disk: results has 2 rows, session cursor is still 1
    assert len(unified_results.load_store()["attempts"]) == 2
    assert unified_session.load_session_store()["sessions"]["ENG-T01-C01-U02:reading"]["cursor"] == 1

    # Retry item 2 with a DIFFERENT (wrong) answer -> crash-recovery reconciles cleanly!
    monkeypatch.setattr(unified_session, "_save_session_store_unlocked", real_save_sess)
    results_writes = 0
    sessions_writes = 0

    def track_atomic(path, text):
        nonlocal results_writes, sessions_writes
        if Path(path).name == "unified_results.json":
            results_writes += 1
        elif Path(path).name == "unified_sessions.json":
            sessions_writes += 1
        return real_atomic(path, text)

    monkeypatch.setattr(progress_files, "atomic_write", track_atomic)
    r2_recovered = unified_session.answer(sid, item2["itemId"], _wrong_answer(raw2, public_item_view=item2), today=DAY1)
    assert r2_recovered["idempotentReplay"] is True
    assert r2_recovered["outcome"] == "correct"
    assert r2_recovered["trapTag"] is None
    assert r2_recovered["cursor"] == 2
    assert results_writes == 0
    assert sessions_writes == 1
    assert len(unified_results.load_store()["attempts"]) == 2


# --- Isolation, channel guards, known_bank_words & legacy files -------------------------------------------------------
def test_channel_guards_allowlist_and_isolation_from_legacy_stores():
    for ch in ("listening", "speaking"):
        assert unified_session.dispatch({"cmd": "start", "unitCode": "ENG-T01-C01-U01", "skillChannel": ch}) == {
            "error": "channel_unavailable"
        }
    assert unified_session.dispatch({"cmd": "start", "unitCode": "ENG-T01-C01-U01", "skillChannel": "writing"}) == {
        "error": "channel_not_ready"
    }
    assert unified_session.dispatch({"cmd": "start", "unitCode": "ENG-T01-C01-U01", "skillChannel": "vocab"}) == {
        "error": "bad_request"
    }
    assert unified_session.dispatch({"cmd": "start", "unitCode": "ENG-T01-C01-U99", "skillChannel": "reading"}) == {
        "error": "unknown_unit"
    }

    # Extra keys refused across all commands
    bad_requests = [
        {"cmd": "units", "extra": 1},
        {"cmd": "start", "unitCode": "ENG-T01-C01-U01", "skillChannel": "reading", "extra": 1},
        {"cmd": "item", "sessionId": "s_0123456789abcdef", "extra": 1},
        {"cmd": "answer", "sessionId": "s_0123456789abcdef", "itemId": "i_0123456789abcdef", "answer": 0, "extra": 1},
        {"cmd": "summary", "extra": 1},
        {"cmd": "unknown_cmd"},
    ]
    for req in bad_requests:
        assert unified_session.dispatch(req) == {"error": "bad_request"}

    # Pre-existing word_stages.json and sentences.json remain byte-for-byte untouched
    eng_dir = ws.english_dir()
    eng_dir.mkdir(parents=True, exist_ok=True)
    stages_path = eng_dir / "word_stages.json"
    sentences_path = eng_dir / "sentences.json"
    stages_legacy = json.dumps(
        {"version": 1, "words": {"w_0123456789abcdef": {"introduced": "2026-01-01", "attempts": [], "spontaneous": []}}}
    )
    sentences_legacy = json.dumps({"version": 2, "choices": {}, "seen": [], "review": {}, "writing": []})
    stages_path.write_text(stages_legacy, encoding="utf-8")
    sentences_path.write_text(sentences_legacy, encoding="utf-8")

    s = unified_session.start("ENG-T01-C01-U04", "reading", today=DAY1)
    all_items = {it["itemId"]: it for it in unified_items.load_reading_bank()}
    ans = _solve_answer(all_items[s["item"]["itemId"]], public_item_view=s["item"])
    unified_session.answer(s["sessionId"], s["item"]["itemId"], ans, today=DAY1)
    unified_session.summary(session_id=s["sessionId"], today=DAY1)

    assert stages_path.read_text(encoding="utf-8") == stages_legacy
    assert sentences_path.read_text(encoding="utf-8") == sentences_legacy

    root = Path(__file__).resolve().parents[1]
    chk = subprocess.run(
        ["git", "check-ignore", "progress/_english/unified_sessions.json"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert chk.returncode == 0


def test_known_bank_words_filters_by_stage_and_draft_and_writes_nothing():
    assert unified_items.known_bank_words() == []

    entries = [
        {
            "id": "p0",
            "word": "zorbant",
            "pos": ["noun"],
            "meaningTh": "t0",
            "sentence": "S0",
            "metIn": "M0",
            "originalLine": "O0",
            "status": "New word",
        },
        {
            "id": "p1",
            "word": "glimbar",
            "pos": ["verb"],
            "meaningTh": "t1",
            "sentence": "S1",
            "metIn": "M1",
            "originalLine": "O1",
            "status": "Learning",
        },
        {
            "id": "p2",
            "word": "venzilo",
            "pos": ["adjective"],
            "meaningTh": "t2",
            "sentence": "S2",
            "metIn": "M2",
            "originalLine": "O2",
            "status": "Learning",
        },
        {
            "id": "p3",
            "word": "okdrun",
            "pos": ["noun"],
            "meaningTh": "t3",
            "sentence": "S3",
            "metIn": "M3",
            "originalLine": "O3",
            "status": "Learning",
        },
        {
            "id": "p4",
            "word": "tramby",
            "pos": ["verb"],
            "meaningTh": "t4",
            "sentence": "S4",
            "metIn": "M4",
            "originalLine": "O4",
            "status": "Draft",
        },
    ]
    vocab_bank.save_bank({"entries": entries})

    store = ws.new_store()

    def _att(wid: str, idx: int, kind: str, day: str) -> dict:
        return {
            "attemptId": ws.opaque_id("attemptId", f"{wid}:{idx}"),
            "wordId": wid,
            "itemId": ws.opaque_id("itemId", f"{wid}:{idx}"),
            "promptId": ws.opaque_id("promptId", f"{wid}:{idx}"),
            "session": ws.opaque_id("session", f"s:{idx}"),
            "kind": kind,
            "result": ws.RESULT_CORRECT,
            "help": False,
            "date": day,
        }

    # p0 -> absent from store (stage 0)
    # p1 -> stage 1 (meet only)
    w1 = ws.opaque_word_id("p1")
    assert ws.introduce_word(store, w1, "2030-01-01") == "introduced"
    assert ws.record_attempt(store, _att(w1, 1, ws.KIND_MEET, "2030-01-01")) == "recorded"

    # p2 -> stage 2 (3 grasp items across 2 days/sessions)
    w2 = ws.opaque_word_id("p2")
    assert ws.introduce_word(store, w2, "2030-01-01") == "introduced"
    for idx, day in enumerate(["2030-01-02", "2030-01-02", "2030-01-03"], start=1):
        assert ws.record_attempt(store, _att(w2, idx, ws.KIND_GRASP, day)) == "recorded"

    # p3 -> stage 3 (grasp + 2 recall across 2 days)
    w3 = ws.opaque_word_id("p3")
    assert ws.introduce_word(store, w3, "2030-01-02") == "introduced"
    for idx, (kind, day) in enumerate(
        [
            (ws.KIND_GRASP, "2030-01-02"),
            (ws.KIND_GRASP, "2030-01-02"),
            (ws.KIND_GRASP, "2030-01-03"),
            (ws.KIND_RECALL, "2030-01-04"),
            (ws.KIND_RECALL, "2030-01-05"),
        ],
        start=1,
    ):
        assert ws.record_attempt(store, _att(w3, idx, kind, day)) == "recorded"

    # p4 -> stage 3 evidence, BUT marked Draft
    w4 = ws.opaque_word_id("p4")
    assert ws.introduce_word(store, w4, "2030-01-02") == "introduced"
    for idx, (kind, day) in enumerate(
        [
            (ws.KIND_GRASP, "2030-01-02"),
            (ws.KIND_GRASP, "2030-01-02"),
            (ws.KIND_GRASP, "2030-01-03"),
            (ws.KIND_RECALL, "2030-01-04"),
            (ws.KIND_RECALL, "2030-01-05"),
        ],
        start=1,
    ):
        assert ws.record_attempt(store, _att(w4, idx, kind, day)) == "recorded"

    ws.save_store(store)
    before_stages = ws.store_path().read_text(encoding="utf-8")
    before_bank = vocab_bank.bank_path().read_text(encoding="utf-8")

    known = unified_items.known_bank_words()
    assert [row["word"] for row in known] == ["okdrun"]
    assert known[0]["stage"] >= unified_items.KNOWN_WORD_MIN_STAGE
    assert set(known[0]) == {"wordId", "word", "pos", "meaningTh", "stage"}
    assert ws.store_path().read_text(encoding="utf-8") == before_stages
    assert vocab_bank.bank_path().read_text(encoding="utf-8") == before_bank


# --- Corrupt/oversized store & containment ----------------------------------------------------------------------------
def test_corrupt_oversized_and_symlink_session_store_rejected_without_overwriting(tmp_path, monkeypatch):
    path = unified_session.session_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    for bad_text in (
        "{bad json",
        "[]",
        '{"version": 1, "sessions": {}}',
        '{"version": 1, "sessions": {}, "recentItemIds": [NaN]}',
    ):
        path.write_text(bad_text, encoding="utf-8")
        with pytest.raises(ValueError, match="not changed"):
            unified_session.load_session_store()
        assert unified_session.dispatch({"cmd": "units", "today": DAY1}) == {"error": "corrupt_store"}
        assert unified_session.dispatch(
            {"cmd": "start", "unitCode": "ENG-T01-C01-U01", "skillChannel": "reading", "today": DAY1}
        ) == {"error": "corrupt_store"}
        assert path.read_text(encoding="utf-8") == bad_text

    # Non-UTF-8
    bad_bytes = b"\xff\xfe\xfd"
    path.write_bytes(bad_bytes)
    with pytest.raises(ValueError, match="not changed"):
        unified_session.load_session_store()
    assert path.read_bytes() == bad_bytes

    # Oversized
    oversized = b" " * (unified_session.MAX_SESSION_STORE_BYTES + 1)
    path.write_bytes(oversized)
    with pytest.raises(ValueError, match="maximum allowed size"):
        unified_session.load_session_store()
    assert unified_session.dispatch({"cmd": "summary", "sessionId": "s_0123456789abcdef"}) == {"error": "corrupt_store"}
    assert path.read_bytes() == oversized

    # Save rejects serialized size > limit
    with monkeypatch.context() as mp:
        mp.setattr(unified_session, "MAX_SESSION_STORE_BYTES", 20)
        with pytest.raises(ValueError, match="maximum allowed size"):
            unified_session.save_session_store(unified_session.new_session_store())

    # Symlink & escaping targets refused
    path.unlink()
    outside = tmp_path / "outside_session.json"
    outside.write_text(json.dumps(unified_session.new_session_store()), encoding="utf-8")
    path.symlink_to(outside)
    with pytest.raises(ValueError):
        unified_session.load_session_store()
    with pytest.raises(ValueError):
        unified_session.save_session_store(unified_session.new_session_store())
    assert outside.read_text(encoding="utf-8") == json.dumps(unified_session.new_session_store())

    for bad_target in (tmp_path / "progress" / "unified_sessions.json", tmp_path / "escape.json", Path("rel.json")):
        with pytest.raises(ValueError):
            unified_session.load_session_store(bad_target)

    # Symlinked _english directory refused
    real_dir = tmp_path / "real_eng_dir"
    real_dir.mkdir()
    path.unlink()
    shutil.rmtree(path.parent)
    path.parent.symlink_to(real_dir)
    with pytest.raises(ValueError):
        unified_session.load_session_store()
    with pytest.raises(ValueError):
        unified_session.save_session_store(unified_session.new_session_store())


# --- Subprocess CLI bridge tests --------------------------------------------------------------------------------------
def test_subprocess_cli_bridge(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PROGRESS_DIR"] = str(tmp_path / "cli_progress")

    def call_cli(raw_stdin: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "english_engine.unified_session"],
            cwd=root,
            env=env,
            input=raw_stdin,
            capture_output=True,
            text=True,
        )

    # units -> 0
    expected_units = {it["unitCode"] for it in unified_items.load_reading_bank()}
    res_units = call_cli(json.dumps({"cmd": "units", "today": DAY1}))
    assert res_units.returncode == 0
    assert res_units.stderr == ""
    units_data = json.loads(res_units.stdout)
    assert {u["unitCode"] for u in units_data["units"]} == expected_units

    # start -> 0
    res_start = call_cli(
        json.dumps({"cmd": "start", "unitCode": "ENG-T01-C01-U04", "skillChannel": "reading", "today": DAY1})
    )
    assert res_start.returncode == 0
    assert res_start.stderr == ""
    start_data = json.loads(res_start.stdout)
    sid = start_data["sessionId"]
    item1 = start_data["item"]

    # item -> 0
    res_item = call_cli(json.dumps({"cmd": "item", "sessionId": sid, "today": DAY1}))
    assert res_item.returncode == 0
    assert res_item.stderr == ""
    assert json.loads(res_item.stdout)["item"]["itemId"] == item1["itemId"]

    # answer -> 0
    all_items = {it["itemId"]: it for it in unified_items.load_reading_bank()}
    ans1 = _solve_answer(all_items[item1["itemId"]], public_item_view=item1)
    res_ans = call_cli(
        json.dumps({"cmd": "answer", "sessionId": sid, "itemId": item1["itemId"], "answer": ans1, "today": DAY1})
    )
    assert res_ans.returncode == 0
    assert res_ans.stderr == ""
    ans_data = json.loads(res_ans.stdout)
    assert ans_data["outcome"] == "correct"

    # summary -> 0
    res_sum = call_cli(json.dumps({"cmd": "summary", "sessionId": sid, "today": DAY1}))
    assert res_sum.returncode == 0
    assert res_sum.stderr == ""
    sum_data = json.loads(res_sum.stdout)
    assert sum_data["totalAttempts"] == 1
    assert sum_data["sessionSummary"]["correctCount"] == 1

    # bad JSON / extra keys / invalid types -> exit 2, no traceback
    for bad_in in (
        "{not json",
        "[]",
        "",
        json.dumps({"cmd": "units", "extra": 1}),
        json.dumps({"cmd": "start", "unitCode": "ENG-T01-C01-U01", "skillChannel": "reading", "fresh": "yes"}),
        json.dumps({"cmd": "item", "sessionId": sid, "today": 123}),
    ):
        bad_res = call_cli(bad_in)
        assert bad_res.returncode == 2
        assert bad_res.stderr == ""
        assert json.loads(bad_res.stdout) == {"error": "bad_request"}

    # unavailable channel -> exit 7; writing -> exit 8
    listen_res = call_cli(json.dumps({"cmd": "start", "unitCode": "ENG-T01-C01-U01", "skillChannel": "listening"}))
    assert listen_res.returncode == 7
    assert listen_res.stderr == ""
    assert json.loads(listen_res.stdout) == {"error": "channel_unavailable"}

    write_res = call_cli(json.dumps({"cmd": "start", "unitCode": "ENG-T01-C01-U01", "skillChannel": "writing"}))
    assert write_res.returncode == 8
    assert write_res.stderr == ""
    assert json.loads(write_res.stdout) == {"error": "channel_not_ready"}

    # corrupt session store -> exit 9
    sess_file = Path(env["PROGRESS_DIR"]) / "_english" / "unified_sessions.json"
    sess_file.write_text("{corrupt", encoding="utf-8")
    corrupt_res = call_cli(json.dumps({"cmd": "units", "today": DAY1}))
    assert corrupt_res.returncode == 9
    assert corrupt_res.stderr == ""
    assert json.loads(corrupt_res.stdout) == {"error": "corrupt_store"}
    assert sess_file.read_text(encoding="utf-8") == "{corrupt"
