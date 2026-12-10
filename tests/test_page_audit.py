"""scripts/page_audit.py: v4 page checks (rules/02 §7a), read-only and the same verdict for every agent."""

from scripts import page_audit as pa


def _rt(text, mention=False):
    if mention:
        return {"type": "mention", "plain_text": text}
    return {"type": "text", "plain_text": text, "text": {"content": text}}


def blk(kind, text="", mention=False):
    return {"type": kind, kind: {"rich_text": [_rt(text, mention)] if text else []}}


def unit_page(example2="Example 2 (L2 — Reverse): find the input", figure=True, recall=4, why=True):
    callout = {"type": "callout", "callout": {"rich_text": [_rt("Resource: "), _rt("OpenStax", mention=True)]}}
    blocks = [callout, blk("heading_2", "1. Core Concepts & Intuition"), blk("paragraph", "idea")]
    if figure:
        blocks.append({"type": "image", "image": {}})
    blocks += [blk("heading_2", "2. Key Formulas & Decision Rules"), blk("paragraph", "f")]
    if why:
        blocks.append(blk("toggle", "Why this works"))
    blocks += [
        blk("heading_2", "3. Worked Examples"),
        blk("heading_3", "Example 1 (L1 — Direct): a"),
        blk("heading_3", example2),
        blk("heading_3", "Example 3 (L3 — Trap Contrast): c"),
        blk("heading_2", "4. Unit Practice Guide"),
        blk("heading_2", "5. Active Recall Questions"),
        *[blk("toggle", f"Q{i}") for i in range(recall)],
        blk("heading_2", "6. My Implementation & Mistake Log"),
        blk("heading_2", "7. Completion Checklist & Mastery Review"),
    ]
    return blocks


PROPS = {
    "Learning Objective": {"type": "rich_text", "rich_text": [{"plain_text": "x"}]},
    "Expected Output": {"type": "rich_text", "rich_text": [{"plain_text": "y"}]},
    "Resources": {"type": "relation", "relation": [{"id": "r"}]},
    "Status": {"type": "status", "status": {"name": "In progress"}},
}


def test_complete_unit_page_passes():
    assert pa.audit_page("MTH-T09-C01-U01", unit_page(), PROPS) == ("content", [])


def test_unit_page_problems_are_named():
    props = {**PROPS, "Resources": {"type": "relation", "relation": []}}
    page = unit_page(example2="Example 2 (L2 — Multi-Step): longer", figure=False, recall=2, why=False)
    _, found = pa.audit_page("MTH-T09-C01-U01", page, props)
    msgs = " | ".join(m for _, m in found)
    assert "property 'Resources' is empty" in msgs
    assert "an L2 example must be Reverse or Translation" in msgs
    assert "no 'Why this works' toggle" in msgs
    assert "2 Active Recall toggles" in msgs
    assert any(level == "WARN" and "no figure in section 1" in m for level, m in found)


def test_older_pages_with_untagged_examples_and_old_headings_are_accepted():
    page = unit_page()
    page[page.index(next(b for b in page if pa.text_of(b).startswith("Example 1")))] = blk(
        "heading_3", "Example 1: Multiplying roots"
    )
    assert pa.audit_page("MTH-T09-C01-U01", page, PROPS)[1] == []


def test_empty_pages_fail_only_when_started():
    blank = [{"type": "paragraph", "paragraph": {"rich_text": []}}]
    assert pa.audit_page(
        "MTH-T09-C01-U02", blank, {"Status": {"type": "status", "status": {"name": "Not started"}}}
    ) == (
        "empty",
        [],
    )
    state, found = pa.audit_page("MTH-T09-C01-U02", blank, PROPS)
    assert state == "empty" and "run the start-unit skill" in found[0][1]


