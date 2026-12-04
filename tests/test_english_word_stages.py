"""Tests for the English word-stage engine. Synthetic ids only: no words, prompts or learner data."""

import itertools
import subprocess
from pathlib import Path

import pytest

from english_engine import word_stages as ws

ROOT = Path(__file__).resolve().parents[1]
_ids = itertools.count(1)


def att(word="w_a", kind="recall", result="correct", day="2030-01-01", item=None, prompt=None, session=None, **kw):
    n = next(_ids)
    rec = {
        "attemptId": f"a{n}",
        "wordId": word,
        "itemId": item or f"i{n}",
        "promptId": prompt or f"p{n}",
        "session": session or f"s-{day}",
        "kind": kind,
        "result": result,
        "help": False,
        "date": day,
    }
    rec.update(kw)
    return rec


def store_with(*word_ids, day="2030-01-01"):
    store = ws.new_store()
    for wid in word_ids:
        assert ws.introduce_word(store, wid, day) in ("introduced", "exists")
    return store


def add(store, **kw):
    return ws.record_attempt(store, att(**kw))


def stage(store, word="w_a", **kw):
    return ws.word_status(store, word, **kw)["stage"]


def reach_stage3(store, word="w_a"):
    add(store, word=word, kind="meet", day="2030-01-01")
    add(store, word=word, kind="grasp", day="2030-01-01")
    add(store, word=word, kind="recall", day="2030-01-02")
    add(store, word=word, kind="recall", day="2030-01-03")
    assert stage(store, word) == 3


# --- mapping --------------------------------------------------------------------------------------------------------
def test_stage_mapping_to_states_and_labels():
    store = store_with("w_a")
    assert ws.word_status(store, "w_a")["state"] == "new"
    add(store, kind="meet")
    st = ws.word_status(store, "w_a")
    assert (st["stage"], st["state"], st["labels"]) == (1, "learning", [])
    reach_stage3(store)
    assert ws.word_status(store, "w_a")["state"] == "known"
    for d in ("2030-01-04", "2030-01-05", "2030-01-06"):
        add(store, kind="usage", day=d)
    st = ws.word_status(store, "w_a")
    assert (st["stage"], st["state"], st["labels"]) == (4, "known", ["usable"])
    assert st["fluent"] == ws.NOT_MEASURED


# --- exit counts: fresh items only ----------------------------------------------------------------------------------
def test_same_prompt_repeat_on_day_two_does_not_pass_stage_3():
    store = store_with("w_a")
    add(store, kind="meet")
    add(store, kind="grasp")
    add(store, kind="recall", day="2030-01-02", item="same", prompt="same-p")  # reaches stage 2 via 3 counted items?
    add(store, kind="recall", day="2030-01-03", item="same2", prompt="same-p")  # same prompt again: not fresh
    assert stage(store) < 3


def test_different_prompts_on_two_days_pass_stage_3():
    store = store_with("w_a")
    reach_stage3(store)


def test_stage_2_needs_three_items_over_two_days():
    store = store_with("w_a")
    add(store, kind="grasp", day="2030-01-01")
    add(store, kind="grasp", day="2030-01-01")
    add(store, kind="grasp", day="2030-01-01")
    assert stage(store) == 1  # all on one day
    add(store, kind="grasp", day="2030-01-02")
    assert stage(store) == 2


def test_help_and_free_sentences_never_count():
    store = store_with("w_a")
    for d in ("2030-01-01", "2030-01-02", "2030-01-03"):
        add(store, kind="grasp", day=d, help=True)
        add(store, kind="free", day=d)
    assert stage(store) == 1


def test_word_with_one_or_two_items_cannot_pass_stage_2():
    store = store_with("w_a")
    add(store, kind="grasp", day="2030-01-01")
    add(store, kind="grasp", day="2030-01-02")
    assert stage(store) == 1
    assert ws.word_status(store, "w_a")["stage"] == 1


def test_all_attempts_on_one_day_stay_stage_1():
    store = store_with("w_a")
    for _ in range(8):
        add(store, kind="recall", day="2030-01-01")
    assert stage(store) == 1


def test_stage_4_needs_three_usage_items_not_free_sentences():
    store = store_with("w_a")
    reach_stage3(store)
    add(store, kind="usage", day="2030-01-04")
    add(store, kind="usage", day="2030-01-04", item="x1")
    add(store, kind="free", day="2030-01-05")
    assert stage(store) == 3
    add(store, kind="usage", day="2030-01-05")
    assert stage(store) == 4


# --- lapse rule -----------------------------------------------------------------------------------------------------
def test_one_miss_keeps_stage_and_retests_same_day():
    store = store_with("w_a")
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10")
    st = ws.word_status(store, "w_a")
    assert st["stage"] == 3
    assert st["due"] == "2030-01-10"  # answer shown, retest later in the same session


