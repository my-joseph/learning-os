"""Tests for the English word-match record. Synthetic words only: no real bank words, no model, no network."""

import copy
import json

import pytest

from english_engine import word_matches as wm
from english_engine import word_stages as ws

SALT = bytes.fromhex("11" * 32)
SALT2 = bytes.fromhex("22" * 32)

ARCH_A = {
    "archetypeKey": "syn-arch-a", "status": "reviewed", "vocabSlots": [{"slot": "[thing]", "pos": ["noun"]}],
}  # fmt: skip
ARCH_B = {
    "archetypeKey": "syn-arch-b", "status": "reviewed",
    "vocabSlots": [{"slot": "[act]", "pos": ["verb"]}, {"slot": "[tool]", "pos": ["noun"]}],
}  # fmt: skip
ARCHS = [ARCH_A, ARCH_B]


def entry(n, **kw):
    base = {
        "id": f"synthetic-page-{n}", "word": f"zorp{n}", "pos": ["noun"], "meaningTh": f"synmeaning{n}",
        "sentence": f"synsentence{n}", "useFor": f"synuse{n}", "metIn": f"synmet{n}",
        "originalLine": f"synline{n}", "note": f"synnote{n}", "rawTitle": f"synraw{n}", "source": f"synsrc{n}",
        "status": "Done", "created": "2030-01-01",
    }  # fmt: skip
    base.update(kw)
    return base


def wid(n):
    return ws.opaque_word_id(f"synthetic-page-{n}")


def ctx_for(entries, archs=ARCHS, salt=SALT):
    return wm.build_context({"entries": entries}, archs, salt)


def propose(store, ctx, n=1, arch="syn-arch-a", slot="[thing]", reason="pos-fits-slot", fit="strong",
            model="matcher-m1", day="2030-02-01"):  # fmt: skip
    return wm.propose(store, wid(n), arch, slot, reason, fit, model, "pv1", day, ctx)


def verdict(store, ctx, v, n=1, arch="syn-arch-a", slot="[thing]", reviewer="reviewer-m2", day="2030-02-02"):
    wm.review(store, wid(n), arch, slot, v, reviewer, day, ctx)


def served(store, ctx, n=1):
    return wm.servable(wid(n), store, ctx)


@pytest.fixture(autouse=True)
def progress(tmp_path, monkeypatch):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    return tmp_path


# --- Validator probes ---------------------------------------------------------------------------------------------
def good_pair():
    store = wm.new_store()
    propose(store, ctx_for([entry(1)]))
    return store["words"][wid(1)]["pairs"][0]


def test_free_text_reason_rejected():
    ctx = ctx_for([entry(1)])
    with pytest.raises(ValueError):
        propose(wm.new_store(), ctx, reason="it just sounds right to me")
    pair = good_pair()
    pair["reason"] = "free text"
    with pytest.raises(ValueError, match="unexpected pair key"):
        wm.validate_pair(pair)


def test_reviewer_equal_to_matcher_rejected():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx, model="Same-Model")
    with pytest.raises(ValueError, match="must differ"):
        verdict(store, ctx, "accept", reviewer="same-model")
    pair = good_pair()
    pair["review"] = {"verdict": "accept", "reviewerModel": pair["model"], "reviewedAt": "2030-02-02"}
    with pytest.raises(ValueError, match="must differ"):
        wm.validate_pair(pair)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(fit="maybe"),
        lambda p: p.update(archetypeKey="Bad Key"),
        lambda p: p.update(slot="job"),
        lambda p: p.update(inputHash="abc"),
        lambda p: p.update(matchedAt="yesterday"),
        lambda p: p.pop("model"),
        lambda p: p["review"].update(verdict="maybe"),
        lambda p: p["review"].update(reviewerModel="x"),  # pending must carry no reviewer
    ],
)
def test_pair_shape_probes(mutate):
    pair = good_pair()
    mutate(pair)
    with pytest.raises(ValueError):
        wm.validate_pair(pair)