def test_chapter_sections_and_scope():
    page = [
        {"type": "callout", "callout": {"rich_text": [_rt("T", mention=True)]}},
        blk("heading_2", "1. Chapter Role"),
        blk("heading_2", "2. Core Mathematical Concepts & Formulas"),
        blk("heading_2", "Look-Alike Problems Across Units"),
        blk("heading_2", "5. Chapter Practice Guide"),
        blk("heading_2", "Cross-Unit Active Recall"),
        *[blk("toggle", "q") for _ in range(3)],
        blk("heading_2", "6. Summary & Spaced Review Guide"),
        blk("paragraph", "see [[MTH-X]]"),
    ]
    _, found = pa.audit_page("MTH-T09-C01", page, {})
    assert [m for _, m in found] == ["unresolved [[...]] text in 1 block(s): 'see [[MTH-X]]'"]
    ids = {"MTH-T09": {"id": "a"}, "MTH-T09-C01": {"id": "b"}, "MTH-T09-C01-U01": {"id": "c"}, "MTH-T10": {"id": "d"}}
    assert pa.codes_in_scope("MTH-T09", ids) == ["MTH-T09", "MTH-T09-C01", "MTH-T09-C01-U01"]


def test_caption_with_plain_text_math_fails():
    page = unit_page()
    img = next(b for b in page if b["type"] == "image")
    img["image"] = {"caption": [{"type": "text", "plain_text": "Squaring sqrt(x + 2) = x gives x^2"}]}
    _, found = pa.audit_page("MTH-T09-C01-U01", page, PROPS)
    assert any("image 1 caption has math as plain text" in m and "--recaption 1=" in m for _, m in found)
    img["image"] = {"caption": [{"type": "text", "plain_text": "Squaring "}, {"type": "equation", "plain_text": "x^2"}]}
    assert pa.audit_page("MTH-T09-C01-U01", page, PROPS)[1] == []


def _code(text="const x = 1;"):
    return {"type": "code", "code": {"language": "typescript", "rich_text": [_rt(text)]}}


def prg_unit_page(
    example2="Example 2 (L2 — Edge Case): empty input",
    example3="Example 3 (L3 — Bug Contrast): off-by-one",
    code_s1=True,
    code_s3=True,
    recall=3,
    why=True,
):
    callout = {"type": "callout", "callout": {"rich_text": [_rt("Resource: "), _rt("MDN", mention=True)]}}
    blocks = [callout, blk("heading_2", "1. Core Concepts & Mental Model"), blk("paragraph", "idea")]
    if code_s1:
        blocks.append(_code())
    blocks += [blk("heading_2", "2. Core Patterns"), blk("paragraph", "pattern")]
    if why:
        blocks.append(blk("toggle", "Why this works"))
    blocks += [
        blk("heading_2", "3. Worked Code Examples"),
        blk("heading_3", "Example 1 (L1 — Direct): basic"),
        blk("heading_3", example2),
        blk("heading_3", example3),
    ]
    if code_s3:
        blocks.append(_code())
    blocks += [
        blk("heading_2", "4. Practice Guide"),
        blk("heading_2", "5. Active Recall"),
        *[blk("toggle", f"Q{i}") for i in range(recall)],
        blk("heading_2", "6. My Implementation & Mistake Log"),
        blk("heading_2", "7. Completion Checklist"),
    ]
    return blocks


def test_prg_unit_page_passes_without_figure_warning():
    assert pa.audit_page("PRG-T01-C03-U01", prg_unit_page(), PROPS) == ("content", [])
    assert pa.audit_page("PRG-T01-C03-U01", prg_unit_page(example2="Example 2 (L2 — Refactor): extract"), PROPS) == (
        "content",
        [],
    )


def test_prg_unit_page_warns_on_missing_code_and_fails_bad_examples():
    page = prg_unit_page(
        example2="Example 2 (L2 — Reverse): wrong",
        example3="Example 3 (L3 — Trap Contrast): wrong",
        code_s1=False,
        code_s3=False,
        recall=2,
        why=False,
    )
    _, found = pa.audit_page("PRG-T01-C03-U01", page, PROPS)
    msgs = " | ".join(m for _, m in found)
    assert "no figure" not in msgs
    assert any(lvl == "WARN" and "no code block in section 1" in m for lvl, m in found)
    assert any(lvl == "WARN" and "no code block in section 3" in m for lvl, m in found)
    assert "an L2 example must be Edge Case or Refactor" in msgs
    assert "an L3 example must be Bug Contrast" in msgs
    assert "no 'Why this works' toggle" in msgs
    assert "2 Active Recall toggles" in msgs


