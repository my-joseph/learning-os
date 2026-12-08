"""Tests for the personal English vocabulary bank (synthetic data only; no Notion calls)."""

import fcntl
import io
import json
import sys
import traceback

import pytest

from english_engine import vocab_bank as vb
from english_engine import word_session, word_stages

DICT = {"behave", "notice", "occurrence", "run", "give", "up", "stop", "happy"}


def rich(text):
    return [{"plain_text": text}] if text else []


def page(
    pid, title, *, types=(), meaning="", sentence="", status="Learning", source=None, created="2026-01-01T00:00:00.000Z"
):
    return {
        "id": pid,
        "created_time": created,
        "properties": {
            "Word": {"type": "title", "title": rich(title)},
            "Meaning": {"type": "rich_text", "rich_text": rich(meaning)},
            "Sentence": {"type": "rich_text", "rich_text": rich(sentence)},
            "Description": {"type": "rich_text", "rich_text": []},
            "From": {"type": "select", "select": {"name": source} if source else None},
            "Word Type": {"type": "multi_select", "multi_select": [{"name": t} for t in types]},
            "Process": {"type": "status", "status": {"name": status}},
            "Date": {"type": "created_time", "created_time": created},
        },
    }


def test_split_pos_handles_tags_with_and_without_space():
    assert vb.split_pos("Notice (v.)") == ("Notice", ["verb"])
    assert vb.split_pos("Occurence(n.)") == ("Occurence", ["noun"])
    assert vb.split_pos("Light (adj./n.)") == ("Light", ["adjective", "noun"])
    assert vb.split_pos("Bank (river)") == ("Bank (river)", [])


def test_normalize_merges_tag_and_word_type_without_duplicates():
    e = vb.normalize_page(page("1", "Notice (v.)", types=["Verb", "Noun"], meaning="สังเกต", source="Movies"))
    assert e["word"] == "Notice" and e["pos"] == ["verb", "noun"]
    assert e["meaningTh"] == "สังเกต" and e["source"] == "Movies" and e["status"] == "Learning"


def test_multiword_without_type_is_phrase():
    assert vb.normalize_page(page("1", "give up"))["pos"] == ["phrase"]


def test_flags_duplicate_spelling_and_gaps():
    bank = vb.build_bank(
        [
            page("1", "behave (v.)", meaning="ประพฤติ", sentence="Behave yourself."),
            page("2", "Behave", types=["Verb"], meaning="ประพฤติ", sentence="x"),
            page("3", "Occurence(n.)", meaning="การเกิดขึ้น", sentence="x"),
            page("4", "stopped", types=["Verb"], meaning="หยุด", sentence="x"),
            page("5", "happy"),
        ],
        DICT,
    )
    by_id = {e["id"]: e for e in bank["entries"]}
    assert "duplicate" in by_id["1"]["flags"] and "duplicate" in by_id["2"]["flags"]
    assert "check-spelling" in by_id["3"]["flags"]
    assert "check-spelling" not in by_id["4"]["flags"]  # stopped -> stop
    assert set(by_id["5"]["flags"]) == {"no-meaning", "no-sentence", "no-pos"}
    s = vb.stats(bank)
    assert s["duplicates"] == ["Behave", "behave"] and s["checkSpelling"] == ["Occurence"]


def test_select_filters_and_seeded_sample():
    bank = vb.build_bank(
        [
            page(
                str(i),
                f"word{i} (v.)" if i % 2 else f"word{i} (n.)",
                meaning="m",
                sentence="s" if i < 6 else "",
                status="Learning" if i < 4 else "Done",
            )
            for i in range(10)
        ],
        set(),
    )
    entries = bank["entries"]
    assert all("verb" in e["pos"] for e in vb.select(entries, pos="v"))
    assert len(vb.select(entries, status="learning")) == 4
    assert len(vb.select(entries, has_sentence=True)) == 6
    assert vb.select(entries, sample=3, seed=7) == vb.select(entries, sample=3, seed=7)
    assert len(vb.select(entries, sample=3, seed=7)) == 3


def test_save_and_load_use_progress_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "prog"))
    bank = vb.build_bank([page("1", "run (v.)", meaning="วิ่ง", sentence="I run.")], set())
    path = vb.save_bank(bank)
    assert path == tmp_path / "prog" / "_english" / "vocab.json"
    assert vb.load_bank()["entries"][0]["word"] == "run"
    source = json.loads(path.read_text(encoding="utf-8"))["source"]
    assert source["notionDatabase"] == vb.VOCAB_DB
    assert "readOnly" not in source


