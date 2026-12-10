"""Figures for every visual topic: safe expressions, `?` labels, new builders, SVG parity, the figure decision
gate (03_stem §3.1) and figure blocks on Notion pages (notion_sync.figures, unit_page)."""

import glob
import inspect
import io
import json
import xml.dom.minidom

import pytest

from math_engine import figure_builder as fb
from math_engine.ai_drill_ingest import AiContractError, require_figure_decision
from math_engine.figure_autofill import build_figure
from math_engine.figure_svg import figure_to_svg, plain
from math_engine.safe_expr import evaluate, try_evaluate
from notion_sync import figures as nf
from notion_sync import unit_page as up


def test_safe_expr_reads_math_and_refuses_code():
    assert evaluate("sqrt(V/(pi*h))", {"V": 36 * 3.141592653589793, "h": 4}) == pytest.approx(3)
    assert evaluate("2*(x-1)^2 - 3", {"x": 3}) == 5
    assert evaluate("abs(x) + ln(e)", {"x": -2}) == 3
    for bad in ("__import__('os')", "x.real", "[1,2]", "'a'", "open('f')", "lambda: 1"):
        assert try_evaluate(bad, {"x": 1}) is None, bad
    assert try_evaluate("1/x", {"x": 0}) is None
    assert try_evaluate("sqrt(x)", {"x": -1}) is None
    assert try_evaluate("y + 1", {"x": 1}) is None  # unknown name


def test_question_mark_labels_keep_the_figure_and_add_no_note():
    arch = {
        "figureBuilders": [
            {"fn": "build_circle_figure", "args": {"radius": "sqrt(A/pi)"}, "labels": {"label_radius": "r = ?"}}
        ]
    }
    fig = build_figure(arch, {"A": 50.26548})
    assert fig["shapes"][0]["radius"] == pytest.approx(4, abs=0.01)
    assert fig["labels"][1]["text"] == "r = ?"
    assert "note" not in fig  # no automatic "Not to scale" (rules/03 section 3.1)
    assert "Not to scale" not in figure_to_svg(fig)
    plain_arch = {"figureBuilders": [{"fn": "build_circle_figure", "args": {"radius": "r"}}]}
    assert "note" not in build_figure(plain_arch, {"r": 3})


def test_every_archetype_has_a_figure_decision_gate():
    undecided = {"archetypeKey": "k"}
    with pytest.raises(AiContractError, match="figure decision"):
        require_figure_decision({"id": "Q1", "archetypeKey": "k"}, [undecided])
    require_figure_decision({"id": "Q1", "archetypeKey": "k"}, [{"archetypeKey": "k", "figureNone": "symbolic"}])
    with pytest.raises(AiContractError):
        require_figure_decision({"id": "Q1", "archetypeKey": "k"}, [{"archetypeKey": "k", "figureNone": "  "}])


def test_vault_figure_builders_name_real_builders_and_parameters():
    """A typo in a vault's figureBuilders would silently fall through to 'no figure'."""
    for path in [
        *glob.glob("math_engine/reasoning_vault/*.json"),
        ".claude/skills/new-math-drill/template/MTH-TEMPLATE.json",
    ]:
        for arch in json.load(open(path, encoding="utf-8"))["archetypes"]:
            for spec in arch.get("figureBuilders") or []:
                fn = getattr(fb, spec["fn"], None)
                assert fn is not None, f"{path}: {arch['archetypeKey']} uses unknown builder {spec['fn']}"
                params = set(inspect.signature(fn).parameters)
                used = set(spec.get("args", {})) | set(spec.get("labels", {}))
                assert used <= params, f"{path}: {arch['archetypeKey']} passes {used - params} to {spec['fn']}"


def test_function_graph_breaks_at_asymptotes_and_marks_points():
    fig = fb.build_function_graph_figure("1/(x-2)", vlines="2")
    curves = [p for p in fig["plots"] if p["type"] == "curve"]
    assert len(curves) == 2  # one branch each side of x = 2
    assert all(x < 2 for x, _ in curves[0]["points"]) and all(x > 2 for x, _ in curves[1]["points"])
    par = fb.build_function_graph_figure("2*(x-1)^2 - 3", x_min=-2, x_max=4, mark_x="1", mark_labels="(1, ?)")
    (pt,) = [p for p in par["plots"] if p["type"] == "point"]
    assert pt["coord"] == [1, -3] and pt["label"] == "(1, ?)"
    assert par["yRange"][0] <= -3 and par["yRange"][1] >= 15
    with pytest.raises(ValueError):
        fb.build_function_graph_figure("sqrt(x)", x_min=-5, x_max=-1)


def test_number_line_open_closed_and_rays():
    fig = fb.build_number_line_figure("(-inf, -2] U (3, inf)")
    dots = {p["coord"][0]: p.get("hollow") for p in fig["plots"] if p["type"] == "point"}
    assert dots == {-2: False, 3: True}
    assert sum(1 for p in fig["plots"] if p["type"] == "segment" and p.get("arrow")) == 2
    assert fig["yAxis"] is False
    with pytest.raises(ValueError):
        fb.build_number_line_figure("x > 3")


def test_complex_plane_conjugate_and_modulus():
    fig = fb.build_complex_plane_figure(6, 5, "z", show_conjugate=True, show_modulus=True, label_modulus="|z| = ?")
    assert fig["axisLabels"] == ["Re", "Im"]
    coords = [p["coord"] for p in fig["plots"] if p["type"] == "point"]
    assert [6, -5] in coords
    assert any(p["type"] == "text" and p["text"] == "|z| = ?" for p in fig["plots"])


ALL_BUILDS = [
    lambda: fb.build_rectangle_figure(12, 5, label_w="12\\text{ m}", label_h="h = ?"),
    lambda: fb.build_right_triangle_figure(6, 8),
    lambda: fb.build_circle_figure(3),
    lambda: fb.build_cone_figure(3, 4),
    lambda: fb.build_cylinder_figure(2, 5),
    lambda: fb.build_transversal_figure(),
    lambda: fb.build_cartesian_slope_triangle_figure((1, 2), (4, 8), 2),
    lambda: fb.build_cartesian_line_figure(2, -3),
    lambda: fb.build_function_graph_figure("sin(x)", x_min=-6, x_max=6),
    lambda: fb.build_number_line_figure("[-1, 4)"),
    lambda: fb.build_complex_plane_figure(3, -4, "z_1", -2, 1, "z_2"),
    lambda: fb.build_mapping_diagram_figure("1, 2, 3", "a, b", "1->a; 2->b; 3->b"),
    lambda: fb.build_function_graph_figure(points="(1, 2); (2, 3)", point_labels="A|B"),
]


@pytest.mark.parametrize("build", ALL_BUILDS)
def test_svg_is_well_formed_with_explicit_size(build):
    fig = build()
    svg = figure_to_svg(fig)
    doc = xml.dom.minidom.parseString(svg)
    root = doc.documentElement
    assert root.getAttribute("width").isdigit() and root.getAttribute("height").isdigit()
    assert "Not to scale" not in svg