def test_prg_unresolved_mention_ignores_code_and_nested_array_literals():
    page = prg_unit_page()
    page.append(blk("paragraph", "A nested array like [[1, 2]] is valid."))
    page.append(_code("const ref = '[[PRG-T01-C01]]';"))
    assert pa.audit_page("PRG-T01-C03-U01", page, PROPS) == ("content", [])

    page.append(blk("paragraph", "Broken link [[PRG-T01-C01]] in prose."))
    _, found = pa.audit_page("PRG-T01-C03-U01", page, PROPS)
    assert len(found) == 1 and "unresolved [[...]] text" in found[0][1]


def test_prg_older_t00_t01_headings_accepted():
    page = prg_unit_page()
    for i, b in enumerate(page):
        t = pa.text_of(b)
        if t.startswith("1. Core Concepts"):
            page[i] = blk("heading_2", "Runtime Mechanics & Mental Model")
        elif t.startswith("2. Core Patterns"):
            page[i] = blk("heading_2", "Code Examples & Engineering Patterns")
        elif t.startswith("4. Practice Guide"):
            page[i] = blk("heading_2", "Practical Exercise & Debugging Task")
    assert pa.audit_page("PRG-T01-C01-U01", page, PROPS) == ("content", [])


def test_prg_chapter_lab_warning_only_when_chapter_has_lab():
    chapter_blocks = [
        {"type": "callout", "callout": {"rich_text": [_rt("T", mention=True)]}},
        blk("heading_2", "1. Chapter Role"),
        blk("heading_2", "2. Core Invariants"),
        blk("heading_2", "3. Look-Alike Problems"),
        blk("heading_2", "4. Chapter Practice Guide"),
        blk("heading_2", "5. Cross-Unit Active Recall"),
        *[blk("toggle", "q") for _ in range(3)],
        blk("heading_2", "6. Summary"),
    ]
    assert pa.audit_page("PRG-T00-C01", chapter_blocks, {}) == ("content", [])
    _, found = pa.audit_page("PRG-T01-C01", chapter_blocks, {})
    assert found == [("WARN", "missing 'Chapter Lab' section (curriculum v2 §4)")]
    chapter_blocks.append(blk("heading_2", "Chapter Lab"))
    assert pa.audit_page("PRG-T01-C01", chapter_blocks, {}) == ("content", [])


# --- scope: recursive default vs --exact (health-check page audit) ---

ID_MAP = {
    "MTH-T02": {"id": "t"},
    "MTH-T02-C04": {"id": "c4"},
    "MTH-T02-C04-U01": {"id": "u1"},
    "MTH-T02-C04-U02": {"id": "u2"},
    "MTH-T02-C040": {"id": "c40"},
    "MTH-T02-C040-U01": {"id": "u40"},
    "MTH-T02-C05": "not-a-dict",
    "MTH-T02-C06-U01": {"id": "u6"},
}


