"""Tests for English unified practice results store (Step 4a). Synthetic data only: no model, no network."""

from __future__ import annotations

import copy
import inspect
import json
import os
import subprocess
from pathlib import Path

import pytest

from english_engine import archetype_vault, progress_files, skill_channels
from english_engine import unified_results as ur
from english_engine import word_stages as ws

SALT = bytes.fromhex("11" * 32)
SALT2 = bytes.fromhex("22" * 32)

SYN_FORMATS = {
    "syn-mc": {"responseType": "mc", "checkMode": "auto-exact", "skillChannel": "reading"},
    "syn-gap": {"responseType": "gap-fill", "checkMode": "auto-exact", "skillChannel": "writing"},
    "syn-mini": {"responseType": "short-writing", "checkMode": "self-check", "skillChannel": "writing"},
    "syn-listen": {"responseType": "mc", "checkMode": "auto-exact", "skillChannel": "listening"},
    "syn-speak": {"responseType": "short-writing", "checkMode": "self-check", "skillChannel": "speaking"},
}

SYN_ARCH = {
    "archetypeKey": "syn-arch-one",
    "unitCode": "ENG-T01-C01-U04",
    "status": "reviewed",
    "errorPatterns": [
        {"trapTag": "syn-trap-a"},
        {"trapTag": "syn-trap-b"},
    ],
    "formats": [
        {"formatId": "syn-mc", "role": "recognise", "content": "grammar"},
        {"formatId": "syn-gap", "role": "produce", "content": "vocabulary"},
        {"formatId": "syn-mini", "role": "use", "content": "grammar"},
        {"formatId": "syn-listen", "role": "recognise", "content": "grammar"},
        {"formatId": "syn-speak", "role": "use", "content": "vocabulary"},
    ],
}

SYN_RETIRED_ARCH = {
    "archetypeKey": "syn-arch-retired",
    "unitCode": "ENG-T01-C01-U04",
    "status": "retired",
    "errorPatterns": [{"trapTag": "syn-trap-old"}],
    "formats": [{"formatId": "syn-mc", "role": "recognise", "content": "grammar"}],
}

SYN_ARCHS = {
    SYN_ARCH["archetypeKey"]: SYN_ARCH,
    SYN_RETIRED_ARCH["archetypeKey"]: SYN_RETIRED_ARCH,
}


def sid(n: int) -> str:
    return ws.opaque_id("session", f"syn-session-{n}")


def iid(n: int) -> str:
    return ur.make_public_item_id("syn-arch-one", "syn-mc", f"v{n}")


def wid(n: int) -> str:
    return ws.opaque_word_id(f"syn-word-{n}")


def make_attempt(
    n: int = 1,
    *,
    session_num: int = 1,
    item_num: int | None = None,
    date_str: str = "2030-03-10",
    unit_code: str = "ENG-T01-C01-U04",
    archetype_key: str = "syn-arch-one",
    format_id: str = "syn-mc",
    content: str = "grammar",
    skill_channel: str = "reading",
    role: str = "recognise",
    outcome: str = "correct",
    include_attempt_id: bool = True,
    **extra: object,
) -> dict:
    s_val = sid(session_num)
    i_val = iid(n if item_num is None else item_num)
    rec: dict = {
        "sessionId": s_val,
        "itemId": i_val,
        "date": date_str,
        "unitCode": unit_code,
        "archetypeKey": archetype_key,
        "formatId": format_id,
        "content": content,
        "skillChannel": skill_channel,
        "role": role,
        "outcome": outcome,
    }
    if include_attempt_id:
        rec["attemptId"] = ur.make_attempt_id(s_val, i_val)
    rec.update(extra)
    return rec


def all_true_checks() -> dict[str, bool]:
    return {k: True for k in ur.FORM_CHECK_KEYS}


# --- Shape validation -------------------------------------------------------------------------------------------------
def test_shape_valid_all_four_outcomes_and_optional_fields():
    correct = make_attempt(1, outcome="correct", wordId=wid(1), unitCode="cross-unit")
    incorrect_with_trap = make_attempt(2, outcome="incorrect", trapTag="syn-trap-a")
    incorrect_no_trap = make_attempt(3, outcome="incorrect")
    form_checked = make_attempt(
        4,
        format_id="syn-mini",
        skill_channel="writing",
        role="use",
        outcome="form_checked",
        checks=all_true_checks(),
    )
    self_checked = make_attempt(
        5,
        format_id="syn-mini",
        skill_channel="writing",
        role="use",
        outcome="self_checked",
    )

    for rec in (correct, incorrect_with_trap, incorrect_no_trap, form_checked, self_checked):
        before = copy.deepcopy(rec)
        ur.validate_attempt_shape(rec)
        assert rec == before

    store = ur.new_store()
    store["attempts"] = [correct, incorrect_with_trap, incorrect_no_trap, form_checked, self_checked]
    before_store = copy.deepcopy(store)
    ur.validate_store(store)
    assert store == before_store


