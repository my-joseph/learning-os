"""Tests for the English word-stage engine. Synthetic ids only: no words, prompts or learner data."""

import inspect
import itertools
import subprocess
from pathlib import Path

import pytest

from english_engine import word_stages as ws

ROOT = Path(__file__).resolve().parents[1]
_counter = itertools.count(1)


def oid(field, name):
    return ws.opaque_id(field, name)


WA, WX, WY = (oid("wordId", n) for n in ("a", "x", "y"))
DEV1, DEV2 = oid("device", "dev1"), oid("device", "dev2")


def att(word=WA, kind="recall", result="correct", day="2030-01-01", item=None, prompt=None, session=None, **kw):
    n = next(_counter)
    rec = {
        "attemptId": oid("attemptId", f"a{n}"),
        "wordId": word,
        "itemId": oid("itemId", item or f"i{n}"),
        "promptId": oid("promptId", prompt or f"p{n}"),
        "session": oid("session", session or f"s-{day}"),
        "kind": kind,
        "result": result,
        "help": False,
        "date": day,
    }
    if "device" in kw:
        kw["device"] = oid("device", kw["device"])
    rec.update(kw)
    return rec


def store_with(*word_ids, day="2030-01-01"):
    store = ws.new_store()
    for wid in word_ids:
        assert ws.introduce_word(store, wid, day) in ("introduced", "exists")
    return store


def add(store, **kw):
    return ws.record_attempt(store, att(**kw))


def stage(store, word=WA):
    return ws.word_status(store, word)["stage"]


def reach_stage3(store, word=WA):
    add(store, word=word, kind="meet", day="2030-01-01")
    add(store, word=word, kind="grasp", day="2030-01-01")
    add(store, word=word, kind="recall", day="2030-01-02")
    add(store, word=word, kind="recall", day="2030-01-03")
    assert stage(store, word) == 3


def reach_stage4(store, word=WA):
    reach_stage3(store, word)
    for d in ("2030-01-04", "2030-01-05", "2030-01-06"):
        add(store, word=word, kind="usage", day=d)
    assert stage(store, word) == 4


# --- mapping --------------------------------------------------------------------------------------------------------
def test_stage_mapping_to_states_and_labels():
    store = store_with(WA)
    assert ws.word_status(store, WA)["state"] == "new"
    add(store, kind="meet")
    st = ws.word_status(store, WA)
    assert (st["stage"], st["state"], st["labels"]) == (1, "learning", [])
    reach_stage3(store)
    assert ws.word_status(store, WA)["state"] == "known"
    reach_stage4(ws.new_store() | {"words": store["words"]})
    st = ws.word_status(store, WA)
    assert (st["stage"], st["state"], st["labels"]) == (4, "known", ["usable"])
    assert st["fluent"] == ws.NOT_MEASURED


# --- exit counts: fresh items only ----------------------------------------------------------------------------------
def test_same_prompt_repeat_on_day_two_does_not_pass_stage_3():
    store = store_with(WA)
    add(store, kind="meet")
    add(store, kind="grasp")
    add(store, kind="recall", day="2030-01-02", item="one", prompt="same-p")
    add(store, kind="recall", day="2030-01-03", item="two", prompt="same-p")  # same prompt again: not fresh
    assert stage(store) < 3


def test_different_prompts_on_two_days_pass_stage_3():
    reach_stage3(store_with(WA))


def test_recall_needs_a_different_item_on_each_of_two_days():
    store = store_with(WA)
    add(store, kind="meet", day="2030-01-01")
    add(store, kind="grasp", day="2030-01-01")
    add(store, kind="grasp", day="2030-01-01")
    add(store, kind="grasp", day="2030-01-02")
    assert stage(store) == 2
    add(store, kind="recall", day="2030-01-03", item="A", prompt="pa1")
    add(store, kind="recall", day="2030-01-03", item="B", prompt="pb1")
    add(store, kind="recall", day="2030-01-04", item="A", prompt="pa2")  # item A again on day 2: not fresh
    assert stage(store) == 2
    add(store, kind="recall", day="2030-01-04", item="C", prompt="pc1")
    assert stage(store) == 3