def _run(monkeypatch, tmp_path, capsys, argv, id_map=ID_MAP):
    import json

    import notion_sync.client as nc

    (tmp_path / "id_map.json").write_text(json.dumps(id_map), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    audited = []
    monkeypatch.setattr(nc, "load_env", lambda: {"NOTION_TOKEN": "x"})
    monkeypatch.setattr(nc, "require_token", lambda t: t)
    monkeypatch.setattr(nc, "notion_request", lambda m, path, tok: {"properties": {}})
    monkeypatch.setattr(nc, "get_all_blocks", lambda pid, tok: audited.append(pid) or [])
    rc = pa.main(argv)
    return rc, audited, capsys.readouterr()


def test_default_scope_is_recursive_and_unchanged(monkeypatch, tmp_path, capsys):
    rc, audited, _ = _run(monkeypatch, tmp_path, capsys, ["MTH-T02-C04"])
    assert sorted(audited) == ["c4", "u1", "u2"]  # chapter + its units, not the C040 lookalike
    assert rc == 0


def test_exact_chapter_returns_only_the_chapter(monkeypatch, tmp_path, capsys):
    _, audited, _ = _run(monkeypatch, tmp_path, capsys, ["--exact", "MTH-T02-C04"])
    assert audited == ["c4"]


def test_exact_unit_returns_only_itself(monkeypatch, tmp_path, capsys):
    _, audited, _ = _run(monkeypatch, tmp_path, capsys, ["--exact", "MTH-T02-C04-U02"])
    assert audited == ["u2"]


def test_exact_unknown_or_non_dict_code_exits_2(monkeypatch, tmp_path, capsys):
    for bad in ("MTH-T02-C99", "MTH-T02-C05", "MTH-T02-C0", "NOPE"):
        rc, audited, out = _run(monkeypatch, tmp_path, capsys, ["--exact", "MTH-T02-C04", bad])
        assert (rc, audited) == (2, [])
        assert bad in out.err


def test_exact_several_codes_dedup(monkeypatch, tmp_path, capsys):
    _, audited, _ = _run(monkeypatch, tmp_path, capsys, ["--exact", "MTH-T02-C04-U01", "MTH-T02-C04-U01", "MTH-T02"])
    assert sorted(audited) == ["t", "u1"]


def test_parent_chapters_audited_once_and_missing_reported(monkeypatch, tmp_path, capsys):
    argv = ["--exact", "--with-parent-chapters", "MTH-T02-C04-U01", "MTH-T02-C04-U02", "MTH-T02-C06-U01"]
    rc, audited, out = _run(monkeypatch, tmp_path, capsys, argv)
    assert sorted(audited) == ["c4", "u1", "u2", "u6"]  # C04 once; C06 absent from id_map; no sibling/lookalike units
    assert "MTH-T02-C06" in out.err
    assert rc == 0


def test_non_dict_parent_chapter_counts_as_missing():
    codes, missing = pa.with_parent_chapters(["MTH-T02-C05-U01"], {"MTH-T02-C05": "x", "MTH-T02-C05-U01": {"id": "u"}})
    assert codes == ["MTH-T02-C05-U01"] and missing == ["MTH-T02-C05"]


def test_with_parent_chapters_requires_exact(monkeypatch, tmp_path, capsys):
    import pytest

    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, tmp_path, capsys, ["--with-parent-chapters", "MTH-T02-C04-U01"])
    assert exc.value.code == 2


def test_health_check_skill_names_exact_page_audit_and_units_db():
    from pathlib import Path

    from notion_sync import id_map

    skill = (Path(__file__).resolve().parents[1] / ".claude/skills/health-check/SKILL.md").read_text(encoding="utf-8")
    assert hasattr(id_map, "UNITS_DB") and hasattr(id_map, "query_all")
    assert "notion_sync.id_map" in skill and "UNITS_DB" in skill
    assert "page_audit --exact" in skill
    assert "`UNITS_DB` read-only from `id_map.json`" not in skill
    assert "sandbox_apply: Operation not permitted" in skill
    assert "scripts.nested_sandbox_ids" in skill and "shared lint toolkit" in skill
    assert "0 active units" in skill and "2>&1" in skill and "`Full ID`" in skill


def test_nested_sandbox_sentence_matches_sandbox_code():
    from pathlib import Path

    from scripts import nested_sandbox_ids as nsi

    src = (Path(__file__).resolve().parents[1] / "code_engine/sandbox.py").read_text(encoding="utf-8")
    assert nsi.SENTENCE.split(";")[0] in src and "refusing unconfined PRG execution." in src
    assert all((Path(__file__).resolve().parents[1] / f).is_file() for f in nsi.ALLOWLIST)
    for nid in nsi.ALLOWLIST_NODES:
        path, _, name = nid.partition("::")
        assert (Path(__file__).resolve().parents[1] / path).is_file() and nid.rsplit("::", 1)[-1] in (
            Path(__file__).resolve().parents[1] / path
        ).read_text(encoding="utf-8")