def test_cli_list_and_stats(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    vb.save_bank(vb.build_bank([page("1", "run (v.)", meaning="วิ่ง", sentence="I run."), page("2", "up")], set()))
    assert vb.main(["list", "--pos", "verb"]) == 0
    out = capsys.readouterr().out
    assert "run\tverb\tวิ่ง" in out and "(1 entries)" in out
    assert vb.main(["stats"]) == 0
    assert '"count": 2' in capsys.readouterr().out


def test_same_word_with_different_pos_is_not_duplicate():
    bank = vb.build_bank(
        [
            page("1", "Approach (v.)", meaning="m", sentence="s"),
            page("2", "Approach (n.)", meaning="m", sentence="s"),
            page("3", "Run (v.)", meaning="m", sentence="s"),
            page("4", "Run", meaning="m", sentence="s"),
            page("5", "Stop (v.)", meaning="m", sentence="s"),
            page("6", "stop (v./n.)", meaning="m", sentence="s"),
        ],
        DICT,
    )
    dup = {e["id"] for e in bank["entries"] if "duplicate" in e["flags"]}
    assert dup == {"3", "4", "5", "6"}


def test_known_words_file_clears_spelling_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path))
    vb.known_words_path().parent.mkdir(parents=True)
    vb.known_words_path().write_text("# confirmed\nClueless\n", encoding="utf-8")
    known = vb.load_known_words()
    bank = vb.build_bank(
        [page("1", "Clueless", meaning="m", sentence="s"), page("2", "Zzyzx", meaning="m")], DICT, known
    )
    flags = {e["word"]: e["flags"] for e in bank["entries"]}
    assert "check-spelling" not in flags["Clueless"] and "check-spelling" in flags["Zzyzx"]


def test_normalize_reads_scene_fields_and_defaults_to_empty():
    scene = {
        "Where I met it": {"type": "rich_text", "rich_text": rich("synthetic scene")},
        "Original line": {"type": "rich_text", "rich_text": rich("synthetic line")},
        "What I’d use it for": {"type": "rich_text", "rich_text": rich("synthetic use")},  # curly apostrophe
    }
    full = page("1", "Alpha")
    full["properties"].update(scene)
    e = vb.normalize_page(full)
    assert (e["metIn"], e["originalLine"], e["useFor"]) == ("synthetic scene", "synthetic line", "synthetic use")
    empty = vb.normalize_page(page("2", "Beta"))
    assert (empty["metIn"], empty["originalLine"], empty["useFor"]) == ("", "", "")


def test_old_snapshot_without_scene_fields_still_loads():
    path = vb.bank_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"entries": [{"id": "1", "word": "alpha", "pos": [], "flags": [], "sentence": ""}]}))
    bank = vb.load_bank(path)
    entry = bank["entries"][0]
    assert (entry["metIn"], entry["originalLine"], entry["useFor"]) == ("", "", "")


def _entry_with_private_fields():
    e = vb.normalize_page(page("1", "Alpha", meaning="synthetic meaning"))
    e.update({"metIn": "SCENE-SENTINEL", "originalLine": "LINE-SENTINEL", "useFor": "USE-SENTINEL"})
    return e


def test_list_text_and_json_never_print_private_scene_fields(tmp_path, monkeypatch, capsys):
    bank = {"entries": [_entry_with_private_fields()]}
    path = tmp_path / "progress" / "_english" / "vocab.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(bank))
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "progress"))
    for argv in (["list"], ["list", "--json"], ["list", "--sample", "1", "--seed", "1", "--json"], ["stats"]):
        assert vb.main(argv) == 0
        out = capsys.readouterr().out
        assert "SCENE-SENTINEL" not in out and "LINE-SENTINEL" not in out
        assert "originalLine" not in out and "metIn" not in out
    vb.main(["list", "--json"])
    assert "USE-SENTINEL" in capsys.readouterr().out  # useFor may be shown


def test_select_strips_private_fields_unless_asked():
    entries = [_entry_with_private_fields()]
    row = vb.select(entries)[0]
    assert "metIn" not in row and "originalLine" not in row and row["useFor"] == "USE-SENTINEL"
    assert vb.select(entries, include_private=True)[0]["originalLine"] == "LINE-SENTINEL"