def test_word_text_never_in_error_messages():
    probes = ["zorpsecret", "meaningsecret"]
    pair = good_pair()
    pair["reasonCode"] = probes[0]
    pair["slot"] = probes[1]
    errors = []
    for bad in (pair, {**good_pair(), "zorpsecret": 1}, {**good_pair(), "model": "zorpsecret meaningsecret"}):
        with pytest.raises(ValueError) as err:
            wm.validate_pair(bad)
        errors.append(str(err.value))
    with pytest.raises(ValueError) as err:
        wm.validate_store({"version": 1, "words": {"zorpsecret": {"pairs": [], "checked": []}}})
    errors.append(str(err.value))
    with pytest.raises(ValueError) as err:
        propose(wm.new_store(), ctx_for([entry(1)]), reason="zorpsecret")
    errors.append(str(err.value))
    for bad_date in ("zorpsecret", "2030-13-45", "2030-02-30 meaningsecret", 20300101, "20300101"):
        with pytest.raises(ValueError) as err:
            propose(wm.new_store(), ctx_for([entry(1)]), day=bad_date)
        errors.append(str(err.value))
        store, ctx = wm.new_store(), ctx_for([entry(1)])
        propose(store, ctx)
        with pytest.raises(ValueError) as err:
            verdict(store, ctx, "accept", day=bad_date)
        errors.append(str(err.value))
        pair = good_pair()
        pair["matchedAt"] = bad_date
        with pytest.raises(ValueError) as err:
            wm.validate_pair(pair)
        errors.append(str(err.value))
        assert "must be an ISO date" in errors[-1]
    for bad_model in ("zorpsecret meaningsecret", "zorp$secret", 7):
        store, ctx = wm.new_store(), ctx_for([entry(1)])
        propose(store, ctx)
        with pytest.raises(ValueError) as err:
            verdict(store, ctx, "accept", reviewer=bad_model)
        errors.append(str(err.value))
    assert all("zorpsecret" not in e and "meaningsecret" not in e for e in errors)


# --- Reviewer model families ------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "matcher,reviewer",
    [
        ("claude-sonnet-5-5", "anthropic:claude-sonnet-5-5"),
        ("claude-sonnet-5-5", "claude-sonnet-5-5-20261201"),
        ("anthropic:claude-sonnet-5-5-20261201", "CLAUDE-SONNET-5-5"),
        ("gpt-x", "openai:gpt-x-2026-12-01"),
        ("claude-sonnet-5-5", "openrouter:anthropic/claude-sonnet-5-5"),
        ("claude-sonnet-5-5", "bedrock:anthropic.claude-sonnet-5-5-20261201-v1:0"),
        ("claude-sonnet-5-5", "vertex:claude-sonnet-5-5@20261201"),
        ("claude-sonnet-5-5", "claude-sonnet-5-5-latest"),
    ],
)
def test_same_model_family_cannot_review(matcher, reviewer):
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx, model=matcher)
    with pytest.raises(ValueError, match="must differ"):
        verdict(store, ctx, "accept", reviewer=reviewer)


def test_different_models_can_review_and_family_helper():
    assert wm.model_family("Anthropic:claude-x-20261201") == "claude-x"
    assert wm.model_family("llama3:8b") == "llama3:8b"
    assert wm.model_family("openrouter:anthropic/claude-x-latest") == "claude-x"
    assert wm.model_family("bedrock:anthropic.claude-x-20261201-v2:0") == "claude-x"
    assert wm.model_family("vertex:claude-x@20261201") == "claude-x"
    assert wm.model_family("claude-opus-5-5") != wm.model_family(
        "claude-sonnet-5-5"
    )  # an unknown prefix is part of the name
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx, model="anthropic:claude-sonnet-5-5-20261201")
    verdict(store, ctx, "accept", reviewer="claude-opus-5-5")


# --- Serving ------------------------------------------------------------------------------------------------------
def test_accept_strong_served_partial_and_pending_not():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx)
    assert served(store, ctx) == []  # pending
    verdict(store, ctx, "accept")
    assert served(store, ctx) == [{"archetypeKey": "syn-arch-a", "slot": "[thing]", "reasonCode": "pos-fits-slot"}]
    propose(store, ctx, arch="syn-arch-b", slot="[act]", fit="partial")
    verdict(store, ctx, "accept", arch="syn-arch-b", slot="[act]")
    assert [m["archetypeKey"] for m in served(store, ctx)] == ["syn-arch-a"]  # accept + partial is not served