def test_stage_2_needs_three_items_over_two_days_and_is_due_next_day():
    store = store_with(WA)
    for _ in range(3):
        add(store, kind="grasp", day="2030-01-01")
    assert stage(store) == 1  # all on one day
    add(store, kind="grasp", day="2030-01-02")
    st = ws.word_status(store, WA)
    assert st["stage"] == 2
    assert st["due"] == "2030-01-03"  # +1 day from the day stage 2 was reached, not the same day


def test_help_and_free_sentences_never_count():
    store = store_with(WA)
    for d in ("2030-01-01", "2030-01-02", "2030-01-03"):
        add(store, kind="grasp", day=d, help=True)
        add(store, kind="free", day=d)
    assert stage(store) == 1


def test_word_with_one_or_two_items_cannot_pass_stage_2():
    store = store_with(WA)
    add(store, kind="grasp", day="2030-01-01")
    add(store, kind="grasp", day="2030-01-02")
    assert stage(store) == 1


def test_all_attempts_on_one_day_stay_stage_1():
    store = store_with(WA)
    for _ in range(8):
        add(store, kind="recall", day="2030-01-01")
    assert stage(store) == 1


def test_stage_4_needs_three_usage_items_not_free_sentences():
    store = store_with(WA)
    reach_stage3(store)
    add(store, kind="usage", day="2030-01-04")
    add(store, kind="usage", day="2030-01-04")
    add(store, kind="free", day="2030-01-05")
    assert stage(store) == 3
    add(store, kind="usage", day="2030-01-05")
    assert stage(store) == 4


# --- lapse rule -----------------------------------------------------------------------------------------------------
def test_one_miss_keeps_stage_and_retests_same_day():
    store = store_with(WA)
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10")
    st = ws.word_status(store, WA)
    assert st["stage"] == 3
    assert st["due"] == "2030-01-10"  # answer shown, retest later in the same session


def test_two_misses_in_one_session_do_not_drop():
    store = store_with(WA)
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    assert stage(store) == 3


def test_two_misses_on_two_days_drop_one_stage():
    store = store_with(WA)
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    add(store, kind="recall", result="miss", day="2030-01-12", session="s2")
    st = ws.word_status(store, WA)
    assert st["stage"] == 2 and st["drops"] == 1 and st["state"] == "learning"


def test_a_reload_on_the_same_day_is_not_a_second_lapse_session():
    """Studio makes a new session token on every page load: a miss, a reload and a second miss on a fresh item the same
    local day must not drop the word (only separate local days count)."""
    store = store_with(WA)
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="before-reload")
    add(store, kind="recall", result="miss", day="2030-01-10", session="after-reload")
    st = ws.word_status(store, WA)
    assert st["stage"] == 3 and st["drops"] == 0
    add(store, kind="recall", result="miss", day="2030-01-11", session="next-day")
    st = ws.word_status(store, WA)
    assert st["stage"] == 2 and st["drops"] == 1


def test_a_correct_answer_on_the_same_day_as_a_miss_does_not_clear_it():
    store = store_with(WA)
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    add(store, kind="recall", day="2030-01-10", session="s2")  # fresh item, another session, same day
    add(store, kind="recall", result="miss", day="2030-01-12", session="s3")
    assert ws.word_status(store, WA)["drops"] == 1


def test_a_correct_answer_on_a_later_day_clears_the_lapse():
    store = store_with(WA)
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1")
    add(store, kind="recall", day="2030-01-11", session="s2")
    add(store, kind="recall", result="miss", day="2030-01-12", session="s3")
    assert stage(store) == 3


def test_misses_each_followed_by_a_same_session_correct_still_drop():
    store = store_with(WA)
    reach_stage3(store)
    for n, day in enumerate(("2030-01-10", "2030-01-12")):
        add(store, kind="recall", result="miss", day=day, session=f"m{n}")
        add(store, kind="recall", day=day, session=f"m{n}")  # different item, same session as the miss
    st = ws.word_status(store, WA)
    assert st["drops"] == 1 and st["stage"] == 2  # a same-session correct does not clear the earlier miss