def test_add_property_mapping_and_defaults():
    validated = vb.validate_new_word(
        {
            "word": "  give up  ",
            "pos": [" n ", "phrasal verb", "Noun", "PHRASE", "V", "adj", "adv", "prep", "conj"],
            "meaningTh": " gloss ",
            "sentence": " sentence ",
            "note": " note ",
            "useFor": " intent ",
            "metIn": " scene ",
            "originalLine": " line ",
            "source": " Custom tag ",
            "status": " Pending review ",
            "allowDuplicate": True,
        }
    )
    assert validated["allowDuplicate"] is True
    assert vb.build_notion_properties(validated) == {
        "Word": {"title": [{"type": "text", "text": {"content": "give up"}}]},
        "Word Type": {
            "multi_select": [
                {"name": name}
                for name in ("Noun", "Phrase", "Verb", "Adjective", "Adverb", "Preposition", "Conjunction")
            ]
        },
        "Meaning": {"rich_text": [{"type": "text", "text": {"content": "gloss"}}]},
        "Sentence": {"rich_text": [{"type": "text", "text": {"content": "sentence"}}]},
        "Description": {"rich_text": [{"type": "text", "text": {"content": "note"}}]},
        "What I'd use it for": {"rich_text": [{"type": "text", "text": {"content": "intent"}}]},
        "Where I met it": {"rich_text": [{"type": "text", "text": {"content": "scene"}}]},
        "Original line": {"rich_text": [{"type": "text", "text": {"content": "line"}}]},
        "From": {"select": {"name": "Custom tag"}},
        "Process": {"status": {"name": "Pending review"}},
    }
    minimal = vb.validate_new_word({"word": "run", "pos": [], "note": "   "})
    assert minimal["allowDuplicate"] is False
    assert vb.build_notion_properties(minimal) == {
        "Word": {"title": [{"type": "text", "text": {"content": "run"}}]},
        "Process": {"status": {"name": "New word"}},
    }


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ({}, "empty_word"),
        ({"word": "   "}, "empty_word"),
        ([], "bad_request"),
        ({"word": 42}, "bad_request"),
        ({"word": "run", "other": "text"}, "bad_request"),
        ({"word": "r" * 121}, "bad_request"),
        ({"word": "run", "metIn": "s" * 301}, "bad_request"),
        ({"word": "run", "sentence": "s" * 501}, "bad_request"),
        ({"word": "run", "meaningTh": None}, "bad_request"),
        ({"word": "run", "note": "x\x00"}, "bad_request"),
        ({"word": "run ", "originalLine": "x\x7f"}, "bad_request"),
        ({"word": "run", "pos": ["n\t"]}, "bad_request"),
        ({"word": "run", "status": "Learning\n"}, "bad_request"),
        ({"word": "run", "source": "\tMovies"}, "bad_request"),
        ({"word": "run", "allowDuplicate": 1}, "bad_request"),
        ({"word": "run", "pos": "noun"}, "invalid_pos"),
        ({"word": "run", "pos": [42]}, "invalid_pos"),
        ({"word": "run", "pos": ["pronoun"]}, "invalid_pos"),
        ({"word": "run", "source": "Movies,Coding"}, "invalid_source"),
        ({"word": "run", "source": "s" * 41}, "invalid_source"),
        ({"word": "run", "status": "Done"}, "invalid_status"),
        ({"word": "run", "status": "draft"}, "invalid_status"),
        ({"word": "run", "status": "DRAFT"}, "invalid_status"),
        ({"word": "run", "status": "Draft\n"}, "bad_request"),
        ({"word": "run", "status": ""}, "invalid_status"),
        ({"word": "", "status": "Draft"}, "empty_word"),
    ],
)
def test_add_validation_errors_are_codes_only(payload, error):
    with pytest.raises(vb.VocabAddError) as exc:
        vb.validate_new_word(payload)
    assert exc.value.code == str(exc.value) == error


def no_notion(*args, **kwargs):
    pytest.fail("This path must never call Notion")


def fake_created_page(properties, page_id="new-page"):
    # Model the shape of a Notion page response, including plain_text.
    response = {}
    for name, prop in properties.items():
        ((kind, value),) = prop.items()
        if kind in ("title", "rich_text"):
            value = rich(value[0]["text"]["content"])
        response[name] = {"type": kind, kind: value}
    return {"id": page_id, "properties": response, "created_time": "2026-03-01T00:00:00.000Z"}