@pytest.mark.parametrize(
    "mutator",
    [
        lambda r: r.update(extraField="nope"),
        lambda r: r.pop("outcome"),
        lambda r: r.pop("attemptId"),
        lambda r: r.update(attemptId="bad"),
        lambda r: r.update(attemptId=ur.make_attempt_id(sid(99), iid(99))),
        lambda r: r.update(sessionId="s_short"),
        lambda r: r.update(itemId="w_0123456789abcdef"),
        lambda r: r.update(wordId="plain-word"),
        lambda r: r.update(date="2030-02-30"),
        lambda r: r.update(date="2030-01-01\n"),
        lambda r: r.update(date=20300101),
        lambda r: r.update(unitCode="MTH-T01-C01-U01"),
        lambda r: r.update(unitCode="ENG-T01-C01-U04\n"),
        lambda r: r.update(archetypeKey="Bad_Key"),
        lambda r: r.update(archetypeKey="a" * 121),
        lambda r: r.update(formatId="-bad"),
        lambda r: r.update(content="listening"),
        lambda r: r.update(skillChannel="vocab"),
        lambda r: r.update(role="speak"),
        lambda r: r.update(outcome="skipped"),
        lambda r: r.update(outcome="correct", trapTag="syn-trap-a"),
        lambda r: r.update(outcome="form_checked", checks=all_true_checks(), trapTag="syn-trap-a"),
        lambda r: r.update(outcome="self_checked", trapTag="syn-trap-a"),
        lambda r: r.update(outcome="incorrect", trapTag="Bad_Trap"),
        lambda r: r.update(outcome="incorrect", trapTag=None),
        lambda r: r.update(outcome="correct", checks=all_true_checks()),
        lambda r: r.update(outcome="incorrect", checks=all_true_checks()),
        lambda r: r.update(outcome="self_checked", checks=all_true_checks()),
        lambda r: r.update(outcome="form_checked"),  # missing checks
        lambda r: r.update(outcome="form_checked", checks={"containsWord": True}),
        lambda r: r.update(outcome="form_checked", checks={**all_true_checks(), "extra": True}),
        lambda r: r.update(outcome="form_checked", checks={**all_true_checks(), "english": 1}),
        lambda r: r.update(outcome="form_checked", checks={**all_true_checks(), "wordCount": 0}),
    ],
)
def test_shape_negative_cases(mutator):
    rec = make_attempt(1)
    mutator(rec)
    with pytest.raises(ValueError):
        ur.validate_attempt_shape(rec)


