"""Free-order answering: any unanswered item of a session can be opened and answered in any order."""

from __future__ import annotations

import json
import secrets

import pytest

from english_engine import unified_items, unified_results, unified_review, unified_session

D1 = "2030-06-01"
D2 = "2030-06-02"
UNIT = "ENG-T01-C02-U01"
BE = unified_session.BridgeError


def _bank() -> dict[str, dict]:
    return {it["itemId"]: it for it in unified_items.load_writing_bank() + unified_items.load_reading_bank()}


def _payload(item: dict, view: dict, *, right: bool) -> dict:
    """A valid-shaped payload for any bank item; right or deliberately wrong."""
    if unified_items.is_guided(item):
        return {"checks": [right] * len(item["rubric"])}
    rt = item["responseType"]
    if rt in ("gap-fill", "short-writing"):
        return {"answer_val": item["accepted"][0] if right else "zzz wrong"}
    if rt == "ordering":
        pool = list(view["tokens"])
        idxs: list[int] = []
        for tok in item["acceptedOrders"][0]:
            idxs.append(next(j for j, t in enumerate(pool) if t == tok and j not in idxs))
        return {"answer_val": idxs if right else list(reversed(idxs))}
    if rt == "mc":
        pick = (
            item["answerIndex"] if right else next(i for i in range(len(item["options"])) if i != item["answerIndex"])
        )
        return {"answer_val": pick}
    if rt == "matching":
        return {"answer_val": list(range(len(item["right"])))}
    if rt == "structured-fields":
        return {"answer_val": {f["key"]: "zz" for f in item["fields"]}}
    raise AssertionError(rt)


def _ids(sid: str) -> list[str]:
    return next(s for s in unified_session.load_session_store()["sessions"].values() if s["sessionId"] == sid)[
        "itemIds"
    ]


def _answer(sid: str, iid: str, *, right: bool, day: str = D1) -> dict:
    raw = _bank()[iid]
    view = unified_items.public_item(raw, seed=_seed(sid))
    return unified_session.answer(sid, iid, today=day, **_payload(raw, view, right=right))


def _seed(sid: str) -> str:
    return next(s for s in unified_session.load_session_store()["sessions"].values() if s["sessionId"] == sid)["seed"]


def _session(unit: str = UNIT, channel: str = "writing") -> tuple[str, list[str]]:
    st = unified_session.start(unit, channel, today=D1)
    return st["sessionId"], _ids(st["sessionId"])


@pytest.fixture
def three_gap_items(monkeypatch):
    """Give the ordering probes three eligible questions independently of the authored bank."""
    key = "synthetic-free-order"
    trap = "synthetic-miss"
    binding = {"formatId": "grammar-typed-gap", "role": "use", "content": "grammar"}
    archetypes = {
        key: {
            "unitCode": UNIT,
            "name": "Synthetic free-order archetype",
            "status": "reviewed",
            "formats": [binding],
            "errorPatterns": [{"trapTag": trap}],
        }
    }
    items = [
        {
            **binding,
            "itemId": unified_results.make_public_item_id(key, binding["formatId"], f"fixture-{index}"),
            "unitCode": UNIT,
            "archetypeKey": key,
            "skillChannel": "writing",
            "responseType": "gap-fill",
            "context": "Synthetic context",
            "instruction": "Fill the gap.",
            "prompt": f"Synthetic item {index}",
            "template": f"Item {index}: ____",
            "accepted": [f"fixture answer {index}"],
            "caseSensitive": False,
            "defaultTrapTag": trap,
            "explanation": "Synthetic explanation",
        }
        for index in range(1, 4)
    ]
    monkeypatch.setattr(unified_items, "load_chapter_archetypes", lambda: archetypes)
    monkeypatch.setattr(unified_items, "load_reading_bank", lambda **kwargs: [])
    monkeypatch.setattr(unified_items, "load_writing_bank", lambda **kwargs: items)


def test_answer_3_then_1_then_2_and_done_only_when_all_answered(three_gap_items):
    sid, ids = _session()
    first_id, second_id, third_id = ids
    first = _answer(sid, third_id, right=True)
    assert first["cursor"] == 0 and first["done"] is False and first["nextItem"]["itemId"] == first_id
    second = _answer(sid, first_id, right=True)
    assert second["cursor"] == 1 and second["done"] is False
    last = _answer(sid, second_id, right=True)
    assert last["done"] is True and last["cursor"] == len(ids) and last["nextItem"] is None
    assert unified_session.item(sid, today=D1)["done"] is True


def test_item_with_id_serves_any_session_item_and_rejects_others():
    sid, ids = _session()
    base = unified_session.item(sid, today=D1)
    assert base["item"]["itemId"] == ids[0] and base["cursor"] == 0
    assert [p["itemId"] for p in base["progress"]] == ids
    assert not any(p["answered"] for p in base["progress"])
    for iid in ids:
        assert unified_session.item(sid, iid, today=D1)["item"]["itemId"] == iid
    # Another session's id, a real bank id outside the session, and a forged id.
    other_sid, other_ids = _session("ENG-T01-C02-U02", "writing")
    foreign = next(i for i in other_ids if i not in ids)
    outside = next(i for i in _bank() if i not in ids)
    for bad in (foreign, outside, "i_0123456789abcdef"):
        with pytest.raises(BE, match="stale_item"):
            unified_session.item(sid, bad, today=D1)
        with pytest.raises(BE, match="stale_item"):
            unified_session.answer(sid, bad, "x", today=D1)
    for bad in ("nope", 5, "s_0123456789abcdef", ""):
        with pytest.raises(BE, match="bad_request"):
            unified_session.item(sid, bad, today=D1)
    assert unified_results.load_store()["attempts"] == []