@pytest.mark.parametrize("echo_scenes", [True, False])
def test_add_live_syncs_scenes_and_creates_plan_entry(monkeypatch, capsys, caplog, echo_scenes):
    monkeypatch.setattr(vb, "_load_dictionary", lambda: set())
    payload = {
        "word": "run",
        "pos": ["v"],
        "sentence": "I run every morning before school.",
        "useFor": "Move quickly on foot.",
        "metIn": "SCENE-SECRET",
        "originalLine": "LINE-SECRET",
    }

    def create(method, endpoint, token, body, *, max_retries):
        assert (method, endpoint, token, max_retries) == ("POST", "pages", "test-token", 1)
        assert body["parent"] == {"database_id": "test-db"}
        assert body["properties"]["Where I met it"] == {
            "rich_text": [{"type": "text", "text": {"content": payload["metIn"]}}]
        }
        assert body["properties"]["Original line"] == {
            "rich_text": [{"type": "text", "text": {"content": payload["originalLine"]}}]
        }
        assert not vb.bank_path().exists()
        # A second open of the My words lock cannot acquire it during POST.
        with (vb.bank_path().parent / ".word_stages.lock").open("a") as lock:
            with pytest.raises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        response = fake_created_page(body["properties"])
        if not echo_scenes:
            del response["properties"]["Where I met it"]
            del response["properties"]["Original line"]
        return response

    monkeypatch.setattr(vb, "notion_request", create)
    result = vb.add_word(payload, token="test-token", db_id="test-db")
    word_id = word_stages.opaque_word_id("new-page")
    assert result == {
        "ok": True,
        "wordId": word_id,
        "notionSynced": True,
        "localSynced": True,
        "entryCount": 1,
        "flags": ["no-meaning"],
        "playableInMyWords": True,
    }
    assert capsys.readouterr() == ("", "")
    assert caplog.text == ""
    bank = vb.load_bank()
    assert bank["source"] == {"notionDatabase": "test-db"}
    assert bank["count"] == 1 and bank["syncedAt"]
    assert bank["entries"][0]["metIn"] == "SCENE-SECRET"
    assert bank["entries"][0]["originalLine"] == "LINE-SECRET"
    assert word_session.plan("2030-01-01")["new"] == [{"wordId": word_id}]


def test_add_pilot_merges_legacy_bank_and_checks_duplicates(monkeypatch):
    monkeypatch.setenv("LEARNINGOS_PILOT", "1")
    monkeypatch.setattr(vb, "notion_request", no_notion)
    monkeypatch.setattr(vb, "load_env", no_notion)
    monkeypatch.setattr(vb, "_load_dictionary", lambda: {"stop"})
    bank = vb.build_bank([page("old", "Glorb (n.)")], set())
    for key in ("metIn", "originalLine", "useFor"):
        del bank["entries"][0][key]
    bank["source"]["readOnly"] = True
    vb.save_bank(bank)
    vb.known_words_path().write_text("glorb\n", encoding="utf-8")

    with pytest.raises(vb.VocabAddError, match="^duplicate_word$"):
        vb.add_word({"word": "GLORB", "pos": ["noun"]})
    verb = vb.add_word({"word": "Glorb", "pos": ["verb"], "metIn": "scene", "originalLine": "line"})
    duplicate = vb.add_word({"word": "Glorb", "pos": ["verb"], "allowDuplicate": True})
    assert verb["pilot"] and not verb["notionSynced"] and verb["localSynced"]
    assert verb["entryCount"] == 2 and duplicate["entryCount"] == 3
    assert verb["wordId"] != duplicate["wordId"]
    bank = vb.load_bank()
    assert bank["source"]["notionDatabase"] == vb.VOCAB_DB
    assert "readOnly" not in bank["source"]
    assert bank["count"] == 3
    old, first, second = bank["entries"]
    assert old["id"] == "old" and all(old[key] == "" for key in ("metIn", "originalLine", "useFor"))
    assert (first["metIn"], first["originalLine"]) == ("scene", "line")
    assert "duplicate" not in old["flags"]
    for entry, result in ((first, verb), (second, duplicate)):
        assert entry["id"].startswith("pilot-")
        assert result["wordId"] == word_stages.opaque_word_id(entry["id"])
        assert "duplicate" in entry["flags"]
    assert all("check-spelling" not in entry["flags"] for entry in bank["entries"])