def test_store_shape_negative_cases_including_bool_and_duplicate_ids():
    valid_rec = make_attempt(1)

    def bad_store(**overrides):
        s = ur.new_store()
        s.update(overrides)
        return s

    bad_stores = [
        [],
        {"version": 1, "attempts": []},
        {**ur.new_store(), "extra": 1},
        bad_store(version=True),
        bad_store(version=2),
        bad_store(attempts={}),
        bad_store(attempts=[valid_rec, copy.deepcopy(valid_rec)]),
        bad_store(compacted={}),
        bad_store(compacted={"byAxis": {}, "byArchetypeChannel": {}, "extra": {}}),
        bad_store(
            compacted={
                "byAxis": {
                    "grammar:reading": {
                        "gradedCorrect": True,  # bool rejected for int counter
                        "gradedTotal": 1,
                        "formChecked": 0,
                        "formPassed": 0,
                        "selfChecked": 0,
                    }
                },
                "byArchetypeChannel": {},
            }
        ),
        bad_store(
            compacted={
                "byAxis": {
                    "grammar:reading": {
                        "gradedCorrect": 2,
                        "gradedTotal": 1,
                        "formChecked": 0,
                        "formPassed": 0,
                        "selfChecked": 0,
                    }
                },
                "byArchetypeChannel": {},
            }
        ),
        bad_store(
            compacted={
                "byAxis": {
                    "grammar:reading": {
                        "gradedCorrect": 0,
                        "gradedTotal": 0,
                        "formChecked": 1,
                        "formPassed": 2,
                        "selfChecked": 0,
                    }
                },
                "byArchetypeChannel": {},
            }
        ),
        bad_store(
            compacted={
                "byAxis": {
                    "bad:reading": {
                        "gradedCorrect": 0,
                        "gradedTotal": 0,
                        "formChecked": 0,
                        "formPassed": 0,
                        "selfChecked": 0,
                    }
                },
                "byArchetypeChannel": {},
            }
        ),
        bad_store(
            compacted={
                "byAxis": {},
                "byArchetypeChannel": {
                    "syn-arch-one:reading": {
                        "gradedCorrect": 0,
                        "gradedTotal": 1,
                        "formChecked": 0,
                        "formPassed": 0,
                        "selfChecked": 0,
                        "trapCounts": {"syn-trap-a": 0},  # must be positive int
                    }
                },
            }
        ),
        bad_store(
            compacted={
                "byAxis": {},
                "byArchetypeChannel": {
                    "syn-arch-one:reading": {
                        "gradedCorrect": 0,
                        "gradedTotal": 1,
                        "formChecked": 0,
                        "formPassed": 0,
                        "selfChecked": 0,
                        "trapCounts": {"syn-trap-a": True},  # bool rejected
                    }
                },
            }
        ),
        bad_store(
            compacted={
                "byAxis": {},
                "byArchetypeChannel": {
                    "Bad_Slug:reading": {
                        "gradedCorrect": 0,
                        "gradedTotal": 0,
                        "formChecked": 0,
                        "formPassed": 0,
                        "selfChecked": 0,
                        "trapCounts": {},
                    }
                },
            }
        ),
    ]
    for bad in bad_stores:
        with pytest.raises(ValueError):
            ur.validate_store(bad)


def test_error_messages_never_echo_input_values():
    secret = "zorpsecretvalue"
    bad_slug = "Zorp$secretvalue"
    errors: list[str] = []

    bad_records = [
        {**make_attempt(1), secret: 1},
        {**make_attempt(1), "archetypeKey": bad_slug},
        {**make_attempt(1), "formatId": bad_slug},
        {**make_attempt(1), "unitCode": secret},
        {**make_attempt(1), "date": f"2030-01-01 {secret}"},
        {**make_attempt(1), "outcome": secret},
        {**make_attempt(1), "content": secret},
        {**make_attempt(1), "skillChannel": secret},
        {**make_attempt(1), "role": secret},
        {**make_attempt(1), "sessionId": secret},
        {**make_attempt(1), "itemId": secret},
        {**make_attempt(1), "attemptId": secret},
        {**make_attempt(1), "wordId": secret},
        {**make_attempt(1, outcome="incorrect"), "trapTag": bad_slug},
        {**make_attempt(1, outcome="form_checked", checks=all_true_checks()), "checks": {secret: True}},
    ]
    for bad in bad_records:
        with pytest.raises(ValueError) as err:
            ur.validate_attempt_shape(bad)
        errors.append(str(err.value))

    for bad_vault_rec in (
        make_attempt(1, archetype_key=secret),
        make_attempt(1, format_id=secret),
        make_attempt(1, outcome="incorrect", trapTag=secret),
    ):
        with pytest.raises(ValueError) as err:
            ur.validate_attempt_against_vault(
                bad_vault_rec,
                archetypes_by_key=SYN_ARCHS,
                known_formats=SYN_FORMATS,
            )
        errors.append(str(err.value))

    with pytest.raises(ValueError) as err:
        ur.load_store(Path(f"/tmp/{secret}.json"))
    errors.append(str(err.value))

    assert all(secret not in msg.casefold() for msg in errors)


# --- Load-time vs write-time validation -------------------------------------------------------------------------------
def test_load_time_allows_retired_or_unknown_vault_refs_and_inactive_channels(tmp_path):
    store = ur.new_store()
    store["attempts"] = [
        make_attempt(
            1,
            archetype_key="retired-or-deleted-arch",
            format_id="renamed-format-id",
            skill_channel="listening",
            outcome="incorrect",
            trapTag="renamed-old-trap",
        ),
        make_attempt(
            2,
            archetype_key="syn-arch-retired",
            format_id="future-speaking-fmt",
            skill_channel="speaking",
            role="use",
            outcome="self_checked",
        ),
    ]
    ur.save_store(store)
    loaded = ur.load_store()
    assert loaded == store
    summary = ur.summarize(loaded)
    assert summary["totalAttempts"] == 2
    assert summary["byArchetypeChannel"]["retired-or-deleted-arch:listening"]["trapCounts"] == {"renamed-old-trap": 1}