def test_two_misses_in_one_session_do_not_drop():
    store = store_with("w_a")
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    assert stage(store) == 3


def test_two_misses_in_two_sessions_drop_one_stage():
    store = store_with("w_a")
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    add(store, kind="recall", result="miss", day="2030-01-12", session="s2")
    st = ws.word_status(store, "w_a")
    assert st["stage"] == 2 and st["drops"] == 1 and st["state"] == "learning"


def test_a_correct_answer_between_misses_clears_the_lapse():
    store = store_with("w_a")
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    add(store, kind="recall", day="2030-01-11", session="s2")
    add(store, kind="recall", result="miss", day="2030-01-12", session="s3")
    assert stage(store) == 3


def test_dropped_word_must_earn_the_stage_again_with_fresh_items():
    store = store_with("w_a")
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    add(store, kind="recall", result="miss", day="2030-01-12", session="s2")
    assert stage(store) == 2
    add(store, kind="recall", day="2030-01-13")
    assert stage(store) == 2  # one fresh item is not enough
    add(store, kind="recall", day="2030-01-14")
    assert stage(store) == 3


@pytest.mark.parametrize("result", ["spelling_slip", "valid_alternative"])
def test_slip_and_valid_alternative_never_drop(result):
    store = store_with("w_a")
    reach_stage3(store)
    for i, d in enumerate(("2030-01-10", "2030-01-12", "2030-01-14")):
        add(store, kind="recall", result=result, day=d, session=f"sx{i}")
    st = ws.word_status(store, "w_a")
    assert st["stage"] == 3 and st["drops"] == 0


def test_slow_answers_never_drop_and_speed_trials_never_lapse():
    store = store_with("w_a")
    reach_stage3(store)
    for i, d in enumerate(("2030-01-10", "2030-01-12", "2030-01-14")):
        add(store, kind="speed", result="miss", day=d, session=f"sp{i}", latencyMs=45_000)
        add(store, kind="recall", day=d, session=f"sp{i}", latencyMs=29_000, firstTry=True)
    assert stage(store) == 3


# --- schedule -------------------------------------------------------------------------------------------------------
def test_early_and_long_schedules_are_separate_provisional_constants():
    assert ws.EARLY_GAPS == (0, 1, 3)
    assert ws.LONG_GAPS == (2, 5, 17, 45)
    store = store_with("w_a")
    add(store, kind="meet", day="2030-01-01")
    assert ws.word_status(store, "w_a")["due"] == "2030-01-01"  # same day
    add(store, kind="grasp", day="2030-01-01")
    assert ws.word_status(store, "w_a")["due"] == "2030-01-02"  # +1
    add(store, kind="grasp", day="2030-01-02")
    assert ws.word_status(store, "w_a")["due"] == "2030-01-05"  # +3


def test_stage_3_and_above_use_the_long_schedule():
    store = store_with("w_a")
    reach_stage3(store)
    assert ws.word_status(store, "w_a")["due"] == "2030-01-05"  # promoted on 01-03, +2
    add(store, kind="recall", day="2030-01-05")
    assert ws.word_status(store, "w_a")["due"] == "2030-01-10"  # +5


# --- caps and order -------------------------------------------------------------------------------------------------
def test_new_word_cap_per_day():
    store = ws.new_store()
    assert ws.introduce_word(store, "w_1", "2030-01-01") == "introduced"
    assert ws.introduce_word(store, "w_2", "2030-01-01") == "introduced"
    assert ws.introduce_word(store, "w_3", "2030-01-01") == "cap"
    assert ws.introduce_word(store, "w_3", "2030-01-02") == "introduced"
    assert ws.plan_session(store, "2030-01-02", ["w_4", "w_5", "w_6"])["new"] == ["w_4"]


def test_due_cap_orders_oldest_then_weakest_then_id():
    store = ws.new_store()
    ids = [f"w_{n:02d}" for n in range(15)]
    for i, wid in enumerate(ids):
        ws.introduce_word(store, wid, f"2030-01-{1 + i // 2:02d}")
        add(store, word=wid, kind="meet", day=f"2030-01-{1 + i // 2:02d}")
    plan = ws.plan_session(store, "2030-03-01")
    assert len(plan["due"]) == ws.MAX_DUE_PER_SESSION == 12
    assert plan["due"] == ids[:12]  # oldest due first, ties by id
    assert plan["deferred"] == ids[12:]
    assert ws.plan_session(store, "2030-03-01") == plan  # deterministic