@pytest.mark.parametrize("use_env", [True, False])
def test_dry_run_checks_bank_without_updating_it(monkeypatch, use_env):
    monkeypatch.setenv("LEARNINGOS_PILOT", "1")
    if use_env:
        monkeypatch.setenv("NOTION_DRY_RUN", "1")
    monkeypatch.setattr(vb, "load_env", no_notion)
    monkeypatch.setattr(vb, "notion_request", no_notion)
    monkeypatch.setattr(vb, "_load_dictionary", lambda: DICT)
    payload = {"word": "run", "pos": ["v"]}
    assert vb.add_word(payload, dry_run=not use_env) == {
        "ok": True,
        "dryRun": True,
        "notionSynced": False,
        "localSynced": False,
        "flags": ["no-meaning", "no-sentence"],
        "playableInMyWords": False,
    }
    assert not vb.bank_path().exists()
    path = vb.save_bank(vb.build_bank([page("old", "run", types=["Verb"])], DICT))
    original = path.read_bytes()
    with pytest.raises(vb.VocabAddError, match="^duplicate_word$"):
        vb.add_word(payload, dry_run=not use_env)
    assert "duplicate" in vb.add_word({**payload, "allowDuplicate": True}, dry_run=not use_env)["flags"]
    assert path.read_bytes() == original


@pytest.mark.parametrize("invalid", [b"secret invalid JSON", b"\xff", b"[]", b'{"entries":{}}'])
def test_add_refuses_corrupt_bank(monkeypatch, invalid):
    monkeypatch.setattr(vb, "notion_request", no_notion)
    path = vb.bank_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(invalid)
    with pytest.raises(vb.VocabAddError, match="^corrupt_bank$"):
        vb.add_word({"word": "run"}, token="test-token")
    assert path.read_bytes() == invalid


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (None, "missing_notion_token"),
        (RuntimeError("HTTP 400: private-body"), "notion_rejected"),
        (RuntimeError("HTTP 401: private-body"), "notion_rejected"),
        (RuntimeError("HTTP 403: private-body"), "notion_rejected"),
        (RuntimeError("HTTP 404: private-body"), "notion_rejected"),
        (RuntimeError("HTTP 429: private-body"), "notion_unavailable"),
        (RuntimeError("HTTP 503: private-body"), "notion_unavailable"),
        (TimeoutError("private-body"), "notion_unavailable"),
    ],
)
def test_add_notion_failures_leave_bank_untouched(monkeypatch, failure, error):
    path = vb.save_bank(vb.build_bank([page("old", "stop")], DICT))
    original = path.read_bytes()
    monkeypatch.setattr(vb, "load_env", lambda: {"NOTION_TOKEN": "test-token"} if failure else {})

    def create(method, endpoint, token, body, **kwargs):
        if failure is None:
            no_notion()
        assert token == "test-token"
        raise failure

    monkeypatch.setattr(vb, "notion_request", create)
    with pytest.raises(vb.VocabAddError, match=f"^{error}$") as exc:
        vb.add_word({"word": "run"})
    assert "private-body" not in "".join(traceback.format_exception(exc.value))
    assert path.read_bytes() == original


def test_sync_refreshes_scene_fields_from_notion(monkeypatch, capsys):
    saved = page("new-page", "run")
    saved["properties"]["Where I met it"] = {"type": "rich_text", "rich_text": rich("OLD-SCENE")}
    saved["properties"]["Original line"] = {"type": "rich_text", "rich_text": rich("OLD-LINE")}
    vb.save_bank(vb.build_bank([saved], DICT))
    remote = page("new-page", "run")
    remote["properties"]["Where I met it"] = {"type": "rich_text", "rich_text": rich("NEW-SCENE")}
    remote["properties"]["Original line"] = {"type": "rich_text", "rich_text": []}
    monkeypatch.setenv("NOTION_TOKEN", "test-token")
    monkeypatch.setattr(vb, "fetch_pages", lambda token: [remote, page("other", "stop")])
    assert vb.main(["sync"]) == 0
    out, err = capsys.readouterr()
    assert err == ""
    assert all(value not in out for value in ("OLD-SCENE", "OLD-LINE", "NEW-SCENE", "test-token"))
    by_id = {entry["id"]: entry for entry in vb.load_bank()["entries"]}
    assert by_id["new-page"]["metIn"] == "NEW-SCENE"
    assert by_id["new-page"]["originalLine"] == ""
    assert by_id["other"]["metIn"] == ""