def test_rejected_not_served_and_cap_is_enforced(monkeypatch):
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx)
    verdict(store, ctx, "reject")
    assert served(store, ctx) == []
    propose(store, ctx, arch="syn-arch-b", slot="[act]")
    propose(store, ctx, arch="syn-arch-b", slot="[tool]")
    verdict(store, ctx, "accept", arch="syn-arch-b", slot="[act]")
    verdict(store, ctx, "accept", arch="syn-arch-b", slot="[tool]")
    monkeypatch.setattr(wm, "MAX_SERVED_MATCHES_PER_WORD", 1)
    assert [m["slot"] for m in served(store, ctx)] == ["[act]"]
    assert wm.MAX_SERVED_MATCHES_PER_WORD == 1 and isinstance(wm.REASON_CODES, tuple)


def test_max_constant_is_named_and_sane():
    src = wm.MAX_SERVED_MATCHES_PER_WORD
    assert isinstance(src, int) and 1 <= src <= 10


def test_stale_input_served_until_new_verdict_lands():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx)
    verdict(store, ctx, "accept")
    changed = ctx_for([entry(1, meaningTh="synmeaning-new")])
    assert wm.delta(store, changed) == [(wid(1), "syn-arch-a"), (wid(1), "syn-arch-b")]
    assert len(served(store, changed)) == 1  # old record still served: no new record yet
    propose(store, changed, day="2030-03-01")
    assert len(served(store, changed)) == 1  # new one is pending: old still served
    verdict(store, changed, "reject", day="2030-03-02")
    assert served(store, changed) == []  # new verdict landed: the old one no longer serves
    assert len(store["words"][wid(1)]["pairs"]) == 1  # superseded accept dropped, rejection remembered


def test_stale_replaced_by_new_accept():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx, reason="collocation")
    verdict(store, ctx, "accept")
    changed = ctx_for([entry(1, meaningTh="synmeaning-new")])
    propose(store, changed, reason="contrast-pair", day="2030-03-01")
    verdict(store, changed, "accept", day="2030-03-02")
    assert served(store, changed)[0]["reasonCode"] == "contrast-pair"


def test_checked_mark_at_new_hashes_ends_old_service():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx)
    verdict(store, ctx, "accept")
    changed = ctx_for([entry(1, meaningTh="synmeaning-new")])
    assert len(served(store, changed)) == 1  # until the new verdict
    for arch in ("syn-arch-a", "syn-arch-b"):
        wm.mark_checked(store, wid(1), arch, changed)
    assert served(store, changed) == []
    assert wm.delta(store, changed) == []


def test_decided_pair_on_another_slot_ends_old_service_of_the_archetype():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx, arch="syn-arch-b", slot="[tool]")
    verdict(store, ctx, "accept", arch="syn-arch-b", slot="[tool]")
    changed = ctx_for([entry(1, meaningTh="synmeaning-new")])
    assert [m["slot"] for m in served(store, changed)] == ["[tool]"]
    propose(store, changed, arch="syn-arch-b", slot="[act]", day="2030-03-01")
    verdict(store, changed, "accept", arch="syn-arch-b", slot="[act]", day="2030-03-02")
    assert [m["slot"] for m in served(store, changed)] == ["[act]"]


def test_rejection_memory_is_per_slot():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx, arch="syn-arch-b", slot="[act]")
    verdict(store, ctx, "reject", arch="syn-arch-b", slot="[act]")
    with pytest.raises(ValueError, match="not proposed again"):
        propose(store, ctx, arch="syn-arch-b", slot="[act]")
    propose(store, ctx, arch="syn-arch-b", slot="[tool]")  # a different slot is a fresh question
    verdict(store, ctx, "accept", arch="syn-arch-b", slot="[tool]")
    assert [m["slot"] for m in served(store, ctx)] == ["[tool]"]