def test_svg_draws_every_plot_type_the_studio_draws():
    svg = figure_to_svg(fb.build_cartesian_slope_triangle_figure((1, 2), (4, 8), 2))
    assert 'stroke-dasharray="1.5 3"' in svg  # rise and run legs, the one dash
    svg = figure_to_svg(fb.build_cone_figure(3, 4))
    assert "<ellipse" in svg
    svg = figure_to_svg(fb.build_transversal_figure())
    assert "<path" in svg  # angle arcs
    svg = figure_to_svg(fb.build_number_line_figure("[-1, 4)"))
    assert "marker-end" not in svg and 'fill="#ffffff"' in svg  # ray arrow is an open chevron, hollow dot


def test_plain_labels():
    assert plain("$z_1$") == "z₁"
    assert plain("90^\\circ") == "90°"
    assert plain("\\sqrt{2}") == "√2"
    assert plain("\\sqrt{x+2}") == "√(x+2)"
    assert plain("\\frac{1}{x} and \\frac{x+1}{2}") == "1/x and (x+1)/2"
    assert plain("x^2 < 4") == "x² &lt; 4"
    assert plain("\\bar{z}") == "z̄"


def test_page_spec_figure_block_uploads_once_per_figure():
    sent = []
    spec = [
        {"type": "p", "text": "Before"},
        {"type": "figure", "fn": "build_number_line_figure", "args": {"intervals": "[0, 2]"}, "caption": "Closed"},
        {"type": "toggle", "text": "Why", "children": [{"type": "figure", "figure": fb.build_circle_figure(2)}]},
    ]
    blocks = up.spec_to_blocks(spec, {}, lambda svg, name: sent.append((svg, name)) or f"id{len(sent)}", "U9")
    assert [n for _, n in sent] == ["U9-1.svg", "U9-2.svg"]
    image = blocks[1]["column_list"]["children"][1]["column"]["children"][0]["image"]
    assert image["file_upload"] == {"id": "id1"}
    assert [r["text"]["content"] for r in image["caption"]] == ["Closed"]
    assert blocks[2]["toggle"]["children"][0]["image"]["file_upload"]["id"] == "id2"
    with pytest.raises(ValueError, match="build_"):
        up.spec_to_blocks([{"type": "figure", "fn": "os.system"}], {})
    with pytest.raises(ValueError, match="unexpected keyword"):
        up.spec_to_blocks([{"type": "figure", "fn": "build_circle_figure", "args": {"radius": 1, "bad": 2}}], {})


def test_write_page_builds_every_figure_before_uploading(monkeypatch):
    uploads = []
    monkeypatch.setattr(up, "upload_svg", lambda svg, name, token: uploads.append(name) or "fid")
    monkeypatch.setattr(up, "get_all_blocks", lambda pid, token: [])
    monkeypatch.setattr(up, "insert_after", lambda *a, **k: None)
    good = {"type": "figure", "fn": "build_circle_figure", "args": {"radius": 1}}
    bad = {"type": "figure", "fn": "build_circle_figure", "args": {}}
    with pytest.raises(ValueError):
        up.write_page("U", [good, bad], "new", None, "t", {"U": {"id": "p"}})
    assert uploads == []  # nothing half-uploaded
    up.write_page("U", [good], "new", None, "t", {"U": {"id": "p"}})
    assert uploads == ["U-1.svg"]


def test_upload_svg_sends_multipart_to_the_upload_url(monkeypatch):
    monkeypatch.setattr(
        nf,
        "notion_request",
        lambda *a, **k: {"id": "f1", "upload_url": "https://api.notion.com/v1/file_uploads/f1/send"},
    )
    seen = {}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, context=None, timeout=None):
        seen.update(url=req.full_url, ctype=req.headers["Content-type"], body=req.data, ctx=context)
        return Resp(b'{"status": "uploaded"}')

    monkeypatch.setattr(nf.urllib.request, "urlopen", fake_urlopen)
    assert nf.upload_svg("<svg/>", "a.svg", "tok") == "f1"
    assert seen["url"].endswith("/f1/send") and seen["ctype"].startswith("multipart/form-data; boundary=")
    assert b"<svg/>" in seen["body"] and b'filename="a.svg"' in seen["body"]
    assert seen["ctx"] is nf.SSL_CTX  # TLS verified


def test_safe_expr_piecewise_cube_root_min_max():
    pw = "x^2 if x < 0 else (2*x + 1 if x <= 3 else 7)"
    assert [evaluate(pw, {"x": v}) for v in (-2, 1, 5)] == [4, 3, 7]
    assert evaluate("cbrt(x)", {"x": -8}) == pytest.approx(-2)
    assert evaluate("max(x, 1) - min(x, 1)", {"x": 4}) == 3
    assert evaluate("1 if 0 <= x < 2 and not x == 1 else 0", {"x": 1.5}) == 1
    assert try_evaluate("x < 1", {"x": 0}) is None  # a bare condition is not a value


def test_function_graph_piecewise_jump_lines_and_free_points():
    fig = fb.build_function_graph_figure(
        "x + 1 if x < 2 else 6 - x", x_min=-2, x_max=6, open_points="(2, 3)", points="(2, 4)", hlines="3"
    )
    curves = [p for p in fig["plots"] if p["type"] == "curve"]
    assert len(curves) == 2  # no vertical stroke across the jump at x = 2
    assert {"type": "point", "coord": [2, 3], "hollow": True, "color": curves[0]["color"]} in fig["plots"]
    assert any(p["type"] == "segment" and p["from"][1] == p["to"][1] == 3 for p in fig["plots"])
    smooth = fb.build_function_graph_figure("x^2", x_min=-3, x_max=3)
    assert len([p for p in smooth["plots"] if p["type"] == "curve"]) == 1  # the vertex is not a jump
    two = fb.build_function_graph_figure(
        "sqrt(x)", expr2="-sqrt(x)", x_min=0, x_max=5, mark_x2="4", mark_labels2="(4, ?)"
    )
    assert [p["coord"] for p in two["plots"] if p["type"] == "point"] == [[4, -2]]
    with pytest.raises(ValueError, match="expr2"):
        fb.build_function_graph_figure("x", mark_x2="1")
    rel = fb.build_function_graph_figure(points="(1, 2); (1, -1)")
    assert not [p for p in rel["plots"] if p["type"] in ("curve", "text")]
    with pytest.raises(ValueError):
        fb.build_function_graph_figure()


def test_mapping_diagram():
    fig = fb.build_mapping_diagram_figure("-2, 2, 5", "4, 25, 7", "-2->4; 2->4; 5->25; 5->7")
    arrows = [s for s in fig["shapes"] if s["type"] == "segment"]
    assert len(arrows) == 4 and all(a["arrow"] for a in arrows)
    assert {lb["text"] for lb in fig["labels"] if lb["type"] == "point"} == {"-2", "2", "5", "4", "25", "7"}
    svg = figure_to_svg(fig)
    dots = svg.count('r="3.5"')
    assert dots == 6  # helper points (arrow ends, oval centres) have no dot
    with pytest.raises(ValueError, match="not listed"):
        fb.build_mapping_diagram_figure("1", "a", "2->a")