@pytest.mark.parametrize("case", ["success", "notion_error", "save_error", "bad_json", "cli_text"])
def test_add_cli_keeps_payload_and_token_private(monkeypatch, capsys, case):
    secret = {
        "word": "TestSecretWord",
        "metIn": "SCENE-SECRET",
        "originalLine": "LINE-SECRET",
        "meaningTh": "MEANING-SECRET",
        "sentence": "SENTENCE-SECRET",
        "useFor": "USE-SECRET",
        "note": "NOTE-SECRET",
    }
    token = "secret_tok"
    monkeypatch.setenv("NOTION_TOKEN", token)
    monkeypatch.setattr(vb, "load_env", no_notion)

    def create(method, endpoint, resolved_token, body, **kwargs):
        assert resolved_token == token
        if case == "notion_error":
            raise RuntimeError(f"HTTP 400: {token} {secret}")
        if case in ("bad_json", "cli_text"):
            no_notion()
        return fake_created_page(body["properties"])

    def fail_save(*args):
        raise OSError(f"{token} {secret}")

    monkeypatch.setattr(vb, "notion_request", create)
    if case == "save_error":
        monkeypatch.setattr(vb, "save_bank", fail_save)
    raw = json.dumps(secret)
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw + raw if case == "bad_json" else raw))
    argv = ["add", "--stdin-json"]
    if case == "cli_text":
        argv.append(secret["word"])
    assert vb.main(argv) == (0 if case == "success" else 1)
    out, err = capsys.readouterr()
    assert err == "" and out.count("\n") == 1
    for value in [*secret.values(), token]:
        assert value not in out
    result = json.loads(out)
    if case == "success":
        assert result["ok"] and result["wordId"] == word_stages.opaque_word_id("new-page")
    elif case == "save_error":
        assert result == {"ok": False, "error": "local_save_failed", "notionSynced": True, "localSynced": False}
    else:
        assert result == {"ok": False, "error": "notion_rejected" if case == "notion_error" else "bad_request"}


def test_draft_status_is_accepted_with_only_a_word_and_normalises_whitespace():
    assert vb.validate_new_word({"word": "run", "status": "Draft"})["status"] == "Draft"
    assert vb.validate_new_word({"word": "run", "status": " Draft "})["status"] == "Draft"
    assert vb.validate_new_word({"word": "run"})["status"] == "New word"
    kept = vb.validate_new_word({"word": "run", "status": "Draft", "meaningTh": "x", "allowDuplicate": True})
    assert (kept["meaningTh"], kept["allowDuplicate"]) == ("x", True)
    assert vb.build_notion_properties(vb.validate_new_word({"word": "run", "status": "Draft"}))["Process"] == {
        "status": {"name": "Draft"}
    }


def test_draft_word_is_never_playable_even_with_full_detail(monkeypatch):
    monkeypatch.setenv("LEARNINGOS_PILOT", "1")
    monkeypatch.setattr(vb, "notion_request", no_notion)
    monkeypatch.setattr(vb, "load_env", no_notion)
    monkeypatch.setattr(vb, "_load_dictionary", lambda: {"glimbar"})
    detail = {"pos": ["noun"], "meaningTh": "m", "sentence": "She put the glimbar away.", "useFor": "a tool for people"}
    normal = vb.add_word({"word": "Glimbar", **detail, "allowDuplicate": True})
    draft = vb.add_word({"word": "Glimbar", **detail, "allowDuplicate": True, "status": "Draft"})
    assert normal["playableInMyWords"] is True
    assert draft["playableInMyWords"] is False
    assert vb.is_draft({"status": "Draft"}) and vb.is_draft({"status": " draft "})
    assert not vb.is_draft({"status": "New word"}) and not vb.is_draft({"status": None}) and not vb.is_draft({})


def test_playable_check_ignores_drafts_in_the_distractor_pool(monkeypatch):
    monkeypatch.setenv("LEARNINGOS_PILOT", "1")
    monkeypatch.setattr(vb, "notion_request", no_notion)
    monkeypatch.setattr(vb, "load_env", no_notion)
    monkeypatch.setattr(vb, "_load_dictionary", lambda: {"glimbar"})
    seen_pools = []
    real = vb.word_items.build_items

    def spy(entry, stage, *, pool, **kwargs):
        seen_pools.append(list(pool))
        return real(entry, stage, pool=pool, **kwargs)

    monkeypatch.setattr(vb.word_items, "build_items", spy)
    vb.add_word({"word": "Draftone", "pos": ["noun"], "status": "Draft", "useFor": "a thing for a quiet town"})
    seen_pools.clear()
    vb.add_word({"word": "Glimbar", "pos": ["noun"], "useFor": "a tool for people", "sentence": "A glimbar sat here."})
    assert seen_pools and all(not any(vb.is_draft(e) for e in pool) for pool in seen_pools)