def test_write_time_vault_validation_rules():
    good = make_attempt(1, outcome="incorrect", trapTag="syn-trap-a")
    ur.validate_attempt_against_vault(good, archetypes_by_key=SYN_ARCHS, known_formats=SYN_FORMATS)

    # Unknown archetype
    with pytest.raises(ValueError, match="unknown archetypeKey"):
        ur.validate_attempt_against_vault(
            make_attempt(1, archetype_key="nonexistent-arch"),
            archetypes_by_key=SYN_ARCHS,
            known_formats=SYN_FORMATS,
        )

    # Retired archetype
    with pytest.raises(ValueError, match="retired"):
        ur.validate_attempt_against_vault(
            make_attempt(1, archetype_key="syn-arch-retired"),
            archetypes_by_key=SYN_ARCHS,
            known_formats=SYN_FORMATS,
        )

    # Wrong unitCode
    with pytest.raises(ValueError, match="unitCode"):
        ur.validate_attempt_against_vault(
            make_attempt(1, unit_code="ENG-T01-C01-U99"),
            archetypes_by_key=SYN_ARCHS,
            known_formats=SYN_FORMATS,
        )

    # Unbound (formatId, role, content)
    with pytest.raises(ValueError, match="not bound"):
        ur.validate_attempt_against_vault(
            make_attempt(1, format_id="syn-mc", role="produce", content="grammar"),
            archetypes_by_key=SYN_ARCHS,
            known_formats=SYN_FORMATS,
        )
    with pytest.raises(ValueError, match="not bound"):
        ur.validate_attempt_against_vault(
            make_attempt(1, format_id="syn-mc", role="recognise", content="vocabulary"),
            archetypes_by_key=SYN_ARCHS,
            known_formats=SYN_FORMATS,
        )

    # Mismatched skillChannel vs known_formats
    with pytest.raises(ValueError, match="skillChannel"):
        ur.validate_attempt_against_vault(
            make_attempt(1, format_id="syn-mc", skill_channel="writing"),
            archetypes_by_key=SYN_ARCHS,
            known_formats=SYN_FORMATS,
        )

    # Unknown trapTag
    with pytest.raises(ValueError, match="trapTag"):
        ur.validate_attempt_against_vault(
            make_attempt(1, outcome="incorrect", trapTag="unregistered-trap"),
            archetypes_by_key=SYN_ARCHS,
            known_formats=SYN_FORMATS,
        )

    # Unselectable listening/speaking channels (0 cards in real registry or zero-card format table)
    real_known_formats = archetype_vault.load_known_formats()
    assert skill_channels.channel_card_counts(real_known_formats)["listening"] == 0
    assert skill_channels.channel_card_counts(real_known_formats)["speaking"] == 0
    rw_only_formats = {k: v for k, v in SYN_FORMATS.items() if v["skillChannel"] in ("reading", "writing")}
    for channel, fmt_id, role, content in (
        ("listening", "syn-listen", "recognise", "grammar"),
        ("speaking", "syn-speak", "use", "vocabulary"),
    ):
        with pytest.raises(ValueError, match="no format cards"):
            ur.validate_attempt_against_vault(
                make_attempt(1, format_id=fmt_id, skill_channel=channel, role=role, content=content),
                archetypes_by_key=SYN_ARCHS,
                known_formats=rw_only_formats,
            )

    # Passing only one of archetypes_by_key / known_formats raises
    with pytest.raises(ValueError):
        ur.record_attempt(ur.new_store(), good, archetypes_by_key=SYN_ARCHS)
    with pytest.raises(ValueError):
        ur.save_attempt(good, known_formats=SYN_FORMATS)