def _junit(tmp_path, cases):
    """cases: (classname, name, message_attr_or_None, text_or_None); (cls, name, None, None) is a passed test."""
    from xml.sax.saxutils import quoteattr

    items = []
    for cls, name, message, text in cases:
        fail = ""
        if message is not None or text is not None:
            fail = f"<failure message={quoteattr(message or '')}>{(text or '').replace('&', '&amp;').replace('<', '&lt;')}</failure>"
        items.append(f"<testcase classname={quoteattr(cls)} name={quoteattr(name)}>{fail}</testcase>")
    path = tmp_path / "a.xml"
    path.write_text(f"<testsuites><testsuite>{''.join(items)}</testsuite></testsuites>", encoding="utf-8")
    return str(path)


LISTING = (
    "    def run():\n"
    ">       raise SandboxUnavailableError(\n"
    '            "macOS Seatbelt (/usr/bin/sandbox-exec) is unavailable; refusing unconfined PRG execution."\n'
    "        )\n"
)


def test_nested_sandbox_ids_select_only_the_raised_exception_in_allowlist(tmp_path):
    from scripts import nested_sandbox_ids as nsi

    raised = f"code_engine.sandbox.SandboxUnavailableError: {nsi.SENTENCE}"
    xml = _junit(
        tmp_path,
        [
            ("tests.test_prg_workspace_safety", "test_msg", raised, "irrelevant"),  # message attribute
            ("tests.test_ai_code_ingest.TestAiCodeIngest", "test_e[x y]", "x", f"{LISTING}E   {raised}"),  # E line
            (
                "tests.test_prg_runner_isolation",
                "test_chained",
                "ValueError: wrapped",
                f"E   {raised}\nE   ValueError: wrapped",
            ),
            (
                "tests.test_prg_workspace_safety",
                "test_listing",
                "ValueError: bad profile",
                f"{LISTING}E   ValueError: bad profile",
            ),
            (
                "tests.test_prg_workspace_safety",
                "test_prose",
                f"ValueError: {nsi.SENTENCE}",
                f"E   ValueError: {nsi.SENTENCE}",
            ),
            ("tests.test_prg_workspace_safety", "test_real", "AssertionError: boom", "E   AssertionError: boom"),
            ("tests.test_quality_gates.TestQualityGates", "test_c", raised, ""),  # file not allowlisted
            ("tests.test_quality_gates.TestQualityGates", "test_5_valid_problems_pass_all_gates", raised, ""),  # node
            ("tests.test_unit_scope", "test_other", raised, ""),  # file not allowlisted, other node
            ("tests.test_page_audit", "test_ok", None, None),  # passed
        ],
    )
    selected, other = nsi.select(xml)
    assert selected == [
        "tests/test_prg_workspace_safety.py::test_msg",
        "tests/test_ai_code_ingest.py::TestAiCodeIngest::test_e[x y]",
        "tests/test_prg_runner_isolation.py::test_chained",
        "tests/test_quality_gates.py::TestQualityGates::test_5_valid_problems_pass_all_gates",
    ]
    assert other == [
        "tests/test_prg_workspace_safety.py::test_listing",
        "tests/test_prg_workspace_safety.py::test_prose",
        "tests/test_prg_workspace_safety.py::test_real",
        "tests/test_quality_gates.py::TestQualityGates::test_c",
        "tests/test_unit_scope.py::test_other",
    ]


def test_nested_sandbox_ids_prints_nothing_when_nothing_is_selected(tmp_path, capsys):
    from scripts import nested_sandbox_ids as nsi

    xml = _junit(
        tmp_path, [("tests.test_prg_workspace_safety", "test_real", "AssertionError: x", "E   AssertionError: x")]
    )
    assert nsi.main([xml]) == 0
    captured = capsys.readouterr()
    assert captured.out == "" and "selected 0 node id(s)" in captured.err
    raised = f"SandboxUnavailableError: {nsi.SENTENCE}"
    xml = _junit(tmp_path, [("tests.test_prg_workspace_safety", "test_a", raised, "")])
    assert nsi.main([xml]) == 0
    assert capsys.readouterr().out == "tests/test_prg_workspace_safety.py::test_a\n"


