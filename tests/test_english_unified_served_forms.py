"""Served forms (testing phase): only mc, gap-fill and typed short-writing are served; the rest are hidden."""

from __future__ import annotations

import json

import pytest

from english_engine import unified_items, unified_results, unified_review, unified_session
from tests.test_english_unified_free_order import _answer, _bank, _ids

D1 = "2030-06-01"
D2 = "2030-06-02"
BE = unified_session.BridgeError
DEFAULT = frozenset({"mc", "gap-fill", "short-writing"})
ALL_FORMS = frozenset(
    {"mc", "gap-fill", "matching", "structured-fields", "ordering", "edit", "short-writing", "short-writing-guided"}
)
HIDDEN_UNIT = "ENG-T01-C01-U02"  # every item in this unit is a hidden form by default


def _set_forms(monkeypatch, forms) -> None:
    monkeypatch.setattr(unified_items, "SERVED_RESPONSE_FORMS", frozenset(forms))


def _form_of(iid: str) -> str:
    return unified_items.served_form(_bank()[iid])


def test_default_switch_is_the_three_typed_forms():
    assert unified_items.SERVED_RESPONSE_FORMS == DEFAULT


def test_bank_retains_hidden_forms_and_bridge_loads_only_allowed_forms():
    bank = _bank().values()
    expected_ids = {it["itemId"] for it in bank if unified_items.served_form(it) in DEFAULT}
    _a, _f, loaded = unified_session._load_bank_context()
    assert {it["itemId"] for it in loaded} == expected_ids
    assert {unified_items.served_form(it) for it in loaded} == DEFAULT
    _a, _f, everything = unified_session._load_bank_context(all_forms=True)
    assert {it["itemId"] for it in everything} == {it["itemId"] for it in bank}
    assert {"matching", "structured-fields", "ordering", "short-writing-guided"} <= {
        unified_items.served_form(it) for it in everything
    }


def test_units_list_only_units_with_a_servable_item_and_unready_unit_is_channel_not_ready():
    rows = {u["unitCode"]: u for u in unified_session.units(today=D1)["units"]}
    assert HIDDEN_UNIT not in rows
    assert rows["ENG-T01-C01-U01"]["selectableChannels"] == ["reading", "writing"]
    for channel in ("reading", "writing"):
        with pytest.raises(BE, match="channel_not_ready"):
            unified_session.start(HIDDEN_UNIT, channel, today=D1)
    with pytest.raises(BE, match="channel_not_ready"):
        unified_session.start_combined(HIDDEN_UNIT, today=D1)
    with pytest.raises(BE, match="unknown_unit"):
        unified_session.start("ENG-T09-C09-U09", "reading", today=D1)


def test_start_and_combined_serve_only_allowed_forms():
    for row in unified_session.units(today=D1)["units"]:
        for channel in row["selectableChannels"]:
            st = unified_session.start(row["unitCode"], channel, today=D1)
            assert {_form_of(i) for i in _ids(st["sessionId"])} <= DEFAULT
            assert st["item"]["responseType"] in DEFAULT
    combo = unified_session.start_combined("ENG-T01-C01-U04", today=D2)
    for ch in ("reading", "writing"):
        assert {_form_of(i) for i in _ids(combo["sessions"][ch]["sessionId"])} <= DEFAULT


def test_free_order_still_works_with_served_forms():
    st = unified_session.start("ENG-T01-C02-U02", "writing", today=D1)
    sid, ids = st["sessionId"], _ids(st["sessionId"])
    out = _answer(sid, ids[-1], right=True)
    assert out["cursor"] == 0 and not out["done"]
    assert unified_session.item(sid, ids[-1], today=D1)["item"]["itemId"] == ids[-1]
    for iid in ids[:-1]:
        out = _answer(sid, iid, right=True)
    assert out["done"] is True


def _hidden_ids(unit: str, channel: str) -> list[str]:
    return [
        it["itemId"]
        for it in _bank().values()
        if it["unitCode"] == unit and it["skillChannel"] == channel and not unified_items.is_served(it)
    ]


def test_hidden_form_item_id_is_never_served_or_graded():
    st = unified_session.start("ENG-T01-C02-U01", "writing", today=D1)
    sid = st["sessionId"]
    hidden = _hidden_ids("ENG-T01-C02-U01", "writing")
    assert hidden
    for iid in hidden:
        with pytest.raises(BE, match="stale_item"):
            unified_session.item(sid, iid, today=D1)
        with pytest.raises(BE, match="stale_item"):
            unified_session.answer(sid, iid, 0, today=D1)
    # Malformed ids are still bad_request, and nothing was stored for the hidden items.
    with pytest.raises(BE, match="bad_request"):
        unified_session.item(sid, "nope", today=D1)
    assert unified_session.item(sid, today=D1)["sessionSummary"]["answeredItems"] == 0