def test_write_time_against_real_vault_and_known_formats():
    known_formats = archetype_vault.load_known_formats()
    vault_data = json.loads((archetype_vault.VAULT_DIR / "ENG-T01-C01.json").read_text(encoding="utf-8"))
    by_key = {arch["archetypeKey"]: arch for arch in vault_data["archetypes"]}

    valid = make_attempt(
        1,
        unit_code="ENG-T01-C01-U04",
        archetype_key="c01-a-an-job",
        format_id="grammar-form-choice",
        content="grammar",
        skill_channel="reading",
        role="recognise",
        outcome="incorrect",
        trapTag="missing-article",
    )
    ur.validate_attempt_against_vault(valid, archetypes_by_key=by_key, known_formats=known_formats)

    listening_attempt = make_attempt(
        2,
        unit_code="ENG-T01-C01-U04",
        archetype_key="c01-a-an-job",
        format_id="grammar-form-choice",
        content="grammar",
        skill_channel="listening",
        role="recognise",
        outcome="correct",
    )
    with pytest.raises(ValueError, match="no format cards"):
        ur.validate_attempt_against_vault(listening_attempt, archetypes_by_key=by_key, known_formats=known_formats)


# --- Idempotency & late-commit test -----------------------------------------------------------------------------------
def test_idempotency_and_late_commit_retry(monkeypatch):
    first = make_attempt(1, outcome="incorrect", trapTag="syn-trap-a", include_attempt_id=False)
    stored_first, created = ur.save_attempt(first, archetypes_by_key=SYN_ARCHS, known_formats=SYN_FORMATS)
    assert created is True
    assert stored_first["attemptId"] == ur.make_attempt_id(first["sessionId"], first["itemId"])
    assert stored_first["outcome"] == "incorrect"

    # Duplicate replay with altered outcome (and no attemptId) returns first record, False, and keeps 1 row
    altered = make_attempt(1, outcome="correct", include_attempt_id=False)
    writes = 0
    real_atomic_write = progress_files.atomic_write

    def counting_write(path, text):
        nonlocal writes
        writes += 1
        return real_atomic_write(path, text)

    monkeypatch.setattr(progress_files, "atomic_write", counting_write)
    replayed, created2 = ur.save_attempt(altered, archetypes_by_key=SYN_ARCHS, known_formats=SYN_FORMATS)
    assert created2 is False
    assert replayed == stored_first
    assert writes == 0
    assert len(ur.load_store()["attempts"]) == 1

    # Simulated late-commit: write commits to disk, then response is lost (raises); retry recovers cleanly
    def commit_then_lose_response(path, text):
        real_atomic_write(path, text)
        raise TimeoutError("simulated lost response after commit")

    monkeypatch.setattr(progress_files, "atomic_write", commit_then_lose_response)
    late_attempt = make_attempt(2, outcome="correct")
    with pytest.raises(TimeoutError, match="simulated lost response"):
        ur.save_attempt(late_attempt, archetypes_by_key=SYN_ARCHS, known_formats=SYN_FORMATS)

    monkeypatch.setattr(progress_files, "atomic_write", real_atomic_write)
    recovered, created3 = ur.save_attempt(make_attempt(2, outcome="incorrect", trapTag="syn-trap-b"))
    assert created3 is False
    assert recovered["outcome"] == "correct"
    assert len(ur.load_store()["attempts"]) == 2


# --- Scoring purity & summary invariance ------------------------------------------------------------------------------
def test_scoring_purity_and_compaction_summary_equivalence():
    store = ur.new_store()
    attempts = [
        make_attempt(1, date_str="2029-01-01", outcome="correct"),
        make_attempt(2, date_str="2029-01-02", outcome="incorrect", trapTag="syn-trap-a"),
        make_attempt(3, date_str="2029-01-03", outcome="incorrect"),
        make_attempt(
            4,
            date_str="2029-01-04",
            format_id="syn-mini",
            skill_channel="writing",
            role="use",
            outcome="form_checked",
            checks=all_true_checks(),
        ),
        make_attempt(
            5,
            date_str="2029-01-05",
            format_id="syn-mini",
            skill_channel="writing",
            role="use",
            outcome="form_checked",
            checks={**all_true_checks(), "ownSentence": False},
        ),
        make_attempt(
            6,
            date_str="2030-03-10",
            format_id="syn-mini",
            skill_channel="writing",
            role="use",
            outcome="self_checked",
        ),
    ]
    for a in attempts:
        _, created = ur.record_attempt(store, a)
        assert created

    before = ur.summarize(store)
    assert before["byAxis"]["grammar:reading"] == {
        "gradedCorrect": 1,
        "gradedTotal": 3,
        "formChecked": 0,
        "formPassed": 0,
        "selfChecked": 0,
    }
    assert before["byAxis"]["grammar:writing"] == {
        "gradedCorrect": 0,
        "gradedTotal": 0,
        "formChecked": 2,
        "formPassed": 1,
        "selfChecked": 1,
    }
    assert before["byArchetypeChannel"]["syn-arch-one:reading"]["trapCounts"] == {"syn-trap-a": 1}

    compacted = ur.compact_store(store, today="2030-03-10")
    assert compacted == 5
    assert len(store["attempts"]) == 1

    after = ur.summarize(store)
    assert after["totalAttempts"] == before["totalAttempts"] == 6
    assert after["byAxis"] == before["byAxis"]
    assert after["byArchetypeChannel"] == before["byArchetypeChannel"]
    assert after["compactedAttempts"] == 5
    assert after["recentAttempts"] == 1