def test_raised_nested_error_anchors_class_name_and_e_prefix():
    from scripts import nested_sandbox_ids as nsi

    s = nsi.SENTENCE
    assert nsi.raised_nested_error(f"code_engine.sandbox.SandboxUnavailableError: {s}", "")
    assert nsi.raised_nested_error("x", f"E   code_engine.sandbox.SandboxUnavailableError: {s}")
    assert nsi.raised_nested_error("x", f"E   SandboxUnavailableError: {s}")
    assert not nsi.raised_nested_error(f"MySandboxUnavailableError: {s}", "")
    assert not nsi.raised_nested_error("x", f"E   MySandboxUnavailableError: {s}")
    assert not nsi.raised_nested_error("x", f'E   AssertionError: assert "SandboxUnavailableError: {s}" == ""')
    assert not nsi.raised_nested_error("x", f"Error: SandboxUnavailableError: {s}")
    assert not nsi.raised_nested_error("x", f"Error: {s}")
    assert not nsi.raised_nested_error("x", f"  E   SandboxUnavailableError: {s}")
    assert not nsi.raised_nested_error("x", f"E{s}")


def test_raised_nested_error_matches_real_pytest_padding_and_fixture_setup_messages():
    from scripts import nested_sandbox_ids as nsi

    s = nsi.SENTENCE
    raised = f"code_engine.sandbox.SandboxUnavailableError: {s}"
    for pad in (3, 7, 15):  # --tb=short/auto, --tb=long, nested frames of --tb=long
        assert nsi.raised_nested_error("x", f"E{' ' * pad}{raised}")
    assert nsi.raised_nested_error(f'failed on setup with "{raised}"', "")
    assert nsi.raised_nested_error(f'failed on teardown with "{raised}"', "")
    # chained exception: the cause prints its own E line, so it is selected (Run B must then pass)
    chained = (
        f"E   {raised}\n\nThe above exception was the direct cause of the following exception:\nE   RuntimeError: x"
    )
    assert nsi.raised_nested_error("RuntimeError: x", chained)
    assert not nsi.raised_nested_error(f'failed on setup with "RuntimeError: {raised}"', "")
    assert not nsi.raised_nested_error("x", f"E       MySandboxUnavailableError: {s}")


def test_driver_assertion_quoting_the_sentence_is_selected_only_in_the_sigterm_race_file(tmp_path):
    from scripts import nested_sandbox_ids as nsi

    s = nsi.SENTENCE
    line = (
        "E           AssertionError: Driver failed to reach spawn boundary (rc=1, stderr='Traceback (most recent call "
        f'last):\\n  File "<string>", line 47\\ncode_engine.sandbox.SandboxUnavailableError: {s}\\n\')'
    )
    assert nsi.raised_nested_error("AssertionError: Driver failed", line, nsi.DRIVER_FILE)
    assert not nsi.raised_nested_error("AssertionError: Driver failed", line, "tests/test_prg_workspace_safety.py")
    assert not nsi.raised_nested_error("AssertionError: Driver failed", line)
    assert not nsi.raised_nested_error("x", f"E   ValueError: boom {s}", nsi.DRIVER_FILE)
    assert not nsi.raised_nested_error("x", f"E   AssertionError: assert {s!r} == ''", nsi.DRIVER_FILE)
    xml = _junit(
        tmp_path,
        [
            ("tests.test_sandbox_sigterm_race", "test_driver", "AssertionError: Driver failed", line),
            ("tests.test_prg_workspace_safety", "test_driver", "AssertionError: Driver failed", line),
        ],
    )
    selected, other = nsi.select(xml)
    assert selected == ["tests/test_sandbox_sigterm_race.py::test_driver"]
    assert other == ["tests/test_prg_workspace_safety.py::test_driver"]


# --- plain-text math checks on MTH-/PHY- text blocks & nested children ---