def test_session_made_with_all_forms_does_not_serve_hidden_items_after_the_switch(monkeypatch):
    with monkeypatch.context() as m:
        _set_forms(m, ALL_FORMS)
        old = unified_session.start("ENG-T01-C02-U01", "writing", today=D1)
        old_ids = _ids(old["sessionId"])
        hidden_in_old = [i for i in old_ids if _form_of(i) not in DEFAULT]
        assert hidden_in_old
        # One answered hidden item is kept in results and must not crash anything later.
        _answer(old["sessionId"], hidden_in_old[0], right=False)
    for iid in hidden_in_old:
        with pytest.raises(BE, match="stale_item"):
            unified_session.item(old["sessionId"], iid, today=D1)
        with pytest.raises(BE, match="stale_item"):
            unified_session.answer(old["sessionId"], iid, 0, today=D1)
    summary = unified_session.summary(session_id=old["sessionId"], today=D1)
    assert summary["sessionSummary"]["answeredItems"] == 1
    visible_id = next(i for i in old_ids if _form_of(i) in DEFAULT)
    with pytest.raises(BE, match="stale_item"):
        unified_session.answer(old["sessionId"], visible_id, "synthetic attempt", today=D1)
    assert unified_session.summary(session_id=old["sessionId"], today=D1) == summary
    assert {a["itemId"] for a in unified_results.load_store()["attempts"]} == {hidden_in_old[0]}
    fresh = unified_session.start("ENG-T01-C02-U01", "writing", today=D1)
    assert fresh["resumed"] is False and fresh["sessionId"] != old["sessionId"]
    assert {_form_of(i) for i in _ids(fresh["sessionId"])} <= DEFAULT


def test_old_review_entries_from_hidden_forms_are_left_out_not_crashing(monkeypatch):
    with monkeypatch.context() as m:
        _set_forms(m, ALL_FORMS)
        for channel in ("reading", "writing"):
            st = unified_session.start(HIDDEN_UNIT, channel, today=D1)
            for iid in _ids(st["sessionId"]):
                _answer(st["sessionId"], iid, right=False)
        with_all = unified_session.wrong_list(unit_code=HIDDEN_UNIT, today=D2)
        due_all = unified_session.review_due(today=D2)
    assert with_all["total"] > 0 and due_all["dueCount"] > 0
    stored = unified_review.load_store()
    assert any(e["unitCode"] == HIDDEN_UNIT for e in stored["entries"])  # kept in the store
    assert unified_session.wrong_list(unit_code=HIDDEN_UNIT, today=D2)["total"] == 0
    due = unified_session.review_due(today=D2)
    assert due["dueCount"] == 0 and due["byChannel"] == {"reading": 0, "writing": 0} and due["entries"] == []
    for channel in ("reading", "writing"):
        with pytest.raises(BE, match="nothing_to_review"):
            unified_session.review_practice(channel, today=D2)
    # Flipping back restores the counts and the practice.
    with monkeypatch.context() as m:
        _set_forms(m, ALL_FORMS)
        assert unified_session.wrong_list(unit_code=HIDDEN_UNIT, today=D2)["total"] == with_all["total"]
        assert unified_session.review_practice("writing", today=D2)["mode"] == "due"


def test_review_practice_serves_only_allowed_forms():
    st = unified_session.start("ENG-T01-C02-U01", "writing", today=D1)
    for iid in _ids(st["sessionId"]):
        _answer(st["sessionId"], iid, right=False)
    started = unified_session.review_practice("writing", today=D2)
    ids = _ids(started["sessionId"])
    assert ids and {_form_of(i) for i in ids} <= DEFAULT
    assert unified_session.review_due(today=D2)["byChannel"]["writing"] >= 1


def test_review_session_resume_skips_a_session_holding_a_now_hidden_item(monkeypatch):
    with monkeypatch.context() as m:
        _set_forms(m, ALL_FORMS)
        st = unified_session.start("ENG-T01-C02-U01", "writing", today=D1)
        for iid in _ids(st["sessionId"]):
            _answer(st["sessionId"], iid, right=False)
        first = unified_session.review_practice("writing", today=D2)
        assert any(_form_of(i) not in DEFAULT for i in _ids(first["sessionId"]))
    again = unified_session.review_practice("writing", today=D2)
    assert again["resumed"] is False and again["sessionId"] != first["sessionId"]
    assert {_form_of(i) for i in _ids(again["sessionId"])} <= DEFAULT


_BANK_FORMS = {
    unified_items.served_form(it) for it in unified_items.load_reading_bank() + unified_items.load_writing_bank()
}


@pytest.mark.parametrize("form", sorted((ALL_FORMS - DEFAULT) & _BANK_FORMS))
def test_turning_a_form_back_on_restores_its_items(monkeypatch, form):
    bank = list(_bank().values())
    of_form = [it for it in bank if unified_items.served_form(it) == form]
    assert of_form, form
    _set_forms(monkeypatch, DEFAULT | {form})
    served_ids = {it["itemId"] for it in unified_items.served_only(bank)}
    assert {it["itemId"] for it in of_form} <= served_ids
    unit, channel = of_form[0]["unitCode"], of_form[0]["skillChannel"]
    st = unified_session.start(unit, channel, today=D1)
    assert set(_ids(st["sessionId"])) <= served_ids
    # the form's own item can be opened by id when it is in the session
    sid = st["sessionId"]
    for iid in _ids(sid):
        assert unified_session.item(sid, iid, today=D1)["item"]["itemId"] == iid


def test_all_forms_on_restores_todays_full_bank(monkeypatch):
    _set_forms(monkeypatch, ALL_FORMS)
    _a, _f, items = unified_session._load_bank_context()
    _a, _f, everything = unified_session._load_bank_context(all_forms=True)
    assert len(items) == len(everything)
    rows = {u["unitCode"] for u in unified_session.units(today=D1)["units"]}
    assert HIDDEN_UNIT in rows
    assert json.dumps(unified_session.start(HIDDEN_UNIT, "reading", today=D1))