def test_dropped_word_must_earn_the_stage_again_with_fresh_items():
    store = store_with(WA)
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
    store = store_with(WA)
    reach_stage3(store)
    for i, d in enumerate(("2030-01-10", "2030-01-12", "2030-01-14")):
        add(store, kind="recall", result=result, day=d, session=f"sx{i}")
    st = ws.word_status(store, WA)
    assert st["stage"] == 3 and st["drops"] == 0


def test_slow_answers_never_drop_and_speed_trials_never_lapse():
    store = store_with(WA)
    reach_stage3(store)
    for i, d in enumerate(("2030-01-10", "2030-01-12", "2030-01-14")):
        add(store, kind="speed", result="miss", day=d, session=f"sp{i}", latencyMs=45_000)
        add(store, kind="recall", day=d, session=f"sp{i}", latencyMs=29_000, firstTry=True)
    assert stage(store) == 3


# --- schedule -------------------------------------------------------------------------------------------------------
def test_early_and_long_schedules_are_separate_provisional_constants():
    assert ws.EARLY_GAPS == (0, 1, 3)
    assert ws.LONG_GAPS == (2, 5, 17, 45)
    store = store_with(WA)
    add(store, kind="meet", day="2030-01-01")
    assert ws.word_status(store, WA)["due"] == "2030-01-01"  # same day
    add(store, kind="grasp", day="2030-01-01")
    assert ws.word_status(store, WA)["due"] == "2030-01-02"  # +1
    add(store, kind="grasp", day="2030-01-02")
    assert ws.word_status(store, WA)["due"] == "2030-01-05"  # +3


def test_stage_3_and_above_use_the_long_schedule():
    store = store_with(WA)
    reach_stage3(store)
    assert ws.word_status(store, WA)["due"] == "2030-01-05"  # promoted on 01-03, +2
    add(store, kind="recall", day="2030-01-05")
    assert ws.word_status(store, WA)["due"] == "2030-01-10"  # +5


def test_correct_retest_after_a_miss_moves_the_shortened_interval_on():
    store = store_with(WA)
    reach_stage3(store)
    add(store, kind="recall", result="miss", day="2030-01-10", session="s1", item="m1", prompt="m1")
    add(store, kind="recall", day="2030-01-10", session="s1", item="m1", prompt="m1b")  # same item retested
    assert ws.word_status(store, WA)["due"] > "2030-01-10"
    assert stage(store) == 3


# --- caps and order -------------------------------------------------------------------------------------------------
def test_new_word_cap_per_day():
    store = ws.new_store()
    w1, w2, w3, w4, w5, w6 = (oid("wordId", f"n{i}") for i in range(1, 7))
    assert ws.introduce_word(store, w1, "2030-01-01") == "introduced"
    assert ws.introduce_word(store, w2, "2030-01-01") == "introduced"
    assert ws.introduce_word(store, w3, "2030-01-01") == "cap"
    assert ws.introduce_word(store, w3, "2030-01-02") == "introduced"
    assert ws.plan_session(store, "2030-01-02", [w4, w5, w6])["new"] == [w4]


def test_due_cap_is_in_items_ordered_oldest_then_weakest_then_id():
    store = ws.new_store()
    ids = sorted(oid("wordId", f"d{n}") for n in range(15))
    for i, wid in enumerate(ids):
        day = f"2030-01-{1 + i // 2:02d}"
        ws.introduce_word(store, wid, day)
        add(store, word=wid, kind="meet", day=day)
    plan = ws.plan_session(store, "2030-03-01")
    assert ws.MAX_DUE_ITEMS_PER_SESSION == 12 and len(plan["due"]) == 12
    got = [i["wordId"] for i in plan["due"]]
    by_due = sorted(ids, key=lambda w: (ws.word_status(store, w)["due"], w))
    assert got == by_due[:12]
    assert [i["wordId"] for i in plan["deferred"]] == by_due[12:]
    assert ws.plan_session(store, "2030-03-01") == plan  # deterministic