def test_math_unit_plain_text_math_in_paragraph_toggle_and_child_fails():
    page = unit_page()
    # Add plain-text math in paragraph, toggle title, and nested toggle child
    page.insert(3, blk("paragraph", "9x^2 y (2x^2 y^2 - 3xy + 1)."))
    recall_toggle = next(b for b in page if b["type"] == "toggle" and pa.text_of(b) == "Q0")
    recall_toggle["toggle"]["rich_text"] = [_rt("What is the GCF of 12x^3y^2 and 18x^2y^5?")]
    recall_toggle["toggle"]["children"] = [blk("paragraph", "Answer: sqrt(x + 2)")]

    _, found = pa.audit_page("MTH-T01-C13-U06", page, PROPS)
    fails = [m for lvl, m in found if lvl == "FAIL"]
    assert any("paragraph block has math as plain text" in m and "9x^2" in m for m in fails)
    assert any("toggle block has math as plain text" in m and "12x^3y^2" in m for m in fails)
    assert any("paragraph block has math as plain text" in m and "sqrt(x + 2)" in m for m in fails)

    # Also applies to PHY- pages
    _, phy_found = pa.audit_page("PHY-T01-C01-U01", page, PROPS)
    assert sum(lvl == "FAIL" for lvl, _ in phy_found) == 3


def test_math_unit_suspect_algebra_warns_not_fails_and_prose_parentheses_pass():
    page = unit_page()
    recall_toggle = next(b for b in page if b["type"] == "toggle" and pa.text_of(b) == "Q0")
    recall_toggle["toggle"]["rich_text"] = [_rt("What is the factored form of 3x(x - 5) + 4(x - 5)?")]
    page.append(blk("to_do", "Update Mastery (0-4) after review."))

    _, found = pa.audit_page("MTH-T01-C13-U06", page, PROPS)
    assert [lvl for lvl, _ in found] == ["WARN"]
    assert "unrendered algebra" in found[0][1]
    assert "3x(x - 5)" in found[0][1]


def test_rendered_equations_inline_code_and_code_blocks_do_not_false_fail():
    page = unit_page()
    page.insert(
        3,
        {
            "type": "paragraph",
            "paragraph": {
                "rich_text": [
                    _rt("Evaluate "),
                    {"type": "equation", "plain_text": "x^2 + 1", "equation": {"expression": "x^2 + 1"}},
                    _rt(" and compare "),
                    {"type": "text", "plain_text": "sqrt(x)", "annotations": {"code": True}},
                ]
            },
        },
    )
    page.insert(4, _code("const y = x^2;"))
    assert pa.audit_page("MTH-T09-C01-U01", page, PROPS) == ("content", [])


def test_my_implementation_excluded_but_chapter_section_6_summary_is_checked():
    # Unit page: plain math under '6. My Implementation & Mistake Log' is skipped
    page = unit_page()
    s6_idx = next(i for i, b in enumerate(page) if pa.text_of(b).startswith("6. My Implementation"))
    page.insert(s6_idx + 1, blk("paragraph", "I forgot x^2 when factoring"))
    assert pa.audit_page("MTH-T09-C01-U01", page, PROPS) == ("content", [])

    # Chapter page: section 6 is '6. Summary', NOT 'My Implementation', so it IS checked
    chapter = [
        {"type": "callout", "callout": {"rich_text": [_rt("T", mention=True)]}},
        blk("heading_2", "1. Chapter Role"),
        blk("heading_2", "2. Core Mathematical Concepts & Formulas"),
        blk("heading_2", "3. Look-Alike Problems Across Units"),
        blk("heading_2", "4. Chapter Practice Guide"),
        blk("heading_2", "5. Cross-Unit Active Recall"),
        *[blk("toggle", "q") for _ in range(3)],
        blk("heading_2", "6. Summary & Spaced Review Guide"),
        blk("paragraph", "Remember x^2 - y^2 = (x-y)(x+y)"),
    ]
    _, found = pa.audit_page("MTH-T09-C01", chapter, {})
    assert any(lvl == "FAIL" and "math as plain text" in m for lvl, m in found)