def test_archetype_change_makes_only_that_archetype_stale():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx)
    verdict(store, ctx, "accept")
    new_b = {**ARCH_B, "vocabSlots": ARCH_B["vocabSlots"] + [{"slot": "[extra]", "pos": ["noun"]}]}
    changed = ctx_for([entry(1)], [ARCH_A, new_b])
    assert wm.delta(store, changed) == [(wid(1), "syn-arch-b")]
    assert wm.coverage(store, changed)["stale"] == 0


def test_draft_flip_and_missing_word_remove_servability():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx)
    verdict(store, ctx, "accept")
    assert served(store, ctx)
    for variant in ("Draft", " draft ", "DRAFT"):
        assert served(store, ctx_for([entry(1, status=variant)])) == []
    assert served(store, ctx_for([entry(2)])) == []  # word missing from the snapshot
    assert served(store, ctx_for([entry(1, status="Done")]))  # flipping back is a fresh decision on the same data


def test_retired_archetype_not_served():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx)
    verdict(store, ctx, "accept")
    assert served(store, ctx_for([entry(1)], [{**ARCH_A, "status": "retired"}, ARCH_B])) == []


def test_rejected_pair_not_proposed_again_same_hashes_only():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx)
    verdict(store, ctx, "reject")
    with pytest.raises(ValueError, match="not proposed again"):
        propose(store, ctx)
    assert (wid(1), "syn-arch-a") not in wm.delta(store, ctx)
    changed = ctx_for([entry(1, meaningTh="synmeaning-new")])
    propose(store, changed)  # new inputs: a fresh question
    with pytest.raises(ValueError, match="already exists"):
        propose(store, changed)


def test_verdict_needs_a_pending_pair_and_proposals_need_real_slots():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    with pytest.raises(ValueError, match="no pending"):
        verdict(store, ctx, "accept")
    with pytest.raises(ValueError, match="slot"):
        propose(store, ctx, slot="[nope]")
    with pytest.raises(ValueError, match="Draft"):
        propose(store, ctx_for([entry(1, status="Draft")]))


def test_checked_mark_stops_reasking_until_inputs_change():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    wm.mark_checked(store, wid(1), "syn-arch-a", ctx)
    assert wm.delta(store, ctx) == [(wid(1), "syn-arch-b")]
    assert wm.delta(store, ctx_for([entry(1, word="zorpnew")])) == [(wid(1), "syn-arch-a"), (wid(1), "syn-arch-b")]


# --- Hashing and delta --------------------------------------------------------------------------------------------
def test_input_hash_covers_only_model_fields():
    base = wm.input_hash(entry(1), SALT)
    for key in ("sentence", "useFor", "metIn", "originalLine", "note", "id", "rawTitle", "source", "status", "created"):
        assert wm.input_hash(entry(1, **{key: "changed"}), SALT) == base, key
    for key, val in (("word", "other"), ("pos", ["verb"]), ("meaningTh", "other")):
        assert wm.input_hash(entry(1, **{key: val}), SALT) != base, key
    assert wm.input_hash(entry(1, word="  ZORP1 "), SALT) == base  # normalised
    assert wm.input_hash(entry(1), SALT2) != base  # keyed
    assert "zorp1" not in base


def test_delta_empty_after_everything_decided():
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    for arch in ("syn-arch-a", "syn-arch-b"):
        wm.mark_checked(store, wid(1), arch, ctx)
    assert wm.delta(store, ctx) == []
    assert wm.delta_counts(wm.new_store(), ctx) == {"pairsToMatch": 2, "wordsAffected": 1, "archetypesAffected": 2}


# --- Model-input builder ------------------------------------------------------------------------------------------
def test_payload_has_only_word_pos_meaning():
    req = wm.matcher_inputs({"entries": [entry(1), entry(2)]})
    assert set(req.payload) == {"r0", "r1"}
    for item in req.payload.values():
        assert set(item) == {"word", "pos", "meaning"}
    wm.validate_payload(req.payload)
    assert_no_forbidden(req, [entry(1), entry(2)])
    assert set(req.request_ids.values()) == {wid(1), wid(2)}