def test_cap_counts_items_when_a_word_needs_several():
    store = ws.new_store()
    for n in range(3):
        wid = oid("wordId", f"m{n}")
        ws.introduce_word(store, wid, f"2030-01-0{n + 1}")
        add(store, word=wid, kind="meet", day=f"2030-01-0{n + 1}")
    ids = sorted(store["words"], key=lambda w: store["words"][w]["introduced"])
    plan = ws.plan_session(store, "2030-03-01", items_per_word={ids[0]: 8, ids[1]: 8, ids[2]: 8})
    assert len(plan["due"]) == 12 and len(plan["deferred"]) == 12
    assert [i["wordId"] for i in plan["due"][:8]] == [ids[0]] * 8


def test_weaker_stage_goes_first_on_the_same_due_date():
    store = ws.new_store()
    for wid in (WX, WY):
        ws.introduce_word(store, wid, "2030-01-01")
    reach_stage3(store, WY)
    add(store, word=WX, kind="meet", day=ws.word_status(store, WY)["due"])
    plan = ws.plan_session(store, "2030-06-01")
    assert plan["due"][0]["wordId"] == WX


# --- speed ----------------------------------------------------------------------------------------------------------
def calibrate(store, device=DEV1, values=(400, 500, 450)):
    for n, ms in enumerate(values):
        ws.record_calibration(store, device, ms, f"2030-01-0{n + 1}")


def stage4_store():
    store = store_with(WA)
    reach_stage4(store)
    calibrate(store)
    return store


def speed(store, latency, day, session, device="dev1", **kw):
    return add(store, kind="speed", latencyMs=latency, firstTry=True, day=day, session=session, device=device, **kw)


def speed_report(store):
    return ws.word_status(store, WA)["speed"]


def test_speed_needs_three_trials_over_two_sessions():
    store = stage4_store()
    speed(store, 800, "2030-02-01", "s1")
    speed(store, 800, "2030-02-01", "s1")
    assert not speed_report(store)["measured"]
    speed(store, 800, "2030-02-01", "s1")
    assert not speed_report(store)["measured"]  # 3 trials but only 1 session
    speed(store, 800, "2030-02-02", "s2")
    rep = speed_report(store)
    assert rep["measured"] and rep["ok"] and rep["sessions"] == 2


def test_speed_discards_outliers_idle_and_tab_switch_and_repeats():
    store = stage4_store()
    speed(store, 31_000, "2030-02-01", "s1")
    speed(store, 700, "2030-02-01", "s1", idle=True)
    speed(store, 700, "2030-02-02", "s2", tabSwitch=True)
    add(store, kind="speed", latencyMs=700, firstTry=False, day="2030-02-02", session="s2", device="dev1")
    add(store, kind="speed", latencyMs=700, firstTry=True, prompt="dup", day="2030-02-02", session="s1", device="dev1")
    add(store, kind="speed", latencyMs=700, firstTry=True, prompt="dup", day="2030-02-03", session="s2", device="dev1")
    rep = speed_report(store)
    assert rep["trials"] == 1 and rep["discardedTrials"] == 5 and not rep["measured"]


def test_speed_ratio_uses_each_trials_own_device_baseline():
    store = stage4_store()
    calibrate(store, DEV2, (1000, 1000, 1000))  # a slow device: its trials are judged against 1000 ms
    speed(store, 800, "2030-02-01", "s1", device="dev1")  # 800/450 = 1.78
    speed(store, 2400, "2030-02-02", "s2", device="dev2")  # 2400/1000 = 2.4
    speed(store, 2900, "2030-02-03", "s3", device="dev2")  # 2.9
    rep = speed_report(store)
    assert rep["measured"] and rep["ok"] and rep["ratio"] == 2.4  # median of ratios, not a pooled latency
    assert [t["ratio"] for t in rep["trend"]] == [1.78, 2.4, 2.9]  # data kept for a later "getting faster" view


def test_trial_from_a_device_without_baseline_is_not_counted():
    store = stage4_store()
    speed(store, 800, "2030-02-01", "s1", device="dev1")
    speed(store, 800, "2030-02-02", "s2", device="dev1")
    speed(store, 800, "2030-02-03", "s3", device="dev2")  # dev2 has no calibration
    rep = speed_report(store)
    assert rep["trials"] == 2 and not rep["measured"]