def test_prg_and_en_pages_skip_plain_text_math_check():
    prg = prg_unit_page()
    prg.insert(3, blk("paragraph", "Bitwise XOR uses a^b and regex uses ^[a-z] with sqrt(n)."))
    assert pa.audit_page("PRG-T01-C03-U01", prg, PROPS) == ("content", [])

    en = unit_page()
    en.insert(3, blk("paragraph", "Footnote marker word^1 in English notes."))
    assert pa.audit_page("EN-T01-C01-U01", en, PROPS) == ("content", [])


def test_main_fetches_nested_children_only_for_math_and_skips_my_implementation(monkeypatch, tmp_path, capsys):
    import json

    import notion_sync.client as nc

    id_map = {
        "MTH-T09-C01-U01": {"id": "mth-u1"},
        "PRG-T01-C03-U01": {"id": "prg-u1"},
    }
    (tmp_path / "id_map.json").write_text(json.dumps(id_map), encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    mth_blocks = unit_page()
    t0 = next(b for b in mth_blocks if b["type"] == "toggle" and pa.text_of(b) == "Q0")
    t0["id"] = "toggle-q0"
    t0["has_children"] = True
    s6_idx = next(i for i, b in enumerate(mth_blocks) if pa.text_of(b).startswith("6. My Implementation"))
    learner_toggle = blk("toggle", "My notes")
    learner_toggle["id"] = "toggle-s6"
    learner_toggle["has_children"] = True
    mth_blocks.insert(s6_idx + 1, learner_toggle)

    prg_blocks = prg_unit_page()
    pt0 = next(b for b in prg_blocks if b["type"] == "toggle" and pa.text_of(b) == "Q0")
    pt0["id"] = "prg-toggle-q0"
    pt0["has_children"] = True

    fetched = []

    def fake_get_all_blocks(bid, tok):
        fetched.append(bid)
        if bid == "mth-u1":
            return mth_blocks
        if bid == "toggle-q0":
            return [blk("paragraph", "Unrendered child: x^2 + 1")]
        if bid == "toggle-s6":
            return [blk("paragraph", "Learner scratch x^2")]
        if bid == "prg-u1":
            return prg_blocks
        return []

    monkeypatch.setattr(nc, "load_env", lambda: {"NOTION_TOKEN": "x"})
    monkeypatch.setattr(nc, "require_token", lambda t: t)
    monkeypatch.setattr(nc, "notion_request", lambda m, path, tok: {"properties": PROPS})
    monkeypatch.setattr(nc, "get_all_blocks", fake_get_all_blocks)

    rc = pa.main(["--exact", "MTH-T09-C01-U01", "PRG-T01-C03-U01"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "toggle-q0" in fetched
    assert "toggle-s6" not in fetched  # My Implementation subtree skipped
    assert "prg-toggle-q0" not in fetched  # PRG does not fetch nested children
    assert "Unrendered child: x^2 + 1" in out


def _wrapped_figure_page(caption_text="ok"):
    """The page's figure sits in OUR centring wrapper: column_list > 3 columns (0.2/0.6/0.2) > image (children attached)."""
    image = {"type": "image", "image": {"caption": [{"type": "text", "plain_text": caption_text}]}}
    empty = {"type": "paragraph", "paragraph": {"rich_text": []}}

    def col(ratio, child):
        return {"type": "column", "has_children": True, "column": {"width_ratio": ratio, "children": [child]}}

    wrapper = {
        "type": "column_list",
        "has_children": True,
        "column_list": {"children": [col(0.2, empty), col(0.6, image), col(0.2, dict(empty))]},
    }
    page = unit_page(figure=False)
    at = next(
        i
        for i, b in enumerate(page)
        if b["type"] == "heading_2" and "Key Formulas" in b["heading_2"]["rich_text"][0].get("plain_text", "")
    )
    page.insert(at, wrapper)
    return page


def test_wrapped_figure_counts_as_the_core_figure_and_its_caption_is_checked():
    _, found = pa.audit_page("MTH-T09-C01-U01", _wrapped_figure_page(), PROPS)
    assert found == []  # no "no figure in section 1" warning
    _, found = pa.audit_page("MTH-T09-C01-U01", _wrapped_figure_page("Squaring sqrt(x + 2) = x"), PROPS)
    assert any("image 1 caption has math as plain text" in m for _, m in found)
