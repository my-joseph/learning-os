"""Ph1: text-free English review loop (store, feed from the answer path, bridge commands, practice)."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from english_engine import archetype_vault as av
from english_engine import unified_items, unified_results, unified_review, unified_session
from scripts import review_items

D1 = "2030-05-01"
D2 = "2030-05-02"
UNIT = "ENG-T01-C02-U01"


# --- helpers ----------------------------------------------------------------------------------------------------------
def _bank() -> dict[str, dict]:
    return {it["itemId"]: it for it in unified_items.load_writing_bank() + unified_items.load_reading_bank()}


def _right(item: dict, view: dict) -> dict:
    if unified_items.is_guided(item):
        return {"checks": [True] * len(item["rubric"])}
    rt = item["responseType"]
    if rt in ("gap-fill", "short-writing"):
        return {"answer_val": item["accepted"][0]}
    if rt == "ordering":
        pool = list(view["tokens"])
        idxs: list[int] = []
        for tok in item["acceptedOrders"][0]:
            idxs.append(next(j for j, t in enumerate(pool) if t == tok and j not in idxs))
        return {"answer_val": idxs}
    if rt == "mc":
        return {"answer_val": item["answerIndex"]}
    raise AssertionError(rt)


def _wrong(item: dict, view: dict) -> dict:
    if unified_items.is_guided(item):
        return {"checks": [False] * len(item["rubric"])}
    rt = item["responseType"]
    if rt == "ordering":
        return {"answer_val": list(reversed(_right(item, view)["answer_val"]))}
    if rt == "mc":
        return {"answer_val": next(i for i in range(len(item["options"])) if i != item["answerIndex"])}
    return {"answer_val": "zzz wrong"}


def _run_session(started: dict, *, right: bool, day: str) -> list[dict]:
    bank = _bank()
    out = []
    cur = started["item"]
    while cur is not None:
        raw = bank[cur["itemId"]]
        payload = (_right if right else _wrong)(raw, cur)
        res = unified_session.answer(started["sessionId"], raw["itemId"], today=day, **payload)
        out.append(res)
        cur = res["nextItem"]
    return out


def _miss(unit: str, channel: str, day: str) -> list[dict]:
    return _run_session(unified_session.start(unit, channel, today=day), right=False, day=day)


def _store() -> dict:
    return unified_review.load_store()


def _writing_unit() -> str:
    return next(u for u in sorted({it["unitCode"] for it in unified_items.load_writing_bank()}) if u == UNIT)


def _synthetic_attempt(arch: dict, outcome: str, day: str, n: int, trap: str | None = None) -> dict:
    fmt = next(f for f in arch["formats"] if f["content"] in unified_results.CONTENTS)
    known = av.load_known_formats()
    sid = "s_" + f"{n:016x}"
    iid = "i_" + f"{n:016x}"
    rec = {
        "attemptId": unified_results.make_attempt_id(sid, iid),
        "sessionId": sid,
        "itemId": iid,
        "date": day,
        "unitCode": arch["unitCode"],
        "archetypeKey": arch["archetypeKey"],
        "formatId": fmt["formatId"],
        "content": fmt["content"],
        "skillChannel": known[fmt["formatId"]]["skillChannel"],
        "role": fmt["role"],
        "outcome": outcome,
    }
    if trap:
        rec["trapTag"] = trap
    return rec


def _ctx():
    archetypes = unified_items.load_chapter_archetypes()
    return archetypes, av.load_known_formats()


def _a_reading_or_writing_arch(archetypes: dict, known: dict) -> tuple[dict, str]:
    for arch in archetypes.values():
        if arch.get("status") == "reviewed" and arch.get("errorPatterns") and arch.get("scope") != "cross-unit":
            for f in arch["formats"]:
                if known[f["formatId"]]["skillChannel"] in ("reading", "writing"):
                    return arch, arch["errorPatterns"][0]["trapTag"]
    raise AssertionError("no archetype")


def _tree_strings(obj: object) -> set[str]:
    out: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(str(k))
            out |= _tree_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _tree_strings(v)
    elif isinstance(obj, str):
        out.add(obj)
    return out


# --- Math pattern pin ---------------------------------------------------------------------------------------------------
def test_intervals_match_math():
    assert unified_review.REVIEW_INTERVALS == review_items.REVIEW_INTERVALS == {1: 1, 2: 3, 3: 7, 4: 16, 5: 35}


# --- Legacy ---------------------------------------------------------------------------------------------------------------
def test_legacy_results_store_loads_and_review_store_starts_empty():
    started = unified_session.start(UNIT, "writing", today=D1)
    first = started["item"]
    raw = _bank()[first["itemId"]]
    unified_session.answer(started["sessionId"], first["itemId"], today=D1, **_right(raw, first))
    assert not unified_review.store_path().exists() or _store()["entries"] == []
    results_before = unified_results.store_path().read_bytes()
    assert unified_results.load_store()["attempts"]
    assert unified_session.review_due(today=D1)["dueCount"] == 0
    assert unified_session.wrong_list(today=D1)["entries"] == []
    assert unified_results.store_path().read_bytes() == results_before


# --- Feed from the answer path --------------------------------------------------------------------------------------
def test_incorrect_with_trap_creates_entry_due_next_day_and_store_is_text_free():
    outs = _miss(UNIT, "writing", D1)
    traps = {o["trapTag"] for o in outs if o["trapTag"]}
    assert traps
    store = _store()
    assert {e["trapTag"] for e in store["entries"]} == traps
    for e in store["entries"]:
        misses = sum(1 for o in outs if o["trapTag"] == e["trapTag"])
        assert (e["stage"], e["dueDate"], e["misses"], e["unitCode"], e["skillChannel"]) == (
            1,
            D2,
            misses,
            UNIT,
            "writing",
        )
    # Zero text: only allowlisted keys, and no string from any bank item appears in the file.
    raw = unified_review.store_path().read_text()
    data = json.loads(raw)
    assert set(data) == unified_review.STORE_KEYS
    assert all(set(e) == unified_review.ENTRY_KEYS for e in data["entries"])
    bank_strings = set()
    for it in _bank().values():
        bank_strings |= {
            s
            for s in _tree_strings(it)
            if len(s) > 12 and not unified_results._is_slug(s) and not unified_results._UNIT_CODE_RE.fullmatch(s)
        }
    assert [s for s in bank_strings if s in raw] == []
    assert all(a.startswith("a_") for a in data["applied"])
    assert "i_" not in raw and "s_" not in raw


def test_replaying_same_answer_does_not_double_count():
    started = unified_session.start(UNIT, "writing", today=D1)
    bank = _bank()
    cur = started["item"]
    raw = bank[cur["itemId"]]
    while unified_items.is_guided(raw):
        res = unified_session.answer(started["sessionId"], raw["itemId"], today=D1, **_right(raw, cur))
        cur = res["nextItem"]
        raw = bank[cur["itemId"]]
    payload = _wrong(raw, cur)
    unified_session.answer(started["sessionId"], raw["itemId"], today=D1, **payload)
    before = _store()
    again = unified_session.answer(started["sessionId"], raw["itemId"], today=D1, **payload)
    assert again["idempotentReplay"] is True
    assert _store() == before
    assert before["entries"][0]["misses"] == 1


def test_stage_advance_due_dates_and_reset():
    archetypes, known = _ctx()
    arch, trap = _a_reading_or_writing_arch(archetypes, known)
    store = unified_review.new_store()
    n = 1

    def feed(outcome, day, tag=None):
        nonlocal n
        rec = _synthetic_attempt(arch, outcome, day, n, tag)
        n += 1
        return unified_review.apply_attempt(store, rec, archetypes_by_key=archetypes, known_formats=known)

    feed("incorrect", "2030-05-01", trap)
    e = store["entries"][0]
    assert (e["stage"], e["dueDate"]) == (1, "2030-05-02")
    feed("correct", "2030-05-01")  # not due yet: no cramming
    assert (e["stage"], e["dueDate"]) == (1, "2030-05-02")
    expect = [(2, 3), (3, 7), (4, 16), (5, 35), (5, 35)]
    day = "2030-05-02"
    for stage, gap in expect:
        feed("correct", day)
        assert e["stage"] == stage
        d = unified_review._add_days(day, gap)
        assert e["dueDate"] == d
        day = d
    feed("incorrect", day, trap)
    assert (e["stage"], e["misses"], e["dueDate"]) == (1, 2, unified_review._add_days(day, 1))
    # Self-checked and form-checked never change an entry.
    snapshot = copy.deepcopy(store["entries"])
    assert feed("self_checked", day) is False
    assert store["entries"] == snapshot


# --- Adversarial ----------------------------------------------------------------------------------------------------------
def test_forged_unregistered_trap_rejected():
    archetypes, known = _ctx()
    arch, _trap = _a_reading_or_writing_arch(archetypes, known)
    store = unified_review.new_store()
    rec = _synthetic_attempt(arch, "incorrect", D1, 7, "forged-not-a-real-trap")
    with pytest.raises(ValueError):
        unified_review.apply_attempt(store, rec, archetypes_by_key=archetypes, known_formats=known)
    assert store == unified_review.new_store()


def test_retired_archetype_entry_does_not_crash_and_is_not_served():
    _miss(UNIT, "writing", D1)
    archetypes, _known = _ctx()
    retired = copy.deepcopy(archetypes)
    for a in retired.values():
        if a["unitCode"] == UNIT:
            a["status"] = "retired"
    store = _store()
    assert unified_review.servable_entries(store, retired) == []
    assert unified_review.due_report(store, retired, D2)["dueCount"] == 0
    assert unified_review.wrong_report(store, retired, D2)["entries"] == []
    mode, items = unified_review.select_review_items(
        store, retired, unified_items.load_writing_bank(), channel="writing", day=D2, seed="x", recent_item_ids=[]
    )
    assert (mode, items) == ("none", [])


# --- Store validation ---------------------------------------------------------------------------------------------------
def test_corrupt_oversized_and_symlink_stores_rejected_without_changing_disk(tmp_path):
    path = unified_review.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    for payload in (
        b"{not json",
        b'{"version":1,"entries":[],"applied":[],"x":1}',
        b'{"version":1,"entries":[{"a":1}],"applied":[]}',
    ):
        path.write_bytes(payload)
        with pytest.raises(ValueError):
            unified_review.load_store()
        assert path.read_bytes() == payload
    path.write_bytes(b" " * (unified_review.MAX_STORE_BYTES + 1))
    with pytest.raises(ValueError):
        unified_review.load_store()
    path.unlink()
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps(unified_review.new_store()))
    path.symlink_to(target)
    with pytest.raises(ValueError):
        unified_review.load_store()
    with pytest.raises(ValueError):
        unified_review.save_store(unified_review.new_store())
    assert json.loads(target.read_text()) == unified_review.new_store()


def test_shape_rejects_bad_entries():
    good = {
        "unitCode": UNIT,
        "archetypeKey": "a-b",
        "skillChannel": "writing",
        "trapTag": "t-x",
        "stage": 1,
        "dueDate": D2,
        "lastDate": D1,
        "lastMissDate": D1,
        "misses": 1,
    }
    unified_review.validate_entry_shape(good)
    for patch in (
        {"stage": 6},
        {"stage": True},
        {"misses": 0},
        {"dueDate": "2030-13-01"},
        {"skillChannel": "telepathy"},
        {"trapTag": "Not A Slug"},
        {"extra": 1},
    ):
        bad = {**good, **patch}
        with pytest.raises(ValueError):
            unified_review.validate_entry_shape(bad)
    store = {"version": 1, "entries": [good, copy.deepcopy(good)], "applied": []}
    with pytest.raises(ValueError):
        unified_review.validate_store(store)


def test_corrupt_review_store_blocks_answer_before_any_write():
    path = unified_review.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"{broken")
    started = unified_session.start(UNIT, "writing", today=D1)
    cur = started["item"]
    raw = _bank()[cur["itemId"]]
    with pytest.raises(unified_session.CorruptStoreError):
        unified_session.answer(started["sessionId"], cur["itemId"], today=D1, **_right(raw, cur))
    assert path.read_bytes() == b"{broken"
    assert not unified_results.store_path().exists()
    assert unified_session.dispatch({"cmd": "review_due"}, today=D1) == {"error": "corrupt_store"}


# --- Bridge ---------------------------------------------------------------------------------------------------------------
def test_review_due_and_wrong_list_are_plain_and_answer_free():
    _miss(UNIT, "writing", D1)
    due_now = unified_session.review_due(today=D1)
    assert due_now["dueCount"] == 0
    due = unified_session.review_due(today=D2)
    assert due["dueCount"] >= 1 and due["byChannel"]["writing"] == due["dueCount"] and due["byChannel"]["reading"] == 0
    wl = unified_session.wrong_list(today=D2)
    assert wl["total"] >= 1
    row_keys = {
        "unitCode", "archetypeKey", "name", "skillChannel", "trapTag", "misses", "recurring", "stage",
        "dueDate", "lastMissDate", "due",
    }  # fmt: skip
    for report in (due, wl):
        for row in report["entries"]:
            assert set(row) == row_keys
            assert isinstance(row["name"], str) and row["name"]
    blob = json.dumps([due, wl])
    for needle in ("accepted", "acceptedOrders", "answerIndex", "explanation", "prompt"):
        assert needle not in blob
    assert unified_session.wrong_list(unit_code="ENG-T01-C01-U01", today=D2)["entries"] == []
    assert unified_session.wrong_list(unit_code=UNIT, today=D2)["total"] == wl["total"]
    assert unified_session.dispatch({"cmd": "wrong_list", "unitCode": "nope"}, today=D2) == {"error": "bad_request"}


def test_wrong_list_ranks_most_missed_first():
    archetypes, known = _ctx()
    arch, trap = _a_reading_or_writing_arch(archetypes, known)
    traps = [ep["trapTag"] for ep in arch["errorPatterns"]]
    if len(traps) < 2:
        pytest.skip("needs two traps")
    store = unified_review.new_store()
    n = 1
    for tag, times in ((traps[0], 1), (traps[1], 3)):
        for _ in range(times):
            unified_review.apply_attempt(
                store,
                _synthetic_attempt(arch, "incorrect", D1, n, tag),
                archetypes_by_key=archetypes,
                known_formats=known,
            )
            n += 1
    ranked = unified_review.wrong_report(store, archetypes, D1)["entries"]
    assert [r["trapTag"] for r in ranked][:2] == [traps[1], traps[0]]
    assert ranked[0]["recurring"] is True and ranked[1]["recurring"] is False


def test_bridge_key_allowlists_and_server_clock():
    d = unified_session.dispatch
    assert d({"cmd": "review_due", "today": D1}) == {"error": "bad_request"}
    assert d({"cmd": "wrong_list", "limit": 3}) == {"error": "bad_request"}
    assert d({"cmd": "review_practice"}) == {"error": "bad_request"}
    assert d({"cmd": "review_practice", "skillChannel": "reading", "today": D1}) == {"error": "bad_request"}
    assert d({"cmd": "review_practice", "skillChannel": "writing", "fresh": "yes"}) == {"error": "bad_request"}
    assert d({"cmd": "review_practice", "skillChannel": "listening"}) == {"error": "channel_unavailable"}
    assert d({"cmd": "review_practice", "skillChannel": "speaking"}) == {"error": "channel_unavailable"}


def test_review_practice_serves_only_reviewed_entry_archetypes_and_feeds_stages():
    outs = _miss(UNIT, "writing", D1)
    missed_arch = {o["sessionSummary"]["unitCode"] for o in outs}
    assert missed_arch == {UNIT}
    entry_archs = {(e["archetypeKey"]) for e in _store()["entries"]}
    assert unified_session.dispatch({"cmd": "review_practice", "skillChannel": "reading"}, today=D2) == {
        "error": "nothing_to_review"
    }

    # Before the due date: falls back to the top-ranked entries.
    top = unified_session.review_practice("writing", today=D1)
    assert top["mode"] == "top" and top["unitCode"] == "review"
    unified_session._save_session_store_unlocked({**unified_session.load_session_store(), "sessions": {}}, None)

    started = unified_session.review_practice("writing", today=D2)
    assert started["mode"] == "due" and not started["resumed"]
    assert 1 <= started["totalItems"] <= unified_review.REVIEW_PRACTICE_MAX_ITEMS
    session = next(
        s for s in unified_session.load_session_store()["sessions"].values() if s["sessionId"] == started["sessionId"]
    )
    bank = _bank()
    for iid in session["itemIds"]:
        it = bank[iid]
        assert it["archetypeKey"] in entry_archs
        assert it["skillChannel"] == "writing"
        assert not unified_items.is_guided(it)
    assert len(set(session["itemIds"])) == len(session["itemIds"])

    resumed = unified_session.review_practice("writing", today=D2)
    assert resumed["resumed"] and resumed["sessionId"] == started["sessionId"]

    _run_session(started, right=True, day=D2)
    for e in _store()["entries"]:
        assert e["stage"] == 2 and e["dueDate"] == unified_review._add_days(D2, 3)
    assert unified_session.review_due(today=D2)["dueCount"] == 0
    assert all(r["due"] is False for r in unified_session.wrong_list(today=D2)["entries"])


def test_review_session_never_serves_listening_or_speaking_even_if_entries_exist():
    archetypes, known = _ctx()
    store = unified_review.new_store()
    entry = {
        "unitCode": UNIT,
        "archetypeKey": next(a["archetypeKey"] for a in archetypes.values() if a["unitCode"] == UNIT),
        "skillChannel": "listening",
        "trapTag": "t-x",
        "stage": 1,
        "dueDate": D1,
        "lastDate": D1,
        "lastMissDate": D1,
        "misses": 1,
    }
    store["entries"].append(entry)
    unified_review.save_store(store)
    for ch in ("listening", "speaking"):
        assert unified_session.dispatch({"cmd": "review_practice", "skillChannel": ch}, today=D2) == {
            "error": "channel_unavailable"
        }
    assert unified_review.servable_entries(store, archetypes) == []


def test_subprocess_cli_bridge_no_traceback(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PROGRESS_DIR"] = str(tmp_path / "cli_progress")

    def call(req: dict) -> tuple[int, dict, str]:
        r = subprocess.run(
            [sys.executable, "-m", "english_engine.unified_session"],
            cwd=root, env=env, input=json.dumps(req), capture_output=True, text=True,
        )  # fmt: skip
        return r.returncode, json.loads(r.stdout), r.stderr

    code, out, err = call({"cmd": "review_due"})
    assert code == 0 and out["dueCount"] == 0 and err == ""
    code, out, err = call({"cmd": "wrong_list"})
    assert code == 0 and out["entries"] == [] and err == ""
    code, out, err = call({"cmd": "review_practice", "skillChannel": "reading"})
    assert (code, out) == (10, {"error": "nothing_to_review"}) and err == ""
    code, out, err = call({"cmd": "review_practice", "skillChannel": "speaking"})
    assert out == {"error": "channel_unavailable"} and "Traceback" not in err


def test_review_store_is_gitignored():
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        ["git", "check-ignore", "progress/_english/unified_review.json"], cwd=root, capture_output=True, text=True
    )
    assert out.returncode == 0