# --- Compaction & size cap --------------------------------------------------------------------------------------------
def test_compaction_age_and_max_recent_and_accumulating_traps():
    store = ur.new_store()
    # Out-of-order dates inside keep window + one older than 90 days
    for idx, day in enumerate(["2030-03-08", "2029-11-01", "2030-03-05", "2030-03-09", "2030-03-06"], start=1):
        ur.record_attempt(
            store,
            make_attempt(idx, date_str=day, outcome="incorrect", trapTag="syn-trap-a"),
        )

    removed = ur.compact_store(store, today="2030-03-10", keep_days=90, max_recent=2)
    assert removed == 3
    # Kept the 2 newest inside window ("2030-03-08" and "2030-03-09")
    assert [r["date"] for r in store["attempts"]] == ["2030-03-08", "2030-03-09"]
    assert store["compacted"]["byArchetypeChannel"]["syn-arch-one:reading"]["trapCounts"] == {"syn-trap-a": 3}

    # Replay check still prevents duplicate on remaining recent attempt
    _, created = ur.record_attempt(store, make_attempt(4, date_str="2030-03-09", outcome="correct"))
    assert created is False

    # Further compaction accumulates into existing trapCounts
    removed2 = ur.compact_store(store, today="2030-03-10", keep_days=90, max_recent=1)
    assert removed2 == 1
    assert [r["date"] for r in store["attempts"]] == ["2030-03-09"]
    assert store["compacted"]["byArchetypeChannel"]["syn-arch-one:reading"]["trapCounts"] == {"syn-trap-a": 4}


def test_oversized_and_corrupt_store_fail_without_overwriting_disk(tmp_path, monkeypatch):
    path = ur.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    for bad_text in (
        "{not json",
        "[]",
        '{"version": 1, "attempts": []}',
        '{"version": 1, "attempts": [NaN], "compacted": {"byAxis": {}, "byArchetypeChannel": {}}}',
    ):
        path.write_text(bad_text, encoding="utf-8")
        with pytest.raises(ValueError, match="not changed"):
            ur.load_store()
        with pytest.raises(ValueError, match="not changed"):
            ur.save_attempt(make_attempt(1))
        assert path.read_text(encoding="utf-8") == bad_text

    # Non-UTF-8 bytes
    bad_bytes = b"\xff\xfe\xfd"
    path.write_bytes(bad_bytes)
    with pytest.raises(ValueError, match="not changed"):
        ur.load_store()
    assert path.read_bytes() == bad_bytes

    # Oversized file (> MAX_STORE_BYTES)
    oversized = b" " * (ur.MAX_STORE_BYTES + 1)
    path.write_bytes(oversized)
    with pytest.raises(ValueError, match="maximum allowed size"):
        ur.load_store()
    with pytest.raises(ValueError, match="maximum allowed size"):
        ur.save_attempt(make_attempt(1))
    assert path.read_bytes() == oversized

    # save_store rejects serialized size > limit (test with tiny cap via monkeypatch)
    monkeypatch.setattr(ur, "MAX_STORE_BYTES", 20)
    with pytest.raises(ValueError, match="maximum allowed size"):
        ur.save_store(ur.new_store())