def test_status_does_not_depend_on_a_device_argument():
    assert "device" not in inspect.signature(ws.word_status).parameters
    assert "device" not in inspect.signature(ws.plan_session).parameters
    store = stage4_store()
    assert stage(store) == 4
    other = stage4_store()
    other["calibration"] = {}  # no baselines at all: speed is "not measured", the stage is unchanged
    assert stage(other) == 4
    assert ws.plan_session(store, "2030-06-01") == ws.plan_session(other, "2030-06-01")


def test_speed_trials_before_stage_4_do_not_count():
    store = store_with(WA)
    reach_stage3(store)
    calibrate(store)
    for n, d in enumerate(("2030-01-04", "2030-01-05", "2030-01-06")):
        speed(store, 600, d, f"early{n}")
    assert speed_report(store)["trials"] == 0
    add(store, kind="usage", day="2030-01-07")
    add(store, kind="usage", day="2030-01-08")
    add(store, kind="usage", day="2030-01-09")
    assert stage(store) == 4
    assert speed_report(store)["trials"] == 0  # the early ones stay uncounted


def test_a_drop_resets_speed_trials():
    store = stage4_store()
    for n, d in enumerate(("2030-02-01", "2030-02-02", "2030-02-03")):
        speed(store, 600, d, f"r{n}")
    assert speed_report(store)["measured"]
    add(store, kind="usage", result="miss", day="2030-02-04", session="l1")
    add(store, kind="usage", result="miss", day="2030-02-05", session="l2")
    st = ws.word_status(store, WA)
    assert st["stage"] == 3 and st["speed"]["trials"] == 0


def test_stage_5_needs_speed_and_spontaneous_use_and_never_lowers_by_speed():
    store = stage4_store()
    st = ws.word_status(store, WA)
    assert st["stage"] == 4 and st["fluent"] == ws.NOT_MEASURED
    for n, d in enumerate(("2030-01-07", "2030-01-08", "2030-01-09")):
        speed(store, 700, d, f"sp{n}")
    assert stage(store) == 4  # speed alone is not enough
    assert ws.record_spontaneous(store, WA, "2030-01-10", "lecture_writing") == "recorded"
    assert ws.record_spontaneous(store, WA, "2030-01-10", "lecture_writing") == "duplicate"  # once a day
    assert stage(store) == 4  # needs a fresh usage check after it
    add(store, kind="usage", day="2030-01-11")
    st = ws.word_status(store, WA)
    assert st["stage"] == 5 and st["labels"] == ["usable", "fluent"] and st["fluent"] == "fluent"
    for n, d in enumerate(("2030-01-12", "2030-01-13", "2030-01-14")):
        speed(store, 20_000, d, f"slow{n}")
    assert stage(store) == 5  # slowness never lowers a stage


# --- records, privacy, persistence ----------------------------------------------------------------------------------
def test_records_contain_only_the_allowed_keys_and_no_free_text():
    store = store_with(WA)
    add(store, kind="grasp", latencyMs=500, firstTry=True, device="dev1")
    rec = store["words"][WA]["attempts"][0]
    assert set(rec) <= ws.ATTEMPT_KEYS
    assert ws.ATTEMPT_KEYS == {
        "attemptId", "wordId", "itemId", "promptId", "session", "kind", "stage", "result",
        "latencyMs", "help", "firstTry", "idle", "tabSwitch", "device", "date",
    }  # fmt: skip
    for key, pattern in ws.ID_PATTERNS.items():
        if key in rec:
            assert pattern.match(rec[key])


@pytest.mark.parametrize("extra", [{"answer": "x"}, {"text": "hello world"}, {"note": "n"}, {"promptText": "why"}])
def test_free_text_keys_are_rejected(extra):
    store = store_with(WA)
    with pytest.raises(ValueError):
        ws.record_attempt(store, att(**extra))


@pytest.mark.parametrize("field", ["itemId", "promptId", "session", "wordId", "attemptId"])
@pytest.mark.parametrize("value", ["a free sentence with spaces", "word", "w_notahexvalue1234", "i_" + "a" * 15])
def test_raw_text_and_malformed_values_in_id_fields_are_rejected(field, value):
    store = store_with(WA)
    rec = att()
    rec[field] = value  # bypass att() hashing: this is a raw value reaching the store
    with pytest.raises(ValueError):
        ws.record_attempt(store, rec)