def test_weaker_stage_goes_first_on_the_same_due_date():
    store = ws.new_store()
    for wid in ("w_x", "w_y"):
        ws.introduce_word(store, wid, "2030-01-01")
    add(store, word="w_x", kind="meet", day="2030-01-01")
    reach_stage3(store, "w_y")
    st_y = ws.word_status(store, "w_y")
    add(store, word="w_x", kind="meet", day=st_y["due"])
    plan = ws.plan_session(store, "2030-06-01")
    assert plan["due"][0] == "w_x"


# --- speed ----------------------------------------------------------------------------------------------------------
def speed_store():
    store = store_with("w_a")
    ws.record_calibration(store, "dev1", 400)
    ws.record_calibration(store, "dev1", 500)
    ws.record_calibration(store, "dev1", 450)
    return store


def speed_status(store):
    return ws.word_status(store, "w_a", device="dev1")["speed"]


def test_speed_needs_three_trials_over_two_sessions():
    store = speed_store()
    for _ in range(2):
        add(store, kind="speed", latencyMs=800, firstTry=True, day="2030-01-01", session="s1", device="dev1")
    assert not speed_status(store)["measured"]
    add(store, kind="speed", latencyMs=800, firstTry=True, day="2030-01-01", session="s1", device="dev1")
    assert not speed_status(store)["measured"]  # 3 trials but only 1 session
    add(store, kind="speed", latencyMs=800, firstTry=True, day="2030-01-02", session="s2", device="dev1")
    rep = speed_status(store)
    assert rep["measured"] and rep["ok"] and rep["sessions"] == 2


def test_speed_discards_outliers_idle_and_tab_switch_and_repeats():
    store = speed_store()
    add(store, kind="speed", latencyMs=31_000, firstTry=True, session="s1", device="dev1")
    add(store, kind="speed", latencyMs=700, firstTry=True, idle=True, session="s1", device="dev1")
    add(store, kind="speed", latencyMs=700, firstTry=True, tabSwitch=True, session="s2", device="dev1")
    add(store, kind="speed", latencyMs=700, firstTry=False, session="s2", device="dev1")
    add(store, kind="speed", latencyMs=700, firstTry=True, prompt="dup", session="s1", device="dev1")
    add(store, kind="speed", latencyMs=700, firstTry=True, prompt="dup", session="s2", device="dev1")  # repeat
    rep = speed_status(store)
    assert rep["trials"] == 1 and rep["discardedTrials"] == 5 and not rep["measured"]


def test_speed_without_calibration_is_not_measured():
    store = store_with("w_a")
    for n in range(4):
        add(store, kind="speed", latencyMs=600, firstTry=True, day=f"2030-01-0{n + 1}", session=f"s{n}", device="dev1")
    assert not ws.word_status(store, "w_a", device="dev1")["speed"]["measured"]


def test_stage_5_needs_speed_and_spontaneous_use_and_never_lowers_by_speed():
    store = speed_store()
    reach_stage3(store)
    for d in ("2030-01-04", "2030-01-05", "2030-01-06"):
        add(store, kind="usage", day=d)
    st = ws.word_status(store, "w_a", device="dev1")
    assert st["stage"] == 4 and st["fluent"] == ws.NOT_MEASURED
    for n, d in enumerate(("2030-01-07", "2030-01-08", "2030-01-09")):
        add(store, kind="speed", latencyMs=700, firstTry=True, day=d, session=f"sp{n}", device="dev1")
    assert ws.word_status(store, "w_a", device="dev1")["stage"] == 4  # speed alone is not enough
    assert ws.record_spontaneous(store, "w_a", "2030-01-10", "lecture_writing") == "recorded"
    assert ws.record_spontaneous(store, "w_a", "2030-01-10", "lecture_writing") == "duplicate"  # once a day
    assert ws.word_status(store, "w_a", device="dev1")["stage"] == 4  # needs a fresh usage check after it
    add(store, kind="usage", day="2030-01-11")
    st = ws.word_status(store, "w_a", device="dev1")
    assert st["stage"] == 5 and st["labels"] == ["usable", "fluent"] and st["fluent"] == "fluent"
    for n, d in enumerate(("2030-01-12", "2030-01-13", "2030-01-14")):
        add(store, kind="speed", latencyMs=20_000, firstTry=True, day=d, session=f"slow{n}", device="dev1")
    assert ws.word_status(store, "w_a", device="dev1")["stage"] == 5  # slowness never lowers a stage


