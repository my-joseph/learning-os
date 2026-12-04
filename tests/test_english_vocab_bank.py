"""Tests for the personal English vocabulary bank (synthetic data only; no Notion calls)."""

import json

from english_engine import vocab_bank as vb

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
    assert json.loads(path.read_text(encoding="utf-8"))["source"]["readOnly"] is True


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


def test_old_snapshot_without_scene_fields_still_loads(tmp_path):
    path = tmp_path / "vocab.json"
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