FORBIDDEN = ("sentence", "useFor", "metIn", "originalLine", "note", "rawTitle", "source", "id", "status", "created")


def assert_no_forbidden(req, entries):
    """Every forbidden field's REAL fixture value, the opaque id and the request-id map values are absent."""
    blob = json.dumps(req.payload, ensure_ascii=False).casefold()
    for e in entries:
        for field in FORBIDDEN:
            assert e[field] and str(e[field]).casefold() not in blob, field
        assert wid(int(e["id"].rsplit("-", 1)[1])).casefold() not in blob
    assert not any(v.casefold() in blob for v in req.request_ids.values())


def test_forbidden_probe_is_not_vacuous_positive_control(monkeypatch):
    entries = [entry(1)]
    real = wm.model_fields
    for field in FORBIDDEN:
        monkeypatch.setattr(wm, "model_fields", lambda e, f=field: {**real(e), "leak": str(e[f])})
        with pytest.raises(AssertionError):
            assert_no_forbidden(wm.matcher_inputs(entries), entries)
    monkeypatch.setattr(wm, "model_fields", real)
    assert_no_forbidden(wm.matcher_inputs(entries), entries)
    for field in FORBIDDEN:  # the probes really exist in the fixture
        assert entry(1)[field]


def test_payload_with_extra_field_fails():
    req = wm.matcher_inputs([entry(1)])
    req.payload["r0"]["sentence"] = "leak"
    with pytest.raises(ValueError, match="exactly word, pos and meaning"):
        wm.validate_payload(req.payload)
    with pytest.raises(ValueError, match="ordinals"):
        wm.validate_payload({wid(1): {"word": "a", "pos": [], "meaning": "b"}})


@pytest.mark.parametrize(
    "item",
    [
        {"word": ["a"], "pos": [], "meaning": "b"},
        {"word": {"x": "a"}, "pos": [], "meaning": "b"},
        {"word": "a", "pos": "noun", "meaning": "b"},
        {"word": "a", "pos": [["noun"]], "meaning": "b"},
        {"word": "a", "pos": [{"k": "v"}], "meaning": "b"},
        {"word": "a", "pos": [], "meaning": 5},
        {"word": "a", "pos": [], "meaning": "   "},
        {"word": "a" * 1000, "pos": [], "meaning": "b"},
        {"word": "a", "pos": ["n"] * 50, "meaning": "b"},
        {"word": "a", "pos": [], "meaning": "b" * 5000},
    ],
)
def test_payload_types_and_limits_enforced(item):
    with pytest.raises(ValueError):
        wm.validate_payload({"r0": item})
    for bad in ([], "x", None):
        with pytest.raises(ValueError, match="object"):
            wm.validate_payload(bad)
    wm.validate_payload({"r0": {"word": "a", "pos": ["noun"], "meaning": "b"}})


def test_draft_words_excluded_whatever_the_case_or_spacing():
    drafts = [entry(n, status=s, word=f"draftword{n}") for n, s in ((3, "Draft"), (4, " draft "), (5, "DRAFT\n"))]
    req = wm.matcher_inputs({"entries": [entry(1), *drafts]})
    assert len(req.payload) == 1
    blob = json.dumps(req.payload)
    assert "draftword" not in blob
    assert all(wid(n) not in req.request_ids.values() for n in (3, 4, 5))
    assert wm.build_context([entry(3, status="Draft")], ARCHS, SALT).words == {}


def test_words_without_meaning_are_not_sent():
    assert wm.matcher_inputs([entry(1, meaningTh="  ")]).payload == {}


# --- Store: files, atomic writes, legacy data ---------------------------------------------------------------------
def test_no_file_and_empty_store_work(progress):
    ctx = ctx_for([entry(1)])
    assert wm.load_store() == wm.new_store()
    assert served(wm.load_store(), ctx) == []
    wm.save_store(wm.new_store())
    assert wm.load_store() == wm.new_store()
    report = wm.coverage(wm.load_store(), ctx)
    assert report["wordsWithZeroServable"] == 1 and report["needsMatch"] == 2