def test_a_raw_word_cannot_be_a_word_id():
    store = ws.new_store()
    with pytest.raises(ValueError):
        ws.introduce_word(store, "reluctant", "2030-01-01")
    with pytest.raises(ValueError):
        ws.introduce_word(store, "w_reluctant", "2030-01-01")
    with pytest.raises(ValueError):
        ws.record_calibration(store, "my-laptop", 400, "2030-01-01")


def test_opaque_word_id_hides_the_source_id():
    wid = ws.opaque_word_id("0000aaaa-source-page-id")
    assert ws.ID_PATTERNS["wordId"].match(wid) and "source" not in wid
    assert wid == ws.opaque_word_id("0000aaaa-source-page-id")
    assert ws.opaque_id("itemId", "x") != ws.opaque_id("promptId", "x")


def test_save_is_atomic_and_roundtrips_under_progress_english():
    store = store_with(WA)
    add(store, kind="meet")
    calibrate(store)
    path = ws.save_store(store)
    assert path == ws.english_dir().resolve() / "word_stages.json"
    assert not list(path.parent.glob("*.tmp"))
    assert ws.load_store() == store


def test_save_outside_progress_english_is_refused(tmp_path):
    store = store_with(WA)
    with pytest.raises(ValueError):
        ws.save_store(store, tmp_path / "elsewhere.json")
    with pytest.raises(ValueError):
        ws.save_store(store, ws.english_dir() / ".." / "word_stages.json")
    assert not (tmp_path / "elsewhere.json").exists()


def test_save_refuses_a_store_with_free_text():
    store = store_with(WA)
    store["words"][WA]["attempts"].append({**att(), "answer": "text"})
    with pytest.raises(ValueError):
        ws.save_store(store)


def test_word_stage_file_is_gitignored():
    result = subprocess.run(
        ["git", "check-ignore", "-q", "progress/_english/word_stages.json"], cwd=ROOT, capture_output=True
    )
    assert result.returncode == 0


# --- adversarial probes ---------------------------------------------------------------------------------------------
def test_unknown_word_id_is_rejected_and_not_stored():
    store = store_with(WA)
    missing = oid("wordId", "missing")
    assert ws.record_attempt(store, att(word=missing)) == "unknown_word"
    assert missing not in store["words"]
    assert ws.word_status(store, missing) is None
    assert ws.record_spontaneous(store, missing, "2030-01-01", "act") == "unknown_word"


def test_duplicate_attempt_ids_are_not_counted_twice():
    store = store_with(WA)
    rec = att(kind="grasp", day="2030-01-01")
    assert ws.record_attempt(store, rec) == "recorded"
    assert ws.record_attempt(store, dict(rec)) == "duplicate"
    assert len(store["words"][WA]["attempts"]) == 1
    store["words"][WA]["attempts"].append(dict(rec))  # a hand-edited file with a repeated id counts once on replay
    st = ws.word_status(store, WA)
    assert st["ignored"] == 1 and st["stage"] == 1


def test_clock_going_backwards_is_rejected_and_changes_nothing():
    store = store_with(WA)
    reach_stage3(store)
    before = ws.word_status(store, WA)
    assert add(store, kind="recall", result="miss", day="2029-12-01") == "clock_backwards"
    assert add(store, kind="recall", result="miss", day="2029-12-02", session="other") == "clock_backwards"
    assert ws.word_status(store, WA) == before


def test_hand_edited_out_of_order_dates_are_replayed_chronologically():
    store = store_with(WA)
    store["words"][WA]["attempts"] = [
        att(kind="grasp", day=d) for d in ("2030-01-03", "2030-01-01", "2030-01-02", "2030-01-01")
    ]
    assert ws.word_status(store, WA)["stage"] == 2


def test_invalid_dates_and_enums_are_rejected():
    store = store_with(WA)
    for bad in ({"date": "not-a-date"}, {"kind": "essay"}, {"result": "maybe"}, {"latencyMs": -1}, {"help": "no"}):
        with pytest.raises(ValueError):
            ws.record_attempt(store, att(**bad))