def test_item_bridge_allowlist_and_no_leak():
    sid, ids = _session()
    out = unified_session.item(sid, ids[1], today=D1)
    assert out["item"]["itemId"] == ids[1]
    assert unified_session.dispatch({"cmd": "item", "sessionId": sid, "itemId": "bogus"}) == {"error": "bad_request"}
    assert unified_session.dispatch({"cmd": "item", "sessionId": sid, "itemId": ids[1], "x": 1}) == {
        "error": "bad_request"
    }
    assert unified_session.dispatch({"cmd": "item", "sessionId": sid, "today": D1}) == {"error": "bad_request"}
    blob = json.dumps(out)
    for needle in ("accepted", "acceptedOrders", "answerIndex", "defaultTrapTag", "explanation"):
        assert needle not in blob


def test_replay_of_answered_id_out_of_order_and_double_answer_do_not_double_count():
    sid, ids = _session()
    _answer(sid, ids[2], right=False)
    _answer(sid, ids[0], right=True)
    attempts = unified_results.load_store()["attempts"]
    review = unified_review.load_store()
    # Replay item 3 with a different (right) answer: first write wins, nothing changes.
    again = _answer(sid, ids[2], right=True)
    assert again["idempotentReplay"] is True and again["outcome"] != "correct"
    # Replay item 1 after item 3 was answered.
    assert _answer(sid, ids[0], right=False)["idempotentReplay"] is True
    assert unified_results.load_store()["attempts"] == attempts
    assert unified_review.load_store() == review
    # Replaying the answered item's view is still allowed.
    assert unified_session.item(sid, ids[2], today=D1)["item"]["itemId"] == ids[2]


def test_resume_with_gaps_keeps_skipped_items_open():
    sid, ids = _session()
    _answer(sid, ids[1], right=True)
    _answer(sid, ids[3], right=True) if len(ids) > 3 else None
    resumed = unified_session.start(UNIT, "writing", today=D1)
    assert resumed["resumed"] is True and resumed["sessionId"] == sid
    assert resumed["cursor"] == 0 and resumed["done"] is False
    assert resumed["item"]["itemId"] == ids[0]
    flags = {p["itemId"]: p["answered"] for p in resumed["progress"]}
    assert flags[ids[0]] is False and flags[ids[1]] is True
    summary = unified_session.summary(session_id=sid, today=D1)["sessionSummary"]
    assert summary["done"] is False
    # Next day the session expires, as before.
    with pytest.raises(BE, match="session_expired"):
        unified_session.item(sid, ids[0], today=D2)
    with pytest.raises(BE, match="session_expired"):
        unified_session.answer(sid, ids[0], "x", today=D2)


def test_order_does_not_change_what_is_stored(tmp_path, monkeypatch):
    """Same session, same answers, different order: same attempts, outcomes and review entries."""
    monkeypatch.setattr(secrets, "token_hex", lambda n: "ab" * n)  # same session id and seed in both runs

    def run(order: list[int], root: str) -> tuple[list[dict], dict]:
        monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / root))
        sid, ids = _session()
        for pos in order:
            _answer(sid, ids[pos], right=pos == 0)
        attempts = sorted(unified_results.load_store()["attempts"], key=lambda a: a["itemId"])
        review = unified_review.load_store()
        review["entries"].sort(key=unified_review.entry_key)
        review["applied"].sort()
        return attempts, review

    n = len(_session()[1])
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "probe"))
    straight = run(list(range(n)), "a")
    shuffled = run(list(reversed(range(n))), "b")
    assert straight == shuffled
    assert straight[1]["entries"], "the wrong answers should have produced review entries"


def test_review_session_out_of_order(three_gap_items):
    sid0, ids0 = _session()
    for iid in ids0:
        _answer(sid0, iid, right=False)
    started = unified_session.review_practice("writing", today=D2)
    sid = started["sessionId"]
    ids = _ids(sid)
    assert started["unitCode"] == "review" and set(ids) == set(ids0)
    assert started["progress"][0]["itemId"] == ids[0]
    last = _answer(sid, ids[-1], right=True, day=D2)
    assert last["cursor"] == 0 and last["done"] is False
    assert unified_session.item(sid, ids[-1], today=D2)["item"]["itemId"] == ids[-1]
    with pytest.raises(BE, match="stale_item"):
        unified_session.item(sid, "i_0123456789abcdef", today=D2)
    for iid in ids[:-1]:
        out = _answer(sid, iid, right=True, day=D2)
    assert out["done"] is True
    resumed = unified_session.review_practice("writing", today=D2)
    assert resumed["sessionId"] != sid or resumed["done"]


def test_combined_sessions_are_free_and_independent():
    combo = unified_session.start_combined("ENG-T01-C01-U04", today=D1)
    r, w = combo["sessions"]["reading"], combo["sessions"]["writing"]
    r_ids, w_ids = _ids(r["sessionId"]), _ids(w["sessionId"])
    # Writing before any reading item, and writing out of order, are both allowed.
    out = _answer(w["sessionId"], w_ids[-1], right=True)
    assert out["cursor"] == 0
    _answer(r["sessionId"], r_ids[-1], right=True)
    _answer(w["sessionId"], w_ids[0], right=False)
    rep = unified_session.combined_summary(r["sessionId"], w["sessionId"], today=D1)
    assert rep["reading"]["answeredItems"] == 1 and rep["writing"]["answeredItems"] == 2
    # A reading id is still not an item of the writing session.
    with pytest.raises(BE, match="stale_item"):
        unified_session.item(w["sessionId"], r_ids[0], today=D1)
    with pytest.raises(BE, match="stale_item"):
        unified_session.answer(w["sessionId"], r_ids[0], 0, today=D1)