# --- Keyed bank & public itemIds --------------------------------------------------------------------------------------
def test_bank_and_public_item_ids():
    bank1 = ur.make_bank_item_id("vocab-cloze", "notion-page-123", SALT)
    bank2 = ur.make_bank_item_id("vocab-cloze", "notion-page-123", SALT2)
    assert ur._is_id("itemId", bank1)
    assert ur._is_id("itemId", bank2)
    assert bank1 == ur.make_bank_item_id("vocab-cloze", "notion-page-123", SALT)
    assert bank1 != bank2
    assert "notion-page" not in bank1

    for bad_salt in (b"", b"short", b"0" * 15, "not-bytes-12345678"):
        with pytest.raises(ValueError, match="16 bytes"):
            ur.make_bank_item_id("vocab-cloze", "k1", bad_salt)  # type: ignore[arg-type]

    pub1 = ur.make_public_item_id("syn-arch-one", "syn-mc", "variant-a")
    pub2 = ur.make_public_item_id("syn-arch-one", "syn-mc", "variant-b")
    assert ur._is_id("itemId", pub1)
    assert pub1 == ur.make_public_item_id("syn-arch-one", "syn-mc", "variant-a")
    assert pub1 != pub2

    with pytest.raises(ValueError):
        ur.make_bank_item_id(" ", "k1", SALT)
    with pytest.raises(ValueError):
        ur.make_bank_item_id("vocab-cloze", "", SALT)
    with pytest.raises(ValueError):
        ur.make_public_item_id("Bad_Arch", "syn-mc", "v1")
    with pytest.raises(ValueError):
        ur.make_public_item_id("syn-arch-one", "syn-mc", "   ")


# --- Containment & isolation ------------------------------------------------------------------------------------------
def test_containment_refuses_outside_and_symlinks(tmp_path):
    outside_targets = [
        tmp_path / "progress" / "unified_results.json",
        tmp_path / "progress" / "_english" / ".." / "unified_results.json",
        tmp_path / "outside.json",
        tmp_path / "progress" / "_english",
        Path("relative.json"),
    ]
    for target in outside_targets:
        with pytest.raises(ValueError):
            ur.load_store(target)
        with pytest.raises(ValueError):
            ur.save_store(ur.new_store(), target)
        with pytest.raises(ValueError):
            ur.save_attempt(make_attempt(1), path=target)

    # Symlinked store file refused
    eng_dir = ws.english_dir()
    eng_dir.mkdir(parents=True, exist_ok=True)
    real_outside = tmp_path / "real_outside.json"
    real_outside.write_text(json.dumps(ur.new_store()), encoding="utf-8")
    symlink_store = eng_dir / "unified_results.json"
    symlink_store.symlink_to(real_outside)
    with pytest.raises(ValueError):
        ur.load_store(symlink_store)
    with pytest.raises(ValueError):
        ur.save_attempt(make_attempt(1), path=symlink_store)
    assert real_outside.read_text(encoding="utf-8") == json.dumps(ur.new_store())
    # Symlinked _english directory refused
    real_dir = tmp_path / "real_eng_dir"
    real_dir.mkdir()
    symlink_store.unlink()
    eng_dir.rmdir()
    eng_dir.symlink_to(real_dir)
    with pytest.raises(ValueError):
        ur.load_store()
    with pytest.raises(ValueError):
        ur.save_attempt(make_attempt(1))
    with pytest.raises(ValueError):
        ur.sweep_stale_temps()