def test_round_trip_and_atomic_location(progress):
    store, ctx = wm.new_store(), ctx_for([entry(1)])
    propose(store, ctx)
    path = wm.save_store(store)
    assert path == progress / "_english" / "word_matches.json"
    assert wm.load_store() == store
    assert not list((progress / "_english").glob("tmp*"))
    wm.update_store(lambda s: verdict(s, ctx, "accept"))
    assert served(wm.load_store(), ctx)


@pytest.mark.parametrize(
    "text", ["{not json", "[]", '{"words": {}}', '{"version": 0, "words": {}}', '{"version": 1, "words": []}']
)
def test_corrupt_or_old_shape_store_fails_and_is_not_overwritten(progress, text):
    path = progress / "_english" / "word_matches.json"
    path.parent.mkdir(parents=True)
    path.write_text(text)
    with pytest.raises(ValueError, match="not changed"):
        wm.load_store()
    with pytest.raises(ValueError, match="not changed"):
        wm.update_store(lambda s: s["words"].update({wid(1): {"pairs": [], "checked": []}}))
    assert path.read_text() == text


def test_invalid_store_is_not_written(progress):
    bad = wm.new_store()
    bad["words"]["zorp1"] = {"pairs": [], "checked": []}
    with pytest.raises(ValueError):
        wm.save_store(bad)
    assert not (progress / "_english" / "word_matches.json").exists()


def test_paths_outside_english_refused(progress):
    for target in (progress / "elsewhere.json", progress / "_english" / ".." / "x.json", progress.parent / "x.json"):
        with pytest.raises(ValueError):
            wm.save_store(wm.new_store(), target)
        with pytest.raises(ValueError):
            wm.load_store(target)
    assert not (progress / "elsewhere.json").exists()


def test_salt_created_once_under_english_and_reused(progress):
    path = progress / "_english" / "word_match_salt"
    assert not path.exists()
    first = wm.get_salt()
    assert path.exists() and len(first) == 32
    assert wm.get_salt() == first
    path.write_text("not a salt")
    with pytest.raises(ValueError, match="not changed"):
        wm.get_salt()
    assert path.read_text() == "not a salt"


def test_salt_and_store_are_gitignored():
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        ["git", "check-ignore", "progress/_english/word_matches.json", "progress/_english/word_match_salt"],
        cwd=root, capture_output=True, text=True,
    )  # fmt: skip
    assert out.returncode == 0 and len(out.stdout.split()) == 2


# --- Coverage CLI -------------------------------------------------------------------------------------------------
def test_coverage_counts_only(progress, capsys, monkeypatch):
    from english_engine import vocab_bank

    entries = [entry(1), entry(2), entry(3, status="Draft")]
    monkeypatch.setattr(vocab_bank, "load_bank", lambda *a, **k: {"entries": entries})
    monkeypatch.setattr(wm, "load_archetypes", lambda: ARCHS)
    ctx = ctx_for(entries, salt=wm.get_salt())
    store = wm.new_store()
    propose(store, ctx, 1)
    verdict(store, ctx, "accept", 1)
    propose(store, ctx, 2, fit="partial")
    propose(store, ctx, 2, arch="syn-arch-b", slot="[act]")
    verdict(store, ctx, "reject", 2, arch="syn-arch-b", slot="[act]")
    wm.save_store(store)

    assert wm.main(["coverage"]) == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["words"] == 2 and report["wordsWithZeroServable"] == 1
    assert report["servablePerArchetype"] == {"syn-arch-a": 1, "syn-arch-b": 0}
    assert (report["pending"], report["rejected"], report["stale"]) == (1, 1, 0)
    for text in ("zorp", "synmeaning", "synthetic-page", "w_"):
        assert text not in out

    assert wm.main(["delta", "--dry-run"]) == 0
    counts = json.loads(capsys.readouterr().out)
    assert counts == {"pairsToMatch": 1, "wordsAffected": 1, "archetypesAffected": 1}
    assert wm.load_store() == store  # a dry run changes nothing