def test_new_page_with_only_an_empty_paragraph_counts_as_empty():
    blank = {"id": "b1", "type": "paragraph", "paragraph": {"rich_text": []}}
    assert up.check_target("U", "new", None, [blank]) is None
    text = {"id": "b2", "type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "notes"}]}}
    with pytest.raises(ValueError, match="already has 1 blocks"):
        up.check_target("U", "new", None, [blank, text])


def test_captions_render_math_and_plain_math_is_refused():
    fig = {"type": "figure", "fn": "build_circle_figure", "args": {"radius": 1}, "caption": "Area $A = \\pi r^2$."}
    (block,) = up.spec_to_blocks([fig], {})
    image = block["column_list"]["children"][1]["column"]["children"][0]["image"]
    assert [r["type"] for r in image["caption"]] == ["text", "equation", "text"]
    with pytest.raises(ValueError, match="wrap it in"):
        up.spec_to_blocks([{**fig, "caption": "Squaring sqrt(x + 2) = x gives x + 2 = x^2"}], {})
    with pytest.raises(ValueError, match="wrap it in"):
        up.spec_to_blocks([{"type": "p", "text": "so x^2 = 4"}], {})
    up.spec_to_blocks([{"type": "p", "text": "costs \\$5, and $x^2 = 4$; see `x^2` in code"}], {})


def test_recaption_edits_only_image_captions_outside_the_learner_section(monkeypatch):
    page = [
        {"id": "h1", "type": "heading_2", "heading_2": {"rich_text": [{"plain_text": "1. Core Concepts"}]}},
        {"id": "img1", "type": "image", "image": {}},
        {
            "id": "h6",
            "type": "heading_2",
            "heading_2": {"rich_text": [{"plain_text": "6. My Implementation & Mistake Log"}]},
        },
        {"id": "img2", "type": "image", "image": {}},
    ]
    sent = []
    monkeypatch.setattr(up, "get_all_blocks", lambda pid, token: page)
    monkeypatch.setattr(up, "notion_request", lambda m, e, t, p=None: sent.append((m, e, p)) or {})
    ids = {"U": {"id": "p"}}
    assert up.recaption("U", 1, "Root at $x = 2$.", "t", ids) == "recaptioned image 1 of U"
    method, endpoint, payload = sent[0]
    assert (method, endpoint) == ("PATCH", "blocks/img1")
    assert [r["type"] for r in payload["image"]["caption"]] == ["text", "equation", "text"]
    with pytest.raises(ValueError, match="learner's section"):
        up.recaption("U", 2, "x", "t", ids)
    with pytest.raises(ValueError, match="1..2"):
        up.recaption("U", 3, "x", "t", ids)
    with pytest.raises(ValueError, match="wrap it in"):
        up.recaption("U", 1, "sqrt(x)", "t", ids)


def _glyphs(label):
    from math_engine.figure_svg import _layout

    items, width = _layout(label, 17)
    return [(round(dx, 2), round(dy, 2), t, kind) for dx, dy, t, _size, kind in items if kind != "bar"], width


def test_svg_math_uses_katex_fonts_and_prose_stays_sans():
    glyphs, _ = _glyphs("true root (2, -2) of f(x)")
    kinds = {t: k for _dx, _dy, t, k in glyphs}
    assert kinds["true"] == "s" and kinds["root"] == "s"  # prose: the sans font
    assert kinds["2"] == "m" and kinds["\u2212"] == "m"  # numbers upright, real minus sign
    assert kinds["x"] == "i" and kinds["f"] == "i"  # variables italic
    assert "-" in [t for _dx, _dy, t, _k in _glyphs("is one-to-one")[0]]  # a hyphen inside words stays a hyphen
    assert {k for _dx, _dy, _t, k in _glyphs("sin")[0]} == {"m"}  # function names upright
    svg = figure_to_svg(fb.build_circle_figure(2))
    for family in ("KaTeX_Main", "KaTeX_Math", "Geist Mono"):
        assert f"@font-face{{font-family:'{family}'" in svg


def test_math_spacing_follows_katex_glyph_by_glyph():
    def xs(label):
        return {t: dx for dx, _dy, t, _k in _glyphs(label)[0]}

    unary, _ = _glyphs("(-4, ?)")
    assert [t for _dx, _dy, t, _k in unary] == ["(", "\u2212", "4", ",", "?", ")"]
    assert unary[1][0] - unary[0][0] == pytest.approx(0.389 * 17, abs=0.01)  # a sign after "(": no space around it
    comma_gap = unary[4][0] - unary[3][0]
    assert comma_gap == pytest.approx((0.278 + 0.1667) * 17, abs=0.01)  # thin space after a comma
    binary, _ = _glyphs("a-b")
    assert binary[1][0] - binary[0][0] == pytest.approx(0.529 * 17 + 0.2222 * 17, abs=0.01)  # binary minus: padded
    eq, _ = _glyphs("f(x) = 1")
    assert eq[-1][0] - eq[-2][0] == pytest.approx(
        (0.778 + 0.2778) * 17, abs=0.01
    )  # relation: 0.2778 em after the sign too
    sup = [g for g in _glyphs("x^2")[0] if g[2] == "2"][0]
    assert sup[1] == pytest.approx(-0.42 * 17, abs=0.01)  # superscript raised 0.42 em


def test_reciprocal_branches_start_at_the_asymptote():
    fig = fb.build_function_graph_figure("1/x", x_min=-4, x_max=4, y_min=-4, y_max=4)
    runs = [p["points"] for p in fig["plots"] if p["type"] == "curve"]
    assert len(runs) == 2 and runs[1][0][0] < 0.1 and runs[0][-1][0] > -0.1


def test_refigure_redraws_in_place_and_keeps_the_caption(monkeypatch):
    page = [
        {"id": "h1", "type": "heading_2", "heading_2": {"rich_text": [{"plain_text": "1. Core Concepts"}]}},
        {"id": "img1", "type": "image", "image": {"caption": [{"type": "text", "plain_text": "old"}]}},
    ]
    sent = []
    monkeypatch.setattr(up, "get_all_blocks", lambda pid, token: page)
    monkeypatch.setattr(up, "upload_svg", lambda svg, name, token: sent.append(("upload", name)) or "new-file")
    monkeypatch.setattr(up, "notion_request", lambda m, e, t, p=None: sent.append((m, e, p)) or {})
    item = {"fn": "build_circle_figure", "args": {"radius": 2}}
    assert up.refigure("U", 1, item, "t", {"U": {"id": "p"}}) == "redrew image 1 of U"
    assert sent[0] == ("upload", "U-fig1.svg")
    method, endpoint, payload = sent[1]
    assert (method, endpoint) == ("PATCH", "blocks/img1")
    assert payload["image"]["file_upload"] == {"id": "new-file"} and "type" not in payload["image"]
    assert payload["image"]["caption"] == [{"type": "text", "plain_text": "old"}]
    with pytest.raises(ValueError):
        up.refigure("U", 1, {"fn": "build_circle_figure", "args": {}}, "t", {"U": {"id": "p"}})


def test_set_symbols_and_upright_capital_greek():
    assert plain("(-\\infty, -1) \\cup [3, \\infty)") == "(-∞, -1) ∪ [3, ∞)"
    assert plain("x \\in \\mathbb{R}") == "x ∈ ℝ"
    assert _glyphs("\\Delta")[0][0][3] == "m"  # capital Greek upright


def test_curve_explicit_label_uses_pretty_math_path():
    fig = fb.build_function_graph_figure("sqrt(x-3)", label="y = sqrt(x - 3)", x_min=3, x_max=6)
    legend = next(p["text"] for p in fig["plots"] if p["type"] == "text")
    assert r"\sqrt" in legend
    assert "sqrt(" not in legend


def test_open_box_sheet_builder_marks_unknown_dimensions():
    fig = fb.build_open_top_box_sheet_figure(12, 8, 1)
    svg = figure_to_svg(fig)
    assert fig["kind"] == "geometry_2d"
    assert sum(label["text"] == "?" for label in fig["labels"]) == 3
    assert 'stroke-dasharray="1.5 3"' in svg


def _tick_values(svg):
    import re

    return sorted(float(t.replace("\u2212", "-")) for t in re.findall(r'<text class="tick"[^>]*>([^<]+)</text>', svg))


def test_graph_tick_labels_are_never_dropped():
    fig = fb.build_function_graph_figure("x", x_min=-4, x_max=6, y_min=-4, y_max=6, vlines="2", hlines="4")
    labels = _tick_values(figure_to_svg(fig))
    # every tick number stays, also under the dashed lines; a real origin has one "0"
    assert labels.count(0) == 1
    assert {2, 4, 6, -2, -4}.issubset(set(labels))


def test_graph_tick_at_dashed_vline_is_kept():
    fig = fb.build_function_graph_figure("sqrt(x-3)", x_min=2, x_max=12, y_min=-3, y_max=3, vlines="10")
    labels = _tick_values(figure_to_svg(fig))
    assert 10 in labels and 12 in labels


def test_graph_crossing_value_is_labelled_when_axes_do_not_meet_at_zero():
    fig = fb.build_function_graph_figure("sqrt(x-3)", x_min=2, x_max=12, y_min=-3, y_max=3)
    svg = figure_to_svg(fig)
    labels = _tick_values(svg)
    assert 2 in labels  # the y axis crosses at x = 2, so "2" is shown
    assert 0 in labels  # the x axis crosses at y = 0


def test_figure_builder_default_titles_are_neutral():
    assert fb.build_function_graph_figure("x^2")["title"] == "Graph"
    assert fb.build_cartesian_slope_triangle_figure((1, 2), (4, 8), 2)["title"] == "Graph"
    assert fb.build_cartesian_parallel_lines_figure(2, 1, -3)["title"] == "Graph"
    assert fb.build_angle_pair_figure(90, 35)["title"] == "Adjacent Angles"
    assert fb.build_box3d_figure(3, 4, 5)["title"] == "Rectangular Solid"


def test_method_naming_figure_title_warnings_and_clean_corpus():
    from math_engine.ai_drill_ingest import check_ai_drill_warnings
    from math_engine.figure_autofill import collect_figure_title_warnings, figure_title_warning_reason

    for leaky in (
        "Horizontal Line Test",
        "Vertical Line Test",
        "Vertical Line Test: Circle",
        "Reciprocal Toolkit Function",
        "Transformed quadratic graph",
        "A horizontal line meets a non-one-to-one graph twice",
        "Complementary Angles",
        "Slope Triangle (m = 2)",
        "Quadratic Formula",
        "Pythagorean Theorem",
    ):
        assert figure_title_warning_reason(leaky) is not None, f"expected warning for {leaky!r}"

    for neutral in (
        "Graph",
        "Graph of y = f(x)",
        "Rectangle",
        "Right Triangle",
        "Circle",
        "Complex Plane",
        "Number Line",
        "Mapping Diagram",
        "Scatter Plot",
        "Rectangular Sheet for an Open-Top Box",
        "Three-Sided Enclosure",
        "Pasture along a river",
        "Adjacent Angles",
        "Two Points on the Coordinate Plane",
    ):
        assert figure_title_warning_reason(neutral) is None, f"unexpected warning for {neutral!r}"

    draft = {
        "unitCode": "MTH-T02-C02-U01",
        "problems": [
            {"id": "Q01", "figure": {"kind": "cartesian_graph", "title": "Horizontal Line Test"}},
            {"id": "Q02", "figure": {"kind": "cartesian_graph", "title": "Graph"}},
        ],
    }
    warnings = check_ai_drill_warnings(draft)
    assert len(warnings) == 1
    assert "[Q01]" in warnings[0]
    assert "Horizontal Line Test" in warnings[0]

    # Every reasoning vault figureBuilders entry, active drill, and variant bank must have neutral figure titles.
    for vpath in sorted(glob.glob("math_engine/reasoning_vault/*.json")):
        for arch in json.load(open(vpath, encoding="utf-8")).get("archetypes", []):
            for spec in arch.get("figureBuilders") or []:
                title = spec.get("title")
                assert figure_title_warning_reason(title) is None, f"{vpath} ({arch.get('archetypeKey')}): {title!r}"

    for dpath in sorted(glob.glob("drills/data/MTH-*/*.json")):
        probs = json.load(open(dpath, encoding="utf-8")).get("problems", [])
        assert collect_figure_title_warnings(probs) == [], f"method-naming figure title in {dpath}"

    for vbpath in sorted(glob.glob("drills/variants/MTH-*.json")):
        variants = json.load(open(vbpath, encoding="utf-8")).get("variants", [])
        assert collect_figure_title_warnings(variants) == [], f"method-naming figure title in {vbpath}"


def test_python_ts_figure_theme_contract_parity():
    import re
    from pathlib import Path

    from math_engine.figure_svg import THEMES

    ts_src = Path("practice-studio/src/types/figure.ts").read_text(encoding="utf-8")
    m = re.search(r"export\s+type\s+FigureTheme\s*=\s*([^;]+);", ts_src)
    assert m is not None, "FigureTheme union not found in practice-studio/src/types/figure.ts"
    ts_themes = set(re.findall(r'"([^"]+)"', m.group(1)))
    assert ts_themes == {"indigo", "emerald", "amber", "rose"}

    for renderer_path in (
        "practice-studio/src/components/MathFigure/GeometryRenderer.tsx",
        "practice-studio/src/components/MathFigure/CartesianRenderer.tsx",
    ):
        r_src = Path(renderer_path).read_text(encoding="utf-8")
        style_block = re.search(r"const\s+THEME_STYLES[\s\S]*?=\s*\{([\s\S]*?)\n\};", r_src)
        assert style_block is not None, f"THEME_STYLES not found in {renderer_path}"
        renderer_keys = set(re.findall(r"^\s*([a-z]+)\s*:\s*\{", style_block.group(1), re.MULTILINE))
        assert renderer_keys == ts_themes, f"{renderer_path} THEME_STYLES {renderer_keys} != {ts_themes}"

    assert set(fb.FIGURE_THEMES) == ts_themes
    assert set(THEMES) == ts_themes

    builder_fns = [
        (name, obj)
        for name, obj in inspect.getmembers(fb, inspect.isfunction)
        if name.startswith("build_") and name.endswith("_figure")
    ]
    assert len(builder_fns) >= 20
    for name, fn in builder_fns:
        sig = inspect.signature(fn)
        assert "theme" in sig.parameters, f"{name} is missing a 'theme' parameter"
        default_theme = sig.parameters["theme"].default
        assert default_theme in ts_themes, f"{name} defaults to disallowed theme {default_theme!r}"

    sample_builds = {
        "build_rectangle_figure": lambda: fb.build_rectangle_figure(12, 5),
        "build_open_top_box_sheet_figure": lambda: fb.build_open_top_box_sheet_figure(12, 8, 1),
        "build_right_triangle_figure": lambda: fb.build_right_triangle_figure(6, 8),
        "build_circle_figure": lambda: fb.build_circle_figure(3),
        "build_cartesian_point_figure": lambda: fb.build_cartesian_point_figure((3, 4)),
        "build_cartesian_line_figure": lambda: fb.build_cartesian_line_figure(2, -3),
        "build_transversal_figure": lambda: fb.build_transversal_figure(),
        "build_isosceles_triangle_figure": lambda: fb.build_isosceles_triangle_figure(6),
        "build_trapezoid_figure": lambda: fb.build_trapezoid_figure(6, 10, 5),
        "build_annulus_figure": lambda: fb.build_annulus_figure(3, 5),
        "build_box3d_figure": lambda: fb.build_box3d_figure(3, 4, 5),
        "build_silo_figure": lambda: fb.build_silo_figure(3, 6, 4),
        "build_cylinder_figure": lambda: fb.build_cylinder_figure(2, 5),
        "build_cartesian_slope_triangle_figure": lambda: fb.build_cartesian_slope_triangle_figure((1, 2), (4, 8), 2),
        "build_cartesian_horizontal_line_figure": lambda: fb.build_cartesian_horizontal_line_figure(3, 1, 5),
        "build_cartesian_parallel_lines_figure": lambda: fb.build_cartesian_parallel_lines_figure(2, 1, -3),
        "build_cartesian_rectangle_figure": lambda: fb.build_cartesian_rectangle_figure(1, 5, 2, 6),
        "build_cone_figure": lambda: fb.build_cone_figure(3, 4),
        "build_angle_pair_figure": lambda: fb.build_angle_pair_figure(90, 35),
        "build_triangle_angles_figure": lambda: fb.build_triangle_angles_figure(50, 60),
        "build_gable_facade_figure": lambda: fb.build_gable_facade_figure(8, 5, 3),
        "build_function_graph_figure": lambda: fb.build_function_graph_figure("sin(x)", x_min=-6, x_max=6),
        "build_mapping_diagram_figure": lambda: fb.build_mapping_diagram_figure("1, 2, 3", "a, b", "1->a; 2->b; 3->b"),
        "build_number_line_figure": lambda: fb.build_number_line_figure("[-1, 4)"),
        "build_complex_plane_figure": lambda: fb.build_complex_plane_figure(3, -4, "z_1", -2, 1, "z_2"),
    }
    assert set(sample_builds) == {name for name, _ in builder_fns}

    removed_hex = {"#0284c7", "#0369a1", "#2563eb", "#7c3aed", "#6d28d9"}
    for name, build in sample_builds.items():
        fig = build()
        assert fig.get("theme") in ts_themes, f"{name} emitted disallowed theme {fig.get('theme')!r}"
        fig_dump = json.dumps(fig)
        for hx in removed_hex:
            assert hx not in fig_dump, f"{name} emitted removed blue/purple hex {hx}"
    for pattern in ("drills/data/**/*.json", "drills/variants/*.json"):
        for path in sorted(glob.glob(pattern, recursive=True)):
            doc = json.load(open(path, encoding="utf-8"))
            items = doc.get("problems") or doc.get("variants") or []
            for item in items:
                fig = item.get("figure")
                if not isinstance(fig, dict):
                    continue
                pid = item.get("id") or item.get("variantId")
                assert fig.get("theme") in ts_themes, (
                    f"{path} [{pid}] uses disallowed figure theme {fig.get('theme')!r}"
                )
                fig_dump = json.dumps(fig)
                for hx in removed_hex:
                    assert hx not in fig_dump, f"{path} [{pid}] still uses removed blue/purple hex {hx}"


# --- centred figures (rules/03 §5): the API has no image alignment, so a 3-column wrapper centres them ---


def _wrap(image_id: str, caption: str = "") -> list[dict]:
    """A centring wrapper as Notion returns it: the columns are separate blocks fetched by id."""
    image = {"id": image_id, "type": "image", "image": {"caption": [{"type": "text", "plain_text": caption}]}}
    return [
        {"id": "wrap-" + image_id, "type": "column_list", "has_children": True, "column_list": {}},
        {"id": "colL-" + image_id, "type": "column", "has_children": True, "column": {"width_ratio": 0.2}},
        {"id": "colM-" + image_id, "type": "column", "has_children": True, "column": {"width_ratio": 0.6}},
        {"id": "colR-" + image_id, "type": "column", "has_children": True, "column": {"width_ratio": 0.2}},
        image,
    ]


def _fake_children(page_kids: dict):
    return lambda pid, token: page_kids[pid]


def _wrapped_page():
    """h1, a wrapped image, a bare (older) image, then the learner's section with an image of its own."""
    w = _wrap("imgA", "wrapped")
    page = [
        {"id": "h1", "type": "heading_2", "heading_2": {"rich_text": [{"plain_text": "1. Core Concepts"}]}},
        w[0],
        {"id": "imgB", "type": "image", "image": {"caption": [{"type": "text", "plain_text": "bare"}]}},
        {
            "id": "h6",
            "type": "heading_2",
            "heading_2": {"rich_text": [{"plain_text": "6. My Implementation & Mistake Log"}]},
        },
        {"id": "imgC", "type": "image", "image": {}},
    ]
    kids = {
        "p": page,
        "wrap-imgA": [w[1], w[2], w[3]],
        "colL-imgA": [{"id": "e1", "type": "paragraph", "paragraph": {"rich_text": []}}],
        "colM-imgA": [w[4]],
        "colR-imgA": [{"id": "e2", "type": "paragraph", "paragraph": {"rich_text": []}}],
    }
    return page, kids


def test_spec_writes_the_figure_in_a_centred_three_column_wrapper():
    (block,) = up.spec_to_blocks([{"type": "figure", "fn": "build_circle_figure", "args": {"radius": 1}}], {})
    assert block["type"] == "column_list"
    columns = block["column_list"]["children"]
    ratios = [c["column"]["width_ratio"] for c in columns]
    assert ratios == [0.2, 0.6, 0.2] and sum(ratios) == pytest.approx(1)
    assert all(len(c["column"]["children"]) == 1 for c in columns)  # a column needs at least one child
    assert [c["column"]["children"][0]["type"] for c in columns] == ["paragraph", "image", "paragraph"]


def test_figure_nested_in_a_toggle_stays_a_bare_image():
    spec = [{"type": "toggle", "text": "Why", "children": [{"type": "figure", "figure": fb.build_circle_figure(2)}]}]
    (toggle,) = up.spec_to_blocks(spec, {})
    assert toggle["toggle"]["children"][0]["type"] == "image"  # the wrapper would nest past two levels


def test_image_at_counts_wrapped_and_bare_images_in_document_order(monkeypatch):
    page, kids = _wrapped_page()
    monkeypatch.setattr(up, "get_all_blocks", _fake_children(kids))
    ids = {"U": {"id": "p"}}
    assert up._image_at("U", 1, "t", ids)["id"] == "imgA"
    assert up._image_at("U", 2, "t", ids)["id"] == "imgB"
    with pytest.raises(ValueError, match="learner's section"):
        up._image_at("U", 3, "t", ids)


def test_recaption_and_refigure_work_on_wrapped_and_unwrapped_images(monkeypatch):
    page, kids = _wrapped_page()
    sent = []
    monkeypatch.setattr(up, "get_all_blocks", _fake_children(kids))
    monkeypatch.setattr(up, "upload_svg", lambda svg, name, token: sent.append(("upload", name)) or "new-file")
    monkeypatch.setattr(up, "notion_request", lambda m, e, t, p=None: sent.append((m, e, p)) or {})
    ids = {"U": {"id": "p"}}
    up.recaption("U", 1, "Wrapped $x$.", "t", ids)
    up.recaption("U", 2, "Bare.", "t", ids)
    assert [(m, e) for m, e, *_ in [x for x in sent if x[0] != "upload"]] == [
        ("PATCH", "blocks/imgA"),
        ("PATCH", "blocks/imgB"),
    ]
    sent.clear()
    item = {"fn": "build_circle_figure", "args": {"radius": 2}}
    assert up.refigure("U", 1, item, "t", ids) == "redrew image 1 of U"  # stays in its wrapper, same block
    assert up.refigure("U", 2, item, "t", ids) == "redrew image 2 of U"
    assert [(x[0], x[1]) for x in sent if x[0] != "upload"] == [("PATCH", "blocks/imgA"), ("PATCH", "blocks/imgB")]
    assert sent[1][2]["image"]["caption"] == [{"type": "text", "plain_text": "wrapped"}]


def test_snapshot_shows_a_wrapped_figure_without_extra_indent(monkeypatch):
    page, kids = _wrapped_page()
    children_map = {k: v for k, v in kids.items() if k != "p"}
    lines = up._render_snapshot_block(page[1], children_map)
    assert lines == ["[Figure: wrapped]"]


def test_dry_run_of_a_figure_spec_stays_valid_json():
    spec = [{"type": "figure", "fn": "build_circle_figure", "args": {"radius": 1}, "caption": "Circle"}]
    blocks = up.spec_to_blocks(spec, {})
    assert json.loads(json.dumps(blocks)) == blocks
    assert blocks[0]["column_list"]["children"][1]["column"]["children"][0]["image"]["file_upload"]["id"].startswith(
        "dry-run-"
    )


def _hand_made_two_columns(prefix: str, with_image: bool = True) -> tuple[dict, dict]:
    """A 2-column layout (not ours) holding an image; returns the column_list and its children by id."""
    lst = {"id": prefix, "type": "column_list", "has_children": True, "column_list": {}}
    cols = [
        {"id": f"{prefix}-c{i}", "type": "column", "has_children": True, "column": {"width_ratio": 0.5}} for i in (1, 2)
    ]
    img = {"id": f"{prefix}-img", "type": "image", "image": {"caption": []}}
    kids = {prefix: cols, f"{prefix}-c1": [img] if with_image else [], f"{prefix}-c2": []}
    return lst, kids


def test_audit_and_image_at_number_the_same_images_with_a_learner_layout(monkeypatch):
    """Probe page: A wrapped (section 1), L the learner's 2-column layout (section 6), B and C bare (section 7)."""
    import scripts.page_audit as pa

    def head(i, text):
        return {"id": i, "type": "heading_2", "heading_2": {"rich_text": [{"plain_text": text, "type": "text"}]}}

    w = _wrap("imgA", "wrapped")
    learner_list, learner_kids = _hand_made_two_columns("L")
    bad = {"type": "image", "image": {"caption": [{"type": "text", "plain_text": "Squaring sqrt(x + 2) = x"}]}}
    page = [
        head("h1", "1. Core Concepts"),
        w[0],
        head("h6", "6. My Implementation & Mistake Log"),
        learner_list,
        head("h7", "7. Completion Checklist"),
        {"id": "imgB", "type": "image", "image": {"caption": [{"type": "text", "plain_text": "B"}]}},
        {"id": "imgC", **bad},
    ]
    kids = {
        "p": page,
        "wrap-imgA": [w[1], w[2], w[3]],
        "colL-imgA": [{"id": "e1", "type": "paragraph", "paragraph": {"rich_text": []}}],
        "colM-imgA": [w[4]],
        "colR-imgA": [{"id": "e2", "type": "paragraph", "paragraph": {"rich_text": []}}],
        **learner_kids,
    }
    # the audit sees the page the way the CLI loads it: children attached outside the learner's section
    audit_page = [dict(b) for b in page]

    def attach(items):
        skip = False
        for b in items:
            if b.get("type") == "heading_2":
                skip = "my implementation" in b["heading_2"]["rich_text"][0]["plain_text"].lower()
            if skip or not b.get("has_children"):
                continue
            sub = [dict(k) for k in kids[b["id"]]]
            b[b["type"]] = {**b.get(b["type"], {}), "children": sub}
            attach(sub)

    attach(audit_page)
    _, found = pa.audit_page("MTH-T09-C01-U01", audit_page, {})
    suggested = [int(m.split("--recaption ")[1].split("=")[0]) for _, m in found if "--recaption" in m]
    assert suggested == [3]
    monkeypatch.setattr(up, "get_all_blocks", _fake_children(kids))
    assert up._image_at("U", suggested[0], "t", {"U": {"id": "p"}})["id"] == "imgC"


def test_hand_made_column_list_outside_the_learner_section_does_not_shift_the_count(monkeypatch):
    page, kids = _wrapped_page()
    hand, hand_kids = _hand_made_two_columns("H")
    page.insert(2, hand)  # between our wrapper and the bare image, still before the learner's section
    kids.update(hand_kids)
    monkeypatch.setattr(up, "get_all_blocks", _fake_children(kids))
    ids = {"U": {"id": "p"}}
    assert [up._image_at("U", n, "t", ids)["id"] for n in (1, 2)] == ["imgA", "imgB"]
    with pytest.raises(ValueError, match="learner's section"):
        up._image_at("U", 3, "t", ids)
    assert nf.centred_figure_image(hand, lambda b: kids.get(b["id"], [])) is None


def test_only_our_exact_wrapper_counts_as_a_centred_figure():
    (block,) = up.spec_to_blocks([{"type": "figure", "fn": "build_circle_figure", "args": {"radius": 1}}], {})
    lookup = {}

    def mat(b, bid):
        """Index a payload as if Notion returned it: children fetched by id."""
        body = b[b["type"]]
        kids = body.get("children") or []
        b2 = {"id": bid, "type": b["type"], b["type"]: {k: v for k, v in body.items() if k != "children"}}
        b2["has_children"] = bool(kids)
        lookup[bid] = [mat(k, f"{bid}.{i}") for i, k in enumerate(kids)]
        return b2

    wrapper = mat(block, "w")
    children = lambda b: lookup.get(b["id"], [])  # noqa: E731
    assert nf.centred_figure_image(wrapper, children)["type"] == "image"
    lookup["w.0"] = [{"id": "x", "type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "text"}]}}]
    assert nf.centred_figure_image(wrapper, children) is None  # a side column with text is not our wrapper


def test_centred_wrapper_is_found_when_a_read_back_leaves_width_ratio_out():
    (block,) = up.spec_to_blocks([{"type": "figure", "fn": "build_circle_figure", "args": {"radius": 1}}], {})
    lookup = {}

    def mat(b, bid, keep_ratio):
        body = b[b["type"]]
        kids = body.get("children") or []
        rest = {k: v for k, v in body.items() if k != "children" and (keep_ratio or k != "width_ratio")}
        b2 = {"id": bid, "type": b["type"], b["type"]: rest, "has_children": bool(kids)}
        lookup[bid] = [mat(k, f"{bid}.{i}", keep_ratio) for i, k in enumerate(kids)]
        return b2

    children = lambda b: lookup.get(b["id"], [])  # noqa: E731
    wrapper = mat(block, "w", keep_ratio=False)
    assert all("width_ratio" not in (c.get("column") or {}) for c in children(wrapper))
    assert nf.centred_figure_image(wrapper, children)["type"] == "image"
    lookup["w.0"] = [{"id": "x", "type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "text"}]}}]
    assert nf.centred_figure_image(wrapper, children) is None  # structure still has to match
    two = {"id": "h", "type": "column_list", "has_children": True}
    lookup["h"] = [{"id": "h1", "type": "column", "column": {}}, {"id": "h2", "type": "column", "column": {}}]
    assert nf.centred_figure_image(two, children) is None  # two columns is never ours


# ---- the Lab figure style (rules/03_stem.md section 3) ------------------------------------------------------------

LAB_BUILDS = ALL_BUILDS + [
    lambda: fb.build_function_graph_figure("1/x", x_min=-6, x_max=6, y_min=-9, y_max=9, vlines="0"),
    lambda: fb.build_open_top_box_sheet_figure(12, 8, 1),
    lambda: fb.build_angle_pair_figure(90, 35),
    lambda: fb.build_box3d_figure(3, 4, 5),
]


def _svg_root(build):
    return xml.dom.minidom.parseString(figure_to_svg(build())).documentElement


def _walk(node):
    yield node
    for child in node.childNodes:
        if child.nodeType == child.ELEMENT_NODE:
            yield from _walk(child)


@pytest.mark.parametrize("build", LAB_BUILDS)
def test_lab_one_stroke_width_except_grid(build):
    for el in _walk(_svg_root(build)):
        width = el.getAttribute("stroke-width") if el.nodeType == el.ELEMENT_NODE else ""
        if not width:
            continue
        assert width in {"1", "1.5"}, f"<{el.tagName}> has stroke-width {width}"
        if width == "1":  # only the grid hairlines
            parent = el
            while parent.nodeType == parent.ELEMENT_NODE and parent.getAttribute("class") != "grid":
                parent = parent.parentNode
            assert parent.nodeType == parent.ELEMENT_NODE, f"<{el.tagName}> is not in the grid group"


def test_lab_per_shape_stroke_width_is_accepted_and_ignored():
    fig = fb.build_function_graph_figure("x^2", x_min=-3, x_max=3, y_min=-1, y_max=9)
    for plot in fig["plots"]:
        plot["strokeWidth"] = 6
    for shape in fb.build_right_triangle_figure(3, 4)["shapes"]:
        shape["strokeWidth"] = 6
    tri = fb.build_right_triangle_figure(3, 4)
    tri["shapes"][0]["strokeWidth"] = 6
    for svg in (figure_to_svg(fig), figure_to_svg(tri)):
        assert 'stroke-width="6"' not in svg


@pytest.mark.parametrize("build", LAB_BUILDS)
def test_lab_no_not_to_scale_note_no_filled_arrows_no_badges(build):
    fig = build()
    svg = figure_to_svg(fig)
    assert "not to scale" not in svg.lower()
    assert "<marker" not in svg and "marker-end" not in svg  # arrowheads are open chevrons (stroked paths)
    line_colours = {"#18181b", "#71717a"} | {
        c for c, _ in __import__("math_engine.figure_svg", fromlist=["THEMES"]).THEMES.values()
    }
    for el in _walk(xml.dom.minidom.parseString(svg).documentElement):
        if el.tagName == "polygon":  # a polygon is a tint, never a solid arrow head
            assert el.getAttribute("fill") not in line_colours


def test_lab_a_stored_not_to_scale_note_is_not_drawn():
    fig = fb.build_circle_figure(3)
    fig["note"] = "Not to scale"
    assert "Not to scale" not in figure_to_svg(fig)
    fig["note"] = "\\angle 1 + \\angle 2 = 90^\\circ"
    assert "∠" in figure_to_svg(fig)  # a summary relation stays: one plain line under the drawing


@pytest.mark.parametrize("build", LAB_BUILDS)
def test_lab_tick_numbers_use_the_mono_class(build):
    import re

    root = _svg_root(build)
    number = re.compile(r"^[−\d.]+$")
    for el in _walk(root):
        if el.tagName != "text":
            continue
        content = "".join(n.data for n in el.childNodes if n.nodeType == n.TEXT_NODE)
        if el.getAttribute("class") == "tick":
            assert number.match(content), content
        else:
            assert not content.strip(), "math text is placed glyph by glyph in tspans"
    svg = figure_to_svg(build())
    assert "text.tick{font-family:'Geist Mono'" in svg
    if "cartesian" in str(build().get("kind")):
        assert 'class="tick"' in svg


def test_lab_default_size_card_and_tokens():
    root = _svg_root(lambda: fb.build_function_graph_figure("x^2"))
    assert (root.getAttribute("width"), root.getAttribute("height")) == ("480", "384")
    card = next(el for el in _walk(root) if el.tagName == "rect")
    assert (
        card.getAttribute("rx") == "12"
        and card.getAttribute("fill") == "#ffffff"
        and card.getAttribute("stroke") == "#e4e4e7"
    )
    from math_engine.figure_svg import THEMES, TOKENS

    assert {k: v[0] for k, v in THEMES.items()} == {
        "indigo": "#4f46e5", "emerald": "#059669", "amber": "#d97706", "rose": "#e11d48",
    }  # fmt: skip
    assert TOKENS["stroke"] == 1.5 and TOKENS["gridStroke"] == 1 and TOKENS["dash"] == "1.5 3"


def test_lab_tick_numbers_stay_off_the_curve():
    import re

    # y = 7/x: negative x ticks sit above the axis (the curve is below it), positive ones below
    svg = figure_to_svg(fb.build_function_graph_figure("7/x", x_min=-6, x_max=6, y_min=-9, y_max=9))
    ys = {
        m[2]: float(m[1])
        for m in re.findall(r'<text class="tick" x="([\d.]+)" y="([\d.]+)" text-anchor="middle">([^<]+)</text>', svg)
    }  # text-anchor middle = the x-axis numbers
    assert ys["−4"] < ys["4"]


def test_bare_question_mark_gets_equal_relation_spaces():
    from math_engine.figure_svg import _advance

    glyphs = {t: dx for dx, _dy, t, _k in _glyphs("l = ?")[0]}
    before = glyphs["="] - (glyphs["l"] + _advance("l", 17, True))
    after = glyphs["?"] - (glyphs["="] + _advance("=", 17, False))
    # a "?" is an ordinary symbol, not closing punctuation: the spaces around "=" are equal
    assert before > 3 and abs(before - after) < 0.5


def test_renderer_never_changes_title_case():
    fig = {"kind": "geometry_2d", "title": "Three-Sided Enclosure", "shapes": [], "labels": []}
    svg = figure_to_svg(fig)
    assert "Three-Sided Enclosure" in svg
    assert "THREE-SIDED" not in svg and "text-transform" not in svg


def test_radical_has_bar_over_radicand_and_no_brackets():
    import re

    from math_engine.figure_svg import _layout

    for src in ("sqrt(x - 3)", r"\sqrt{x - 3}", "$\\sqrt{x-3}$"):
        items, _w = _layout(src, 17)
        glyphs = [(dx, t) for dx, _dy, t, _s, k in items if k != "bar"]
        assert "\u221a" in [t for _dx, t in glyphs] and not {"(", ")"} & {t for _dx, t in glyphs}
        bars = [it for it in items if it[4] == "bar"]
        assert len(bars) == 1
        x_dx = next(dx for dx, t in glyphs if t == "x")
        assert abs(bars[0][0] - x_dx) < 1.5 and bars[0][2] > 20  # the bar starts at the radicand and spans it
    svg = figure_to_svg(fb.build_function_graph_figure("sqrt(x-3)", label="y = sqrt(x - 3)", x_min=3, x_max=6))
    assert "(" not in "".join(re.findall(r">([^<>]*)</tspan>", svg))


def test_axes_crossing_away_from_origin_label_both_values():
    fig = fb.build_function_graph_figure("sqrt(x-3)", x_min=2, x_max=12, y_min=-3, y_max=3, vlines="10")
    labels = _tick_values(figure_to_svg(fig))
    assert labels.count(2) == 2 and labels.count(0) == 1  # x crossing "2" plus the y tick 2; y crossing "0"


def test_origin_zero_stays_clear_of_the_line_y_equals_x():
    import math
    import re

    fig = fb.build_function_graph_figure("x", x_min=-5, x_max=5, y_min=-5, y_max=5)
    svg = figure_to_svg(fig)
    zeros = re.findall(r'<text class="tick" x="([\d.]+)" y="([\d.]+)" text-anchor="(\w+)">0</text>', svg)
    assert len(zeros) == 1
    x, y, anchor = float(zeros[0][0]), float(zeros[0][1]) - 4, zeros[0][2]
    ox, oy = (56 + 440) / 2, (36 + 336) / 2  # the plot centre: where the axes cross
    gx = x + (-3.5 if anchor == "end" else 3.5)  # the glyph centre, about 7px wide
    slope = 300 / 384  # screen pixels of y per pixel of x on the line y = x (5:4 plot)
    dist = abs((gx - ox) * slope + (y - oy)) / math.hypot(slope, 1)
    assert dist > 7, (gx, y, dist)  # the line must not cross the "0"


def test_note_keeps_text_around_not_to_scale():
    def drawn(note):
        import re

        fig = {"kind": "geometry_2d", "title": "t", "shapes": [], "labels": [], "note": note}
        svg = re.sub(r"<style.*?</style>|<title>.*?</title>", "", figure_to_svg(fig), flags=re.S)
        return re.sub(r"<[^>]+>|\s", "", svg)

    assert "Schematic" in drawn("Schematic; cut size x is not to scale.")
    assert "scale" not in drawn("Schematic; cut size x is not to scale.").lower()
    assert "scale" not in drawn("Not to scale").lower()  # nothing left: the note is dropped
    assert drawn("a + b = 90").count("90") == 1


def test_multi_letter_variable_runs_are_italic_math_letters():
    for label, letters in (("lw", "lw"), ("bh = 12", "bh"), ("xy", "xy")):
        glyphs = _glyphs(label)[0]
        kinds = {t: k for _dx, _dy, t, k in glyphs}
        assert all(kinds[c] == "i" for c in letters), (label, glyphs)
    assert {k for _dx, _dy, _t, k in _glyphs("cut size x")[0] if k == "s"}  # real words stay in the sans font


def test_sign_after_a_binary_operator_is_unary():
    from math_engine.figure_svg import _advance

    def space_after_second_minus(label):
        g = [(dx, t) for dx, _dy, t, _k in _glyphs(label)[0]]
        minus = [dx for dx, t in g if t == "\u2212"]
        three = next(dx for dx, t in g if t == "3")
        return three - (minus[1] + _advance("\u2212", 17, False))

    # the second minus is a sign, so no binary space follows it; the first one keeps its spaces
    assert space_after_second_minus("x - -3") < 0.5
    assert space_after_second_minus("2 + -3".replace("+", "-")) < 0.5
    g = [(dx, t) for dx, _dy, t, _k in _glyphs("x - -3")[0]]
    first_gap = next(dx for dx, t in g if t == "\u2212" and dx > 5)  # sanity: the glyphs exist
    assert first_gap > 0


def test_units_after_a_number_are_upright_with_a_space():
    from math_engine.figure_svg import _advance

    for label, unit in (("5 cm", "c"), ("12 km", "k"), ("5cm", "c"), ("3 kg", "k"), ("40 mL", "m")):
        g = _glyphs(label)[0]
        kinds = {t: k for _dx, _dy, t, k in g}
        assert kinds[unit] == "m", (label, g)  # upright, not the italic variable
        digit_end = max(dx + _advance(t, 17, False) for dx, _dy, t, _k in g if t.isdigit())
        unit_dx = next(dx for dx, _dy, t, _k in g if t == unit)
        assert unit_dx - digit_end >= 17 * 0.24, (label, unit_dx - digit_end)  # a normal space


def test_variables_and_plain_numbers_are_unchanged_by_the_unit_rule():
    assert all(k == "i" for _dx, _dy, t, k in _glyphs("lw")[0] if t in "lw")
    assert next(k for _dx, _dy, t, k in _glyphs("m + s")[0] if t == "m") == "i"  # bare m or s stays a variable
    g = [(dx, t, k) for dx, _dy, t, k in _glyphs("x = 5")[0]]
    assert [t for _dx, t, _k in g] == ["x", "=", "5"] and g[0][2] == "i" and g[2][2] == "m"


def _kind_of(label, ch, nth=0):
    return [k for _dx, _dy, t, k in _glyphs(label)[0] if t == ch][nth]


def test_unit_needs_a_plain_number_before_it():
    # a variable next to a digit, an exponent or a subscript stays an italic variable
    assert _kind_of("A = 2h", "h") == "i"
    assert _kind_of("t = 3s", "s") == "i"
    assert _kind_of(r"V = \pi r^2h", "h") == "i"
    assert _kind_of("x_1 m", "m") == "i"
    assert _kind_of("x2 m", "m") == "i"
    # a unit after a number is upright
    assert _kind_of("5 m", "m") == "m"
    assert _kind_of("3 s", "s") == "m"
    assert _kind_of("5cm", "c") == "m"
    assert _kind_of("40mL", "L") == "m"
    assert _kind_of("-2.5 kg", "k") == "m"


def test_rate_unit_m_per_s_is_upright_on_both_sides_of_the_slash():
    assert _kind_of("2 m/s", "m") == "m" and _kind_of("2 m/s", "s") == "m"