def test_isolation_from_word_stages_and_sentences_and_gitignore():
    eng_dir = ws.english_dir()
    stages_path = eng_dir / "word_stages.json"
    sentences_path = eng_dir / "sentences.json"

    # Absent files are never created
    ur.save_attempt(make_attempt(1))
    assert not stages_path.exists()
    assert not sentences_path.exists()

    # Pre-existing legacy files remain byte-for-byte untouched
    stages_legacy = json.dumps(
        {"version": 1, "words": {"w_0123456789abcdef": {"introduced": "2026-01-01", "attempts": [], "spontaneous": []}}}
    )
    sentences_legacy = json.dumps({"version": 2, "choices": {}, "seen": [], "review": {}, "writing": []})
    stages_path.write_text(stages_legacy, encoding="utf-8")
    sentences_path.write_text(sentences_legacy, encoding="utf-8")

    ur.save_attempt(make_attempt(2, outcome="incorrect", trapTag="syn-trap-a"))
    ur.compact_store(ur.load_store(), today="2031-01-01")
    assert stages_path.read_text(encoding="utf-8") == stages_legacy
    assert sentences_path.read_text(encoding="utf-8") == sentences_legacy

    root = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        ["git", "check-ignore", "progress/_english/unified_results.json"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0


# --- Stale temp sweep -------------------------------------------------------------------------------------------------
def test_sweep_stale_temps_keeps_fresh_non_tmp_dirs_and_symlinks(tmp_path, capsys):
    eng_dir = ws.english_dir()
    eng_dir.mkdir(parents=True, exist_ok=True)
    now = 2_000_000.0

    stale_tmp = eng_dir / "tmpstale123"
    fresh_tmp = eng_dir / "tmpfresh456"
    other_file = eng_dir / "keep_other.tmp"
    tmp_subdir = eng_dir / "tmpdir789"
    symlink_target = tmp_path / "secret_target.txt"
    symlink_tmp = eng_dir / "tmplink000"

    stale_tmp.write_text("stale", encoding="utf-8")
    fresh_tmp.write_text("fresh", encoding="utf-8")
    other_file.write_text("keep", encoding="utf-8")
    tmp_subdir.mkdir()
    symlink_target.write_text("keep-target", encoding="utf-8")
    symlink_tmp.symlink_to(symlink_target)

    os.utime(stale_tmp, (now - 120.0, now - 120.0))
    os.utime(fresh_tmp, (now - 10.0, now - 10.0))
    os.utime(other_file, (now - 120.0, now - 120.0))

    removed = ur.sweep_stale_temps(eng_dir, min_age_seconds=60.0, now=now)
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""
    assert removed == 1
    assert not stale_tmp.exists()
    assert fresh_tmp.exists()
    assert other_file.exists()
    assert tmp_subdir.is_dir()
    assert symlink_tmp.is_symlink()
    assert symlink_target.read_text(encoding="utf-8") == "keep-target"

    # save_attempt runs sweep_stale_temps under lock
    stale_tmp2 = eng_dir / "tmpstale999"
    stale_tmp2.write_text("stale2", encoding="utf-8")
    os.utime(stale_tmp2, (1.0, 1.0))
    ur.save_attempt(make_attempt(1))
    assert not stale_tmp2.exists()


# --- CLI & zero-leak / no-network checks ------------------------------------------------------------------------------
def test_cli_summary_missing_populated_and_corrupt(capsys):
    # Missing store exits 0 and does not create file
    assert ur.main(["summary"]) == 0
    out_missing = capsys.readouterr().out
    assert "Total attempts: 0" in out_missing
    assert not ur.store_path().exists()

    assert ur.main(["summary", "--json"]) == 0
    report_missing = json.loads(capsys.readouterr().out)
    assert report_missing["totalAttempts"] == 0

    # Populated store with compacted + recent + traps: counts only, zero IDs or secret text
    ur.save_attempt(make_attempt(1, date_str="2028-01-01", outcome="incorrect", trapTag="syn-trap-a", wordId=wid(1)))
    ur.save_attempt(make_attempt(2, date_str="2030-03-10", outcome="correct", wordId=wid(2)))
    assert ur.main(["summary", "--json"]) == 0
    json_out = capsys.readouterr().out
    parsed = json.loads(json_out)
    assert parsed["totalAttempts"] == 2
    assert parsed["compactedAttempts"] == 1
    assert parsed["recentAttempts"] == 1
    for forbidden in ("a_", "s_", "i_", "w_", "attempts", "wordId", "syn-word", "zorp"):
        assert forbidden not in json_out

    assert ur.main(["summary"]) == 0
    text_out = capsys.readouterr().out
    assert "Total attempts: 2 (recent: 1, compacted: 1)" in text_out
    assert "syn-trap-a=1" in text_out
    for forbidden in ("a_", "s_", "i_", "w_"):
        assert forbidden not in text_out

    # Corrupt store exits 2 without changing disk
    ur.store_path().write_text("{corrupt", encoding="utf-8")
    assert ur.main(["summary"]) == 2
    err_out = capsys.readouterr().out
    assert "not changed" in err_out
    assert ur.store_path().read_text(encoding="utf-8") == "{corrupt"

    # Oversized store exits 2 without changing disk
    oversized = b" " * (ur.MAX_STORE_BYTES + 1)
    ur.store_path().write_bytes(oversized)
    assert ur.main(["summary", "--json"]) == 2
    err_out2 = capsys.readouterr().out
    assert "maximum allowed size" in err_out2
    assert ur.store_path().read_bytes() == oversized


def test_module_makes_no_network_or_model_calls():
    src = inspect.getsource(ur)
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