def test_cli_without_snapshot_exits_cleanly(progress, capsys, monkeypatch):
    from english_engine import vocab_bank

    def missing(*a, **k):
        raise FileNotFoundError("/some/path/zorpsecret")

    monkeypatch.setattr(vocab_bank, "load_bank", missing)
    assert wm.main(["coverage"]) == 2
    out = capsys.readouterr().out
    assert "no vocabulary snapshot" in out and "zorpsecret" not in out
    monkeypatch.setattr(vocab_bank, "load_bank", lambda *a, **k: (_ for _ in ()).throw(ValueError("zorpsecret")))
    assert wm.main(["delta", "--dry-run"]) == 2
    assert "zorpsecret" not in capsys.readouterr().out


def test_dry_run_help_is_accurate(capsys):
    with pytest.raises(SystemExit):
        wm.main(["delta", "--help"])
    assert "salt file is created on the first run" in " ".join(capsys.readouterr().out.split())


def test_delta_requires_dry_run_and_corrupt_store_exits_cleanly(progress, capsys, monkeypatch):
    with pytest.raises(SystemExit):
        wm.main(["delta"])
    path = progress / "_english" / "word_matches.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    assert wm.main(["coverage"]) == 2
    assert "not changed" in capsys.readouterr().out
    assert path.read_text() == "{not json"


def test_module_makes_no_network_or_model_call():
    import inspect

    src = inspect.getsource(wm)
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


def test_validators_do_not_mutate_inputs():
    pair = good_pair()
    before = copy.deepcopy(pair)
    wm.validate_pair(pair)
    assert pair == before


ARCH_D = {"archetypeKey": "syn-arch-d", "status": "draft", "vocabSlots": [{"slot": "[thing]", "pos": ["noun"]}]}


def test_only_reviewed_archetypes_reach_the_matcher_context():
    for status in ("draft", "retired", "Reviewed", "REVIEWED", " reviewed", "approved", None):
        arch = (
            {**ARCH_D, "status": status} if status is not None else {k: v for k, v in ARCH_D.items() if k != "status"}
        )
        ctx = ctx_for([entry(1)], [*ARCHS, arch])
        assert set(ctx.archetypes) == {"syn-arch-a", "syn-arch-b"}
        assert set(ctx.slots) == {"syn-arch-a", "syn-arch-b"}


def test_delta_ignores_a_draft_archetype():
    store = wm.new_store()
    with_draft = wm.delta(store, ctx_for([entry(1)], [*ARCHS, ARCH_D]))
    assert with_draft == wm.delta(store, ctx_for([entry(1)]))
    assert all(key != "syn-arch-d" for _w, key in with_draft)


def test_promoting_a_draft_adds_exactly_that_archetypes_pairs_and_demoting_drops_them():
    store = wm.new_store()
    before = wm.delta(store, ctx_for([entry(1)], [*ARCHS, ARCH_D]))
    promoted = {**ARCH_D, "status": "reviewed"}
    ctx = ctx_for([entry(1)], [*ARCHS, promoted])
    after = wm.delta(store, ctx)
    assert sorted(set(after) - set(before)) == [(wid(1), "syn-arch-d")]
    assert set(before) <= set(after)
    propose(store, ctx, arch="syn-arch-d")
    verdict(store, ctx, "accept", arch="syn-arch-d")
    assert [m["archetypeKey"] for m in served(store, ctx)] == ["syn-arch-d"]
    demoted = ctx_for([entry(1)], [*ARCHS, {**promoted, "status": "draft"}])
    assert served(store, demoted) == []


def test_load_archetypes_path_is_filtered_by_build_context(tmp_path, monkeypatch):
    from english_engine import archetype_vault

    (tmp_path / "syn.json").write_text(json.dumps({"archetypes": [ARCH_A, ARCH_D]}), encoding="utf-8")
    monkeypatch.setattr(archetype_vault, "VAULT_DIR", tmp_path)
    loaded = wm.load_archetypes()
    assert {a["archetypeKey"] for a in loaded} == {"syn-arch-a", "syn-arch-d"}
    ctx = wm.build_context({"entries": [entry(1)]}, loaded, SALT)
    assert set(ctx.archetypes) == {"syn-arch-a"}