# --- records, privacy, persistence ----------------------------------------------------------------------------------
def test_records_contain_only_the_allowed_keys_and_no_free_text(tmp_path):
    store = store_with("w_a")
    add(store, kind="grasp", latencyMs=500, firstTry=True, device="dev1")
    rec = store["words"]["w_a"]["attempts"][0]
    assert set(rec) <= ws.ATTEMPT_KEYS
    assert ws.ATTEMPT_KEYS == {
        "attemptId", "wordId", "itemId", "promptId", "session", "kind", "stage", "result",
        "latencyMs", "help", "firstTry", "idle", "tabSwitch", "device", "date",
    }  # fmt: skip
    for key in ("attemptId", "wordId", "itemId", "promptId", "session"):
        assert ws.ID_RE.match(rec[key])


@pytest.mark.parametrize("extra", [{"answer": "x"}, {"text": "hello world"}, {"note": "n"}, {"promptText": "why"}])
def test_free_text_keys_are_rejected(extra):
    store = store_with("w_a")
    with pytest.raises(ValueError):
        ws.record_attempt(store, att(**extra))


@pytest.mark.parametrize("field", ["itemId", "promptId", "session", "wordId", "attemptId"])
def test_free_text_values_in_id_fields_are_rejected(field):
    store = store_with("w_a")
    with pytest.raises(ValueError):
        ws.record_attempt(store, att(**{field: "a free sentence with spaces"}))


def test_opaque_word_id_hides_the_source_id():
    wid = ws.opaque_word_id("0000aaaa-source-page-id")
    assert wid.startswith("w_") and "source" not in wid and ws.ID_RE.match(wid)
    assert wid == ws.opaque_word_id("0000aaaa-source-page-id")


def test_save_is_atomic_and_roundtrips_under_progress_english(tmp_path):
    store = store_with("w_a")
    add(store, kind="meet")
    path = ws.save_store(store)
    assert path == ws.english_dir().resolve() / "word_stages.json"
    assert not list(path.parent.glob("*.tmp"))
    assert ws.load_store() == store


def test_save_outside_progress_english_is_refused(tmp_path):
    store = store_with("w_a")
    with pytest.raises(ValueError):
        ws.save_store(store, tmp_path / "elsewhere.json")
    with pytest.raises(ValueError):
        ws.save_store(store, ws.english_dir() / ".." / "word_stages.json")
    assert not (tmp_path / "elsewhere.json").exists()


def test_save_refuses_a_store_with_free_text(tmp_path):
    store = store_with("w_a")
    store["words"]["w_a"]["attempts"].append({**att(), "answer": "text"})
    with pytest.raises(ValueError):
        ws.save_store(store)


def test_word_stage_file_is_gitignored():
    result = subprocess.run(
        ["git", "check-ignore", "-q", "progress/_english/word_stages.json"], cwd=ROOT, capture_output=True
    )
    assert result.returncode == 0


# --- adversarial probes ---------------------------------------------------------------------------------------------
def test_unknown_word_id_is_rejected_and_not_stored():
    store = store_with("w_a")
    assert ws.record_attempt(store, att(word="w_missing")) == "unknown_word"
    assert "w_missing" not in store["words"]
    assert ws.word_status(store, "w_missing") is None
    assert ws.record_spontaneous(store, "w_missing", "2030-01-01", "act") == "unknown_word"


def test_duplicate_attempt_ids_are_not_counted_twice():
    store = store_with("w_a")
    rec = att(kind="grasp", day="2030-01-01")
    assert ws.record_attempt(store, rec) == "recorded"
    assert ws.record_attempt(store, dict(rec)) == "duplicate"
    assert len(store["words"]["w_a"]["attempts"]) == 1
    # a hand-edited file with a repeated id is also counted once on replay
    store["words"]["w_a"]["attempts"].append(dict(rec))
    st = ws.word_status(store, "w_a")
    assert st["ignored"] == 1 and st["stage"] == 1


def test_clock_going_backwards_is_rejected_and_changes_nothing():
    store = store_with("w_a")
    reach_stage3(store)
    before = ws.word_status(store, "w_a")
    assert add(store, kind="recall", result="miss", day="2029-12-01") == "clock_backwards"
    assert add(store, kind="recall", result="miss", day="2029-12-02", session="other") == "clock_backwards"
    assert ws.word_status(store, "w_a") == before


def test_hand_edited_out_of_order_dates_are_replayed_chronologically():
    store = store_with("w_a")
    attempts = [att(kind="grasp", day=d) for d in ("2030-01-03", "2030-01-01", "2030-01-02", "2030-01-01")]
    store["words"]["w_a"]["attempts"] = attempts
    assert ws.word_status(store, "w_a")["stage"] == 2


def test_invalid_dates_and_enums_are_rejected():
    store = store_with("w_a")
    for bad in ({"date": "not-a-date"}, {"kind": "essay"}, {"result": "maybe"}, {"latencyMs": -1}, {"help": "no"}):
        with pytest.raises(ValueError):
            ws.record_attempt(store, att(**bad))
