"""Standalone SVG for a MathFigure spec (the same spec the Studio draws with React).

Used for Notion pages (`notion_sync.figures`), where there is no KaTeX: the SVG embeds KaTeX_Main, KaTeX_Math and
Geist Mono and places every math glyph at its own x, so it looks the same on any machine. Style = the "Lab" look,
`rules/03_stem.md` section 3; every number (colours, 1.5 stroke, sizes, glyph widths) comes from
`figure_tokens.json`, which the Studio (`practice-studio/src/components/MathFigure/*`) shares. Keep both renderers
in step when a shape, marker or plot type is added.
"""

from __future__ import annotations

import base64
import json
import math
import re
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Any

from math_engine.safe_expr import compile_expr, evaluate

TOKENS = json.loads(Path(__file__).with_name("figure_tokens.json").read_text(encoding="utf-8"))
_C = TOKENS["color"]
PLATE, HI, EDGE, MID, LO = _C["plate"], _C["hi"], _C["edge"], _C["mid"], _C["lo"]
SW, GRID_SW, DASH = TOKENS["stroke"], TOKENS["gridStroke"], TOKENS["dash"]
WIDTH, HEIGHT = TOKENS["size"]["width"], TOKENS["size"]["height"]
CARD_R = TOKENS["card"]["radius"]
FONT = "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica, Arial, sans-serif"
NOTE_H = 34


def _tint(hex_color: str, pct: float) -> str:
    """The colour mixed with white: `pct` of the colour, the rest white."""
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return "#" + "".join(f"{round(255 - (255 - c) * pct):02x}" for c in (r, g, b))


THEMES = {name: (t["line"], _tint(t["line"], TOKENS["themeFillMix"])) for name, t in TOKENS["themes"].items()}
INK_OF = {t["line"]: t["ink"] for t in TOKENS["themes"].values()}  # text on a coloured element uses the 700 ink


def _is_hex(color: Any) -> bool:
    return isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color) is not None


# Old specs and builders still carry the pre-Lab hexes: draw them with the Lab colour of the same hue.
_LEGACY = {
    "#6366f1": THEMES["indigo"][0],
    "#ea580c": THEMES["amber"][0],
}


def _spec_color(color: Any, default: str, dashed: bool = False) -> str:
    """The colour a spec asks for, in Lab terms; `default` when it names none. Helper grey becomes mid / edge."""
    if not _is_hex(color):
        return default
    c = color.lower()
    if c == "#94a3b8":
        return MID if dashed else EDGE
    return _LEGACY.get(c, c)


def _ln(dash: bool = False) -> str:
    """The one line style: 1.5, round caps and joins; dashed lines use the one dash."""
    base = f'stroke-width="{SW}" stroke-linecap="round" stroke-linejoin="round"'
    return f'{base} stroke-dasharray="{DASH}"' if dash else base


_SUP = str.maketrans("0123456789-+n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺ⁿ")
_SUB = str.maketrans("0123456789-+", "₀₁₂₃₄₅₆₇₈₉₋₊")
_SYMBOLS = {
    "pi": "π",
    "theta": "θ",
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "Delta": "Δ",
    "delta": "δ",
    "omega": "ω",
    "cdot": "·",
    "times": "×",
    "le": "≤",
    "leq": "≤",
    "ge": "≥",
    "geq": "≥",
    "ne": "≠",
    "neq": "≠",
    "infty": "∞",
    "pm": "±",
    "approx": "≈",
    "angle": "∠",
    "circ": "°",
    "degree": "°",
    "cup": "∪",
    "cap": "∩",
    "in": "∈",
    "notin": "∉",
    "subset": "⊂",
    "to": "→",
    "rightarrow": "→",
    "Rightarrow": "⇒",
    "iff": "⇔",
    "emptyset": "∅",
    "varnothing": "∅",
    "Sigma": "Σ",
    "Pi": "Π",
    "Omega": "Ω",
    "Theta": "Θ",
    "Lambda": "Λ",
    "Phi": "Φ",
    "lambda": "λ",
    "mu": "μ",
    "sigma": "σ",
    "phi": "φ",
    "rho": "ρ",
    "epsilon": "ε",
}
_BLACKBOARD = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ"}


def to_unicode(text: Any) -> str:
    """LaTeX-ish label to plain Unicode text (not escaped)."""
    s = str(text or "").replace("\\$", "\x00").replace("$", "").replace("\x00", "$")
    s = re.sub(r"\b(sqrt|cbrt)\(", lambda m: "√(" if m.group(1) == "sqrt" else "∛(", s)
    s = re.sub(r"\^\{?\\circ\}?", "°", s)
    s = re.sub(r"\\mathbb\{(\w)\}", lambda m: _BLACKBOARD.get(m.group(1), m.group(1)), s)
    s = re.sub(r"\\(?:text|textrm|textit|textbf|textsf|texttt|mathrm|mathbf|operatorname)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\(?:bar|overline)\{([^{}]*)\}", lambda m: "".join(c + "\u0304" for c in m.group(1)), s)
    s = re.sub(r"\\sqrt\[3\]\{([^{}]*)\}", r"∛(\1)", s)
    s = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", s)
    s = re.sub(r"([√∛])\((\w)\)", r"\1\2", s)  # √(x) -> √x for a single symbol
    s = re.sub(
        r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}",
        lambda m: "/".join(g if re.fullmatch(r"\w+", g) else f"({g})" for g in m.groups()),
        s,
    )
    s = re.sub(r"\\([A-Za-z]+)", lambda m: _SYMBOLS.get(m.group(1), m.group(1)), s)
    s = s.replace("\\,", " ").replace("\\ ", " ").replace("\\;", " ")

    def sup(m: re.Match) -> str:
        body = m.group(1) or m.group(2)
        return body.translate(_SUP) if re.fullmatch(r"[0-9n+-]+", body) else f"^({body})"

    def sub(m: re.Match) -> str:
        body = m.group(1) or m.group(2)
        return body.translate(_SUB) if re.fullmatch(r"[0-9+-]+", body) else f"_{body}"

    s = re.sub(r"\^\{([^{}]*)\}|\^([0-9n])", sup, s)
    s = re.sub(r"_\{([^{}]*)\}|_([0-9])", sub, s)
    return s.replace("{", "").replace("}", "").replace("\\", "")


def plain(text: Any) -> str:
    """LaTeX-ish label to plain Unicode text, XML-escaped."""
    return escape(to_unicode(text), quote=False)


# ----------------------------------------------------------------------------- text

# Math in figures uses KaTeX's own fonts, as Notion and the Studio do for equations: numbers, operators and
# function names upright (KaTeX_Main), single-letter variables italic (KaTeX_Math). Every glyph gets its own x from
# KaTeX's advance widths, so spacing does not depend on the viewer's text engine. Prose words (rare) use the sans font.
MATH_WORDS = {"sin", "cos", "tan", "cot", "sec", "csc", "ln", "log", "exp", "lim", "max", "min", "Re", "Im", "mod"}
# Units are upright text right after a number (KaTeX: \\text{cm}); a bare m or s elsewhere is a variable.
_UNITS = {"mm", "cm", "m", "km", "g", "kg", "s", "ms", "min", "h", "L", "mL", "N", "J", "W", "Pa", "rad"}
_STOP = {"is", "of", "to", "in", "on", "at", "or", "and", "not", "the", "for", "cut", "if", "by", "as"}
_M = TOKENS["math"]
_ADV = TOKENS["advanceEm"]
_SUP_BACK = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺ⁿ", "0123456789−+n"))
_SUB_BACK = dict(zip("₀₁₂₃₄₅₆₇₈₉₋₊", "0123456789−+"))
_RELATIONS = set("=≤≥≠≈∈∉⊂→⇒⇔")
_BINARY = set("+−×÷±·∪∩")
_PIECE = re.compile(
    r"[A-Za-z\u0370-\u03ff]+\u0304?|\^\([^()]*\)|\^.|_[A-Za-z0-9]+|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺ⁿ]+|[₀₁₂₃₄₅₆₇₈₉₋₊]+|\s+|.",
    re.S,
)
_FRAC = re.compile(r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}")
SANS_EM = 0.55  # average advance of a prose letter, em

Item = tuple  # (dx, dy, text, size, kind) with kind m | i | s, or (dx, dy, width, 0, "bar")


def _advance(ch: str, size: float, italic: bool) -> float:
    return _ADV["italic" if italic else "main"].get(ch, 0.5) * size


def _unit_context(pieces: list[str], n: int, unit_at: set[int]) -> bool:
    """Is the letter run at `pieces[n]` a unit? It is when it follows a plain number (digits, a decimal point, a
    minus), not a subscript, superscript or variable (`2h`, `r^2h`, `x_1 m` keep a variable). A single-letter unit
    needs a space after the number (`5 m`; `2h` is 2 times h); `5cm` needs none. `m/s`: the s after `m/` is a unit."""
    gap = n - 1
    spaced = gap >= 0 and pieces[gap].isspace()
    if spaced:
        gap -= 1
    if gap >= 1 and pieces[gap] == "/" and (gap - 1) in unit_at:
        return True
    start = gap
    while start >= 0 and (len(pieces[start]) == 1 and (pieces[start].isdigit() or pieces[start] == ".")):
        start -= 1
    if start == gap:  # no digits right before
        return False
    lead = pieces[start] if start >= 0 else ""
    if lead and (lead[-1].isalpha() or lead[0] in "_^" or lead[-1] == "\u0304"):
        return False  # x2 m, r^12 m: the digits belong to a name or an exponent
    return spaced or len(pieces[n].rstrip("\u0304")) > 1


def _layout_plain(s: str, size: float) -> tuple[list[Item], float]:
    """Glyph positions of one unicode math string: (items, total width)."""
    items: list[Item] = []
    cx, prev, prev_prose, space = 0.0, None, False, False
    pieces = _PIECE.findall(s)
    words = [w.rstrip("\u0304") for w in pieces if w and w[0].isalpha()]
    # a label with a real word in it is prose; without one, a short run such as lw, bh, xy is a product of variables
    wordy = any(w.isascii() and w not in MATH_WORDS and (len(w) >= 4 or w.lower() in _STOP) for w in words)
    unit_at: set[int] = set()
    for n, piece in enumerate(pieces):
        nxt = pieces[n + 1] if n + 1 < len(pieces) else ""
        if piece.isspace():
            space = True
            continue
        letters = piece.rstrip("\u0304")
        is_word = bool(letters) and letters[0].isalpha()
        prose = (
            is_word
            and letters not in MATH_WORDS
            and len(letters) > 1
            and letters.isascii()
            and (wordy or len(letters) > 3)
        )
        if space and (prose or prev_prose) and prev is not None:
            cx += 0.28 * size
        space = False
        if letters in _UNITS and _unit_context(pieces, n, unit_at):  # a unit after a number: upright, normal space
            unit_at.add(n)
            cx += 0.25 * size
            for ch in letters:
                items.append((cx, 0, ch, size, "m"))
                cx += _advance(ch, size, False)
            prev, prev_prose = "word", False
            continue
        if piece[0] in "^_" and len(piece) > 1 or piece[0] in "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺ⁿ₀₁₂₃₄₅₆₇₈₉₋₊":
            if piece[0] == "^":
                body, up = piece[1:].strip("()"), True
            elif piece[0] == "_":
                body, up = piece[1:], False
            elif piece[0] in _SUP_BACK:
                body, up = "".join(_SUP_BACK[c] for c in piece), True
            else:
                body, up = "".join(_SUB_BACK[c] for c in piece), False
            sub_items, sub_w = _layout_plain(body, size * _M["supScale"])
            dy = -_M["supRaise"] * size if up else _M["subLower"] * size
            items += [(cx + dx, dy + ddy, *rest) for dx, ddy, *rest in sub_items]
            cx += sub_w
            prev, prev_prose = "sup", False
            continue
        if is_word:
            if letters in MATH_WORDS:
                for ch in piece:
                    items.append((cx, 0, ch, size, "m"))
                    cx += _advance(ch, size, False)
            elif prose:
                items.append((cx, 0, piece, size, "s"))
                cx += SANS_EM * size * len(letters)
            else:
                for ch in piece:
                    greek_capital = "\u0391" <= ch <= "\u03a9"
                    italic = ch.isalpha() and not greek_capital
                    items.append((cx, 0, ch, size, "i" if italic else "m"))
                    cx += _advance(ch, size, italic)
            prev, prev_prose = ("word" if not prose else "prose"), prose
            continue
        ch = piece
        if ch == "-":
            nxt_prose = bool(nxt) and nxt[0].isalpha() and len(nxt.rstrip("\u0304")) > 1
            if prev_prose and nxt_prose:  # one-to-one keeps its hyphen, in the sans font
                items.append((cx, 0, "-", size, "s"))
                cx += 0.33 * size
                prev, prev_prose = "-", False
                continue
            ch = "\u2212"
        pad = 0.0
        if ch in _RELATIONS:
            pad = _M["relationEm"] * size
        elif ch in _BINARY:
            unary = ch in "+\u2212\u00b1" and (prev in (None, "(", ",", "[") or prev in _RELATIONS or prev in _BINARY)
            pad = 0.0 if unary else _M["binaryEm"] * size
        cx += pad
        items.append((cx, 0, ch, size, "m"))
        cx += _advance(ch, size, False) + pad
        if ch == ",":
            cx += _M["commaEm"] * size
        prev, prev_prose = ch, False
    return items, cx


def _find_radicals(raw: str) -> list[tuple[int, int, str, str]]:
    """Radicals in a label source: \\sqrt{..}, \\sqrt[3]{..}, sqrt(..), cbrt(..) -> (start, end, sign, radicand)."""
    out, i = [], 0
    pat = re.compile(r"\\sqrt\[3\]\{|\\sqrt\{|\b(?:sqrt|cbrt)\(")
    while m := pat.search(raw, i):
        opener = raw[m.end() - 1]
        closer = "}" if opener == "{" else ")"
        depth, j = 1, m.end()
        while j < len(raw) and depth:
            depth += (raw[j] == opener) - (raw[j] == closer)
            j += 1
        if depth:
            break
        cube = "[3]" in m.group(0) or m.group(0).startswith("cbrt")
        out.append((m.start(), j, "\u221b" if cube else "\u221a", raw[m.end() : j - 1]))
        i = j
    return out


def _layout(src: Any, size: float) -> tuple[list[Item], float]:
    """Glyph positions of a label, with stacked fractions (numerator, 1px bar, denominator)."""
    raw = str(src or "").replace("\\$", "\x00")
    items: list[Item] = []
    cx, last = 0.0, 0
    fsize = size * _M["fractionSize"] / _M["size"]
    events = sorted(
        [(m.start(), m.end(), "frac", m) for m in _FRAC.finditer(raw)]
        + [(st, en, "rad", (kind, body)) for st, en, kind, body in _find_radicals(raw)],
        key=lambda e: e[0],
    )
    todo = []
    for ev in events:  # a radical or fraction nested inside another is laid out by the recursive call
        if not todo or ev[0] >= todo[-1][1]:
            todo.append(ev)
    for st, en, what, data in todo:
        seg = raw[last:st]
        if seg:
            part, w = _layout_plain(to_unicode(seg.replace("\x00", "$")), size)
            items += [(cx + dx, dy, *rest) for dx, dy, *rest in part]
            cx += w
        if what == "frac":
            (ni, nw), (di, dw) = (_layout_plain(to_unicode(g), fsize) for g in data.groups())
            fw = max(nw, dw) + 6
            items += [(cx + (fw - nw) / 2 + dx, dy - 0.53 * size, *rest) for dx, dy, *rest in ni]
            items += [(cx + (fw - dw) / 2 + dx, dy + 0.38 * size, *rest) for dx, dy, *rest in di]
            items.append((cx + 1, -0.32 * size, fw - 2, 0, "bar"))
            cx += fw + 2
        else:  # radical: the sign, then the radicand under a bar (vinculum), no added brackets
            kind, body = data
            items.append((cx, 0, kind, size, "m"))
            cx += _advance(kind, size, False)
            inner, iw = _layout(body, size)
            items += [(cx + dx, dy, *rest) for dx, dy, *rest in inner]
            items.append((cx, -_M["radicalBarEm"] * size, iw + 1, 0, "bar"))
            cx += iw + 1
        last = en
    seg = raw[last:]
    if seg:
        part, w = _layout_plain(to_unicode(seg.replace("\x00", "$")), size)
        items += [(cx + dx, dy, *rest) for dx, dy, *rest in part]
        cx += w
    return items, cx


def text_width(src: Any, size: float = _M["size"]) -> float:
    return _layout(src, size)[1]


def _text(
    x: float,
    y: float,
    s: Any,
    size: float = _M["size"],
    anchor: str = "middle",
    color: str = HI,
    extra: str = "",
    mode: str = "mixed",
) -> str:
    """A math label centred on y (baseline = y + 0.35 em). `mode` is kept for old callers and ignored."""
    items, width = _layout(s, size)
    x0 = x - (width if anchor == "end" else width / 2 if anchor == "middle" else 0)
    base = y + 0.35 * size
    spans, bars = [], []
    for item in items:
        dx, dy, a, b, kind = item
        if kind == "bar":
            bars.append(
                f'<rect x="{x0 + dx:.1f}" y="{base + dy - 0.5:.1f}" width="{a:.1f}" height="1" fill="{color}"/>'
            )
            continue
        cls = {"m": "", "i": ' class="i"', "s": ' class="s"'}[kind]
        spans.append(
            f'<tspan x="{x0 + dx:.1f}" y="{base + dy:.1f}" font-size="{b:.1f}"{cls}>{escape(a, quote=False)}</tspan>'
        )
    text = f'<text class="m" fill="{color}" xml:space="preserve" {extra}>{"".join(spans)}</text>' if spans else ""
    return text + "".join(bars)


def _tick_text(x: float, y: float, value: float, anchor: str) -> str:
    """An axis number: Geist Mono, edge colour, real minus. `y` is the vertical centre."""
    label = f"{value:g}".replace("-", "\u2212")
    size = TOKENS["tick"]["size"]
    return f'<text class="tick" x="{x:.1f}" y="{y + 0.36 * size:.1f}" text-anchor="{anchor}">{label}</text>'


@lru_cache(maxsize=1)
def _font_face() -> str:
    """@font-face rules with the fonts as data URIs (an SVG shown as an image cannot fetch fonts)."""
    fonts = Path(__file__).with_name("fonts")
    rules = []
    for family, name, fmt, style, weight in (
        (TOKENS["fonts"]["main"], "KaTeX_Main-Regular.woff2", "woff2", "normal", "normal"),
        (TOKENS["fonts"]["math"], "KaTeX_Math-Italic.woff2", "woff2", "italic", "normal"),
        (TOKENS["fonts"]["mono"], "GeistMonoVF.woff", "woff", "normal", "100 900"),
    ):
        data = base64.b64encode((fonts / name).read_bytes()).decode()
        rules.append(
            f"@font-face{{font-family:'{family}';font-style:{style};font-weight:{weight};"
            f"src:url(data:font/{fmt};base64,{data}) format('{fmt}');}}"
        )
    t = TOKENS["tick"]
    rules.append(
        f"text.tick{{font-family:'{t['font']}',ui-monospace,Menlo,monospace;font-weight:{t['weight']};"
        f"letter-spacing:{t['letterSpacingEm']}em;fill:{EDGE};font-size:{t['size']}px}}"
        f"text.m{{font-family:KaTeX_Main,'Latin Modern Roman',serif}}"
        f"tspan.i{{font-family:KaTeX_Math,'Latin Modern Math',serif;font-style:italic}}"
        f"tspan.s{{font-family:{FONT};font-weight:500}}"
    )
    return "".join(rules)


def _chevron(x: float, y: float, ang: float, color: str) -> str:
    """An open arrowhead at the tip (x, y) pointing along `ang` (screen radians): two arms, never a filled triangle."""
    size, deg = TOKENS["chevron"]["size"], math.radians(TOKENS["chevron"]["angleDeg"])
    (x1, y1), (x2, y2) = ((x + size * math.cos(ang + s * deg), y + size * math.sin(ang + s * deg)) for s in (1, -1))
    return f'<path d="M{x1:.1f},{y1:.1f} L{x:.1f},{y:.1f} L{x2:.1f},{y2:.1f}" fill="none" stroke="{color}" {_ln()}/>'


_POS = {
    "top": (0, -18, "middle"),
    "bottom": (0, 20, "middle"),
    "left": (-12, 0, "end"),
    "right": (12, 0, "start"),
    "top-left": (-10, -16, "end"),
    "top-right": (10, -16, "start"),
    "bottom-left": (-10, 18, "end"),
    "bottom-right": (10, 18, "start"),
}


def _dashed(item: dict) -> bool:
    return bool(item.get("strokeDasharray"))


def _unit(dx: float, dy: float) -> tuple[float, float]:
    d = math.hypot(dx, dy) or 1.0
    return dx / d, dy / d


def _drop_not_to_scale(note: str) -> str:
    """Remove only the "not to scale" phrase (with its "is"/"are", punctuation and spaces); keep the rest of the note."""
    out = re.sub(r"[\s,;:\-\u2013\u2014]*\b(?:(?:is|are|drawn)\s+)?not\s+to\s+scale\b[\s.,;:]*", " ", note, flags=re.I)
    return re.sub(r"\s+", " ", out).strip(" ,;:-\u2013\u2014")


def figure_to_svg(figure: dict, width: int = WIDTH, height: int = HEIGHT) -> str:
    """A self-contained SVG string with an explicit size (Notion needs one). A `note` is the one summary line under
    the drawing; the old "Not to scale" note is dropped."""
    kind = figure.get("kind")
    stroke, fill = THEMES.get(figure.get("theme", "indigo"), THEMES["indigo"])
    if kind == "cartesian_graph" and figure.get("yAxis") is False:
        height = min(height, 110)  # a number line is one row
    note = str(figure.get("note") or "").strip()
    note = _drop_not_to_scale(note)
    drawing_h = height - (NOTE_H if note else 0)
    if kind == "geometry_2d":
        body = _geometry(figure, stroke, fill, width, drawing_h)
    elif kind == "cartesian_graph":
        body = _cartesian(figure, stroke, fill, width, drawing_h)
    else:
        body = ""
    label = escape(to_unicode(figure.get("title") or "Figure"), quote=True)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="{label}">',
        f"<title>{label}</title>",
        f"<defs><style>{_font_face()}</style></defs>",
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="{CARD_R}" fill="{PLATE}" stroke="{LO}"/>',
        body,
    ]
    if note:
        parts.append(_text(width / 2, height - NOTE_H / 2 - 4, note, color=HI))
    parts.append("</svg>")
    return "\n".join(parts)


# ----------------------------------------------------------------------------- geometry


def _geometry(fig: dict, stroke: str, fill: str, w: int, h: int) -> str:
    pad = 56
    pts = fig.get("points", {}) or {}
    coords = [list(p) for p in pts.values()]
    for sh in fig.get("shapes", []):
        c = pts.get(sh.get("center"))
        if c is None:
            continue
        rx = sh.get("radius", sh.get("radiusX", 0)) or 0
        ry = sh.get("radius", sh.get("radiusY", 0)) or 0
        coords += [[c[0] - rx, c[1] - ry], [c[0] + rx, c[1] + ry]]
    if not coords:
        coords = [[0, 0], [10, 10]]
    min_x, max_x = min(p[0] for p in coords), max(p[0] for p in coords)
    min_y, max_y = min(p[1] for p in coords), max(p[1] for p in coords)
    ww, wh = max(max_x - min_x, 1e-4), max(max_y - min_y, 1e-4)
    scale = min((w - 2 * pad) / ww, (h - 2 * pad) / wh)
    off_x = pad + ((w - 2 * pad) - ww * scale) / 2
    off_y = pad + ((h - 2 * pad) - wh * scale) / 2

    def sv(p) -> tuple[float, float]:
        return off_x + (p[0] - min_x) * scale, h - (off_y + (p[1] - min_y) * scale)

    def pt(name):
        return sv(pts[name]) if name in pts else None

    under: list[str] = []
    out: list[str] = []
    for sh in fig.get("shapes", []):
        t = sh.get("type")
        dash = _dashed(sh)
        col = _spec_color(sh.get("stroke"), stroke, dash)
        f = _tint(col, TOKENS["themeFillMix"]) if sh.get("fill") else "none"
        if t == "polygon":
            vs = [pt(v) for v in sh.get("vertices", []) if v in pts]
            if len(vs) >= 2:
                out.append(
                    f'<polygon points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in vs)}" fill="{f}" stroke="{col}" {_ln(dash)}/>'
                )
        elif t == "segment" and pt(sh.get("from")) and pt(sh.get("to")):
            (x1, y1), (x2, y2) = pt(sh["from"]), pt(sh["to"])
            out.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{col}" {_ln(dash)}/>')
            if sh.get("arrow"):
                out.append(_chevron(x2, y2, math.atan2(y2 - y1, x2 - x1), col))
        elif t == "circle" and pt(sh.get("center")):
            cx, cy = pt(sh["center"])
            out.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{sh.get("radius", 1) * scale:.1f}" fill="{f}" stroke="{col}" {_ln(dash)}/>'
            )
        elif t == "ellipse" and pt(sh.get("center")):
            cx, cy = pt(sh["center"])
            out.append(
                f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{sh.get("radiusX", 1) * scale:.1f}" '
                f'ry="{sh.get("radiusY", 1) * scale:.1f}" fill="{f}" stroke="{col}" {_ln(dash)}/>'
            )
        elif t == "arc" and pt(sh.get("center")):
            cx, cy = pt(sh["center"])
            r = sh.get("radius", 1) * scale
            a0, a1 = math.radians(sh.get("startAngle", 0)), math.radians(sh.get("endAngle", 90))
            x0, y0 = cx + r * math.cos(a0), cy - r * math.sin(a0)
            x1, y1 = cx + r * math.cos(a1), cy - r * math.sin(a1)
            large = 1 if (sh.get("endAngle", 90) - sh.get("startAngle", 0)) % 360 > 180 else 0
            out.append(
                f'<path d="M{x0:.1f},{y0:.1f} A{r:.1f},{r:.1f} 0 {large} 0 {x1:.1f},{y1:.1f}" fill="none" '
                f'stroke="{col}" {_ln(dash)}/>'
            )

    for mk in fig.get("markers", []):
        t = mk.get("type")
        if t in ("right_angle", "angle_arc"):
            v, a, b = pt(mk.get("vertex")), pt(mk.get("arm1")), pt(mk.get("arm2"))
            if not (v and a and b):
                continue
            if t == "right_angle":
                u1 = _unit(a[0] - v[0], a[1] - v[1])
                u2 = _unit(b[0] - v[0], b[1] - v[1])
                s = TOKENS["point"]["rightAngle"]
                p1 = (v[0] + u1[0] * s, v[1] + u1[1] * s)
                cor = (v[0] + (u1[0] + u2[0]) * s, v[1] + (u1[1] + u2[1]) * s)
                p2 = (v[0] + u2[0] * s, v[1] + u2[1] * s)
                out.append(
                    f'<polyline points="{p1[0]:.1f},{p1[1]:.1f} {cor[0]:.1f},{cor[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" '
                    f'fill="none" stroke="{HI}" {_ln()}/>'
                )
            else:
                r = mk.get("radius") or 24
                aa = math.atan2(a[1] - v[1], a[0] - v[0])
                sweep = math.atan2(b[1] - v[1], b[0] - v[0]) - aa
                sweep = (sweep + math.pi) % (2 * math.pi) - math.pi
                s0 = (v[0] + math.cos(aa) * r, v[1] + math.sin(aa) * r)
                s1 = (v[0] + math.cos(aa + sweep) * r, v[1] + math.sin(aa + sweep) * r)
                arc = f"A{r},{r} 0 0 {1 if sweep > 0 else 0} {s1[0]:.1f},{s1[1]:.1f}"
                under.append(
                    f'<path d="M{v[0]:.1f},{v[1]:.1f} L{s0[0]:.1f},{s0[1]:.1f} {arc} Z" '
                    f'fill="{_tint(stroke, TOKENS["themeFillMix"])}" stroke="none"/>'
                )
                out.append(f'<path d="M{s0[0]:.1f},{s0[1]:.1f} {arc}" fill="none" stroke="{stroke}" {_ln()}/>')
                if mk.get("label"):
                    mid = aa + sweep / 2
                    # push the label outward along the bisector and anchor it on the outer side, so a wide label
                    # grows away from the vertex instead of across the arms
                    c = math.cos(mid)
                    anchor = "start" if c > 0.3 else "end" if c < -0.3 else "middle"
                    out.append(
                        _text(
                            v[0] + c * (r + 8),
                            v[1] + math.sin(mid) * (r + 16),
                            mk["label"],
                            anchor=anchor,
                            color=INK_OF.get(stroke, HI),
                        )
                    )
        elif t == "tick" and pt(mk.get("p1")) and pt(mk.get("p2")):
            (x1, y1), (x2, y2) = pt(mk["p1"]), pt(mk["p2"])
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            ux, uy = _unit(x2 - x1, y2 - y1)
            for i in range(int(mk.get("count", 1))):
                o = (i - (int(mk.get("count", 1)) - 1) / 2) * 5
                cx, cy = mx + ux * o, my + uy * o
                out.append(
                    f'<line x1="{cx - uy * 6:.1f}" y1="{cy + ux * 6:.1f}" x2="{cx + uy * 6:.1f}" y2="{cy - ux * 6:.1f}" '
                    f'stroke="{stroke}" {_ln()}/>'
                )

    hidden = set(fig.get("hideDots") or [])
    for name in pts:
        if name in hidden:
            continue
        x, y = pt(name)
        out.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{TOKENS["point"]["vertexRadius"]}" fill="{HI}" '
            f'stroke="{PLATE}" stroke-width="{TOKENS["point"]["ring"]}"/>'
        )

    for lb in fig.get("labels", []):
        t = lb.get("type")
        if t == "point" and pt(lb.get("point")):
            x, y = pt(lb["point"])
            dx, dy, anchor = _POS.get(lb.get("position", "top"), _POS["top"])
            out.append(_text(x + dx, y + dy, lb.get("text") or lb["point"], anchor=anchor))
        elif t == "segment" and pt(lb.get("p1")) and pt(lb.get("p2")):
            (x1, y1), (x2, y2) = pt(lb["p1"]), pt(lb["p2"])
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            off, side = lb.get("offset", 18), lb.get("side", "auto")
            if side in ("top", "bottom", "left", "right"):
                mx += {"left": -off, "right": off}.get(side, 0)
                my += {"top": -off, "bottom": off}.get(side, 0)
            else:
                nx, ny = _unit(-(y2 - y1), x2 - x1)
                mx, my = mx + nx * off, my + ny * off
            # a label to the left or right of a segment grows away from it, so wide text never touches the line
            anchor = {"left": "end", "right": "start"}.get(side, "middle")
            if side in ("left", "right"):
                mx = (x1 + x2) / 2 + (-10 if side == "left" else 10)
            out.append(_text(mx, my, lb.get("text", ""), anchor=anchor))
        elif t == "free" and lb.get("coord"):
            x, y = sv(lb["coord"])
            out.append(_text(x, y, lb.get("text", "")))
    return "\n".join(under + out)


# ----------------------------------------------------------------------------- cartesian


def nice_step(lo: float, hi: float, target: int = 6) -> float:
    span = max(hi - lo, 1e-4)
    raw = span / target
    power = 10 ** math.floor(math.log10(raw))
    norm = raw / power
    mult = 1 if norm < 1.6 else 2 if norm < 3.5 else 5 if norm < 7.5 else 10
    step = mult * power
    return 1.0 if span >= 6 and step < 1 else round(step, 4)


def _ticks(lo: float, hi: float, step: float) -> list[float]:
    out, v = [], math.ceil(lo / step) * step
    while v <= hi + 1e-9:
        out.append(round(v, 6))
        v += step
    return out


def _pt_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    lsq = dx * dx + dy * dy
    if lsq <= 1e-9:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / lsq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _tick_cost(
    box: tuple[float, float, float, float],
    dashed_segs: list[tuple[float, float, float, float]],
    label_boxes: list[tuple[float, float, float, float]],
    curve_px: list[tuple[float, float]],
    margin: float = 6.0,
) -> float:
    """How bad a spot for a tick number is: collisions with dashed lines or chips, then closeness to the curve.
    A number is never dropped; the caller takes the cheapest side."""
    left_x, top_y, right_x, bot_y = box
    cost = 0.0
    for x1, y1, x2, y2 in dashed_segs:
        pts = [(x1 + (x2 - x1) * k / 12, y1 + (y2 - y1) * k / 12) for k in range(13)]
        if _box_gap(box, pts) <= margin:
            cost += 100
    for pl, pt, pr, pb in label_boxes:
        if right_x >= pl - margin and left_x <= pr + margin and bot_y >= pt - margin and top_y <= pb + margin:
            cost += 100
    return cost - min(_box_gap(box, curve_px), 40.0) if curve_px else cost


def _box_gap(box: tuple[float, float, float, float], points: list[tuple[float, float]]) -> float:
    """Distance from a box to the nearest sampled curve point."""
    left, top, right, bottom = box
    best = 1e9
    for px, py in points:
        d = math.hypot(max(left - px, 0, px - right), max(top - py, 0, py - bottom))
        if d < best:
            best = d
    return best


def _chip(x: float, y: float, label: Any, position: str, w: int, h: int):
    """A point label as a chip (white rect, 1px lo border) beside the point, joined by a dashed mid leader.
    Returns (leader svg, chip svg, box)."""
    ux, uy = {
        "top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0),
        "top-left": (-1, -1), "top-right": (1, -1), "bottom-left": (-1, 1), "bottom-right": (1, 1),
    }.get(position, (1, -1))  # fmt: skip
    chip = TOKENS["chip"]
    cw, ch = text_width(label) + 2 * chip["padX"], chip["height"]
    gap = 16
    cx = x + ux * (cw / 2 + (gap - 8 if uy else gap))
    cy = y + uy * (ch / 2 + (gap - 8 if ux else gap))
    cx = min(max(cx, cw / 2 + 6), w - cw / 2 - 6)
    cy = min(max(cy, ch / 2 + 6), h - ch / 2 - 6)
    dx, dy = _unit(cx - x, cy - y)
    leader = (
        f'<line x1="{x + dx * 6:.1f}" y1="{y + dy * 6:.1f}" x2="{cx:.1f}" y2="{cy:.1f}" stroke="{MID}" {_ln(True)}/>'
    )
    rect = (
        f'<rect x="{cx - cw / 2:.1f}" y="{cy - ch / 2:.1f}" width="{cw:.1f}" height="{ch}" rx="{chip["radius"]}" '
        f'fill="{PLATE}" stroke="{LO}"/>' + _text(cx, cy, label, anchor="middle")
    )
    return leader, rect, (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)


def _cartesian(fig: dict, stroke: str, fill: str, w: int, h: int) -> str:
    pl, pr, pt_, pb = 56, 40, 36, 48
    x0, x1 = fig.get("xRange", [-5, 5])
    y0, y1 = fig.get("yRange", [-5, 5])
    show_y = fig.get("yAxis", True) is not False
    xs = fig.get("xStep") or nice_step(x0, x1)
    ys = fig.get("yStep") or nice_step(y0, y1)
    left, right, top, bottom = pl, w - pr, pt_, h - pb

    def sx(v: float) -> float:
        return left + (v - x0) / max(x1 - x0, 1e-4) * (right - left)

    def sy(v: float) -> float:
        return bottom - (v - y0) / max(y1 - y0, 1e-4) * (bottom - top)

    ox = min(max(sx(0), left), right)
    oy = min(max(sy(0), top), bottom) if show_y else h / 2
    if not show_y:
        sy = lambda v: oy - v * 0  # noqa: E731 - a number line has one row
    out: list[str] = [
        f'<clipPath id="vp"><rect x="{left - 2}" y="{top - 6}" width="{right - left + 4}" height="{bottom - top + 12}"/></clipPath>'
    ]

    if fig.get("grid", True) and show_y:
        grid = []
        for v in _ticks(x0, x1, xs):
            if abs(v) > 1e-9:
                grid.append(f'<path d="M{sx(v):.1f},{top} L{sx(v):.1f},{bottom}"/>')
        for v in _ticks(y0, y1, ys):
            if abs(v) > 1e-9:
                grid.append(f'<path d="M{left},{sy(v):.1f} L{right},{sy(v):.1f}"/>')
        out.append(f'<g class="grid" fill="none" stroke="{LO}" stroke-width="{GRID_SW}">{"".join(grid)}</g>')

    # axes: edge colour, open chevrons at the positive ends, KaTeX italic letters
    labels = fig.get("axisLabels") or ["x", "y"]
    xe = right + 14
    out.append(f'<path d="M{left - 8},{oy:.1f} L{xe},{oy:.1f}" fill="none" stroke="{EDGE}" {_ln()}/>')
    out.append(_chevron(xe, oy, 0, EDGE))
    out.append(_text(xe + 8, oy + 5, labels[0], anchor="start"))
    if show_y:
        ye = top - 12
        out.append(f'<path d="M{ox:.1f},{bottom + 6} L{ox:.1f},{ye}" fill="none" stroke="{EDGE}" {_ln()}/>')
        out.append(_chevron(ox, ye, -math.pi / 2, EDGE))
        out.append(_text(ox + 10, ye + 2, labels[1], anchor="start"))

    plots = fig.get("plots", [])
    dashed_segs = [
        (
            sx(p.get("from", [0, 0])[0]),
            sy(p.get("from", [0, 0])[1]),
            sx(p.get("to", [0, 0])[0]),
            sy(p.get("to", [0, 0])[1]),
        )
        for p in plots
        if p.get("type") == "segment" and _dashed(p)
    ]
    curve_px: list[tuple[float, float]] = []
    for p in plots:
        if p.get("type") in ("function", "curve"):
            for run in _runs(p, x0, x1):
                curve_px += [(sx(x), sy(y)) for x, y in run]
        elif p.get("type") == "segment":
            (ax_, ay_), (bx_, by_) = p.get("from", [0, 0]), p.get("to", [0, 0])
            curve_px += [(sx(ax_ + (bx_ - ax_) * k / 8), sy(ay_ + (by_ - ay_) * k / 8)) for k in range(9)]

    chips: dict[int, tuple[str, str, tuple[float, float, float, float]]] = {}
    for idx, p in enumerate(plots):
        if p.get("type") == "point" and p.get("label"):
            chips[idx] = _chip(sx(p["coord"][0]), sy(p["coord"][1]), p["label"], p.get("position", "top-right"), w, h)
    chip_boxes = [c[2] for c in chips.values()]

    tick = TOKENS["axis"]["tick"]

    def num_width(v: float) -> float:
        return len(f"{v:g}") * TOKENS["tick"]["size"] * 0.62 + 2

    def best(cands: list[tuple[tuple[float, float, float, float], str]]):
        return min(cands, key=lambda c: _tick_cost(c[0], dashed_segs, chip_boxes, curve_px))

    cross_x = min(max(0.0, x0), x1)
    cross_y = min(max(0.0, y0), y1)
    for v in _ticks(x0, x1, xs):
        if show_y and abs(v - cross_x) < 1e-9:
            continue  # the crossing is labelled below
        tx = sx(v)
        out.append(
            f'<path d="M{tx:.1f},{oy - tick:.1f} L{tx:.1f},{oy + tick:.1f}" fill="none" stroke="{EDGE}" {_ln()}/>'
        )
        hw = num_width(v) / 2
        cands = [((tx - hw, oy + 6, tx + hw, oy + 18), "b")]
        if oy - 18 > 4:
            cands.append(((tx - hw, oy - 18, tx + hw, oy - 6), "a"))
        if cands[0][0][3] > h - 4 and len(cands) > 1:
            cands.reverse()
        box, _ = best(cands)
        out.append(_tick_text(tx, (box[1] + box[3]) / 2, v, "middle"))
    if show_y:
        for v in _ticks(y0, y1, ys):
            if abs(v - cross_y) < 1e-9:
                continue
            ty = sy(v)
            out.append(
                f'<path d="M{ox - tick:.1f},{ty:.1f} L{ox + tick:.1f},{ty:.1f}" fill="none" stroke="{EDGE}" {_ln()}/>'
            )
            nw = num_width(v)
            lbox = (ox - 8 - nw, ty - 7, ox - 8, ty + 7)
            rbox = (ox + 8, ty - 7, ox + 8 + nw, ty + 7)
            cands = [(lbox, "end")]
            if rbox[2] < w - 4:
                cands.append((rbox, "start"))
            if lbox[0] < 4 and len(cands) > 1:
                cands.reverse()
            box, anchor = best(cands)
            out.append(_tick_text(box[2] if anchor == "end" else box[0], ty, v, anchor))

        # where the axes cross: one "0" at a real origin, else the crossing value of each axis.
        # Each number takes the corner of the crossing (not on an axis) that is furthest from the curve.
        def corner(v: float, vert: str):
            nw = num_width(v)
            cy_ = oy + 12 if vert == "b" else oy - 12
            cands = []
            for side in ("l", "r"):
                bx = (ox - 8 - nw, ox - 8) if side == "l" else (ox + 8, ox + 8 + nw)
                cands.append(((bx[0], cy_ - 7, bx[1], cy_ + 7), side))
            box, side = best(cands)
            out.append(_tick_text(box[2] if side == "l" else box[0], cy_, v, "end" if side == "l" else "start"))

        if abs(cross_x) < 1e-9 and abs(cross_y) < 1e-9:
            below = [
                ((ox - 8 - num_width(0), oy + 5, ox - 8, oy + 19), "bl"),
                ((ox + 8, oy + 5, ox + 8 + num_width(0), oy + 19), "br"),
            ]
            above = [
                ((ox - 8 - num_width(0), oy - 19, ox - 8, oy - 5), "al"),
                ((ox + 8, oy - 19, ox + 8 + num_width(0), oy - 5), "ar"),
            ]
            box, where = best(below + above)
            left = where[1] == "l"
            out.append(_tick_text(box[2] if left else box[0], (box[1] + box[3]) / 2, 0, "end" if left else "start"))
        else:
            corner(cross_x, "b")
            corner(cross_y, "a")

    lines: list[str] = []
    top_layer: list[str] = []
    for idx, p in enumerate(plots):
        t = p.get("type")
        dash = _dashed(p)
        col = _spec_color(p.get("color"), stroke, dash)
        if t in ("function", "curve"):
            for run in _runs(p, x0, x1):
                pts = " ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in run)
                lines.append(f'<polyline points="{pts}" fill="none" stroke="{col}" {_ln(dash)}/>')
        elif t == "area":
            pts = _area(p, x0, x1)
            if pts:
                tint = _tint(col, TOKENS["themeFillMix"]) if _is_hex(p.get("color")) else fill
                lines.append(
                    f'<polygon points="{" ".join(f"{sx(x):.1f},{sy(y):.1f}" for x, y in pts)}" fill="{tint}" stroke="none"/>'
                )
        elif t == "segment":
            (ax, ay), (bx, by) = p.get("from", [0, 0]), p.get("to", [0, 0])
            scol = _spec_color(p.get("color"), MID if dash else HI, dash)
            lines.append(
                f'<line x1="{sx(ax):.1f}" y1="{sy(ay):.1f}" x2="{sx(bx):.1f}" y2="{sy(by):.1f}" stroke="{scol}" {_ln(dash)}/>'
            )
            if p.get("arrow"):
                lines.append(_chevron(sx(bx), sy(by), math.atan2(sy(by) - sy(ay), sx(bx) - sx(ax)), scol))
        elif t == "slope_triangle":
            (ax, ay), (bx, by) = p["p1"], p["p2"]
            a, c, b = (sx(ax), sy(ay)), (sx(bx), sy(ay)), (sx(bx), sy(by))
            amber = THEMES["amber"]
            lines.append(
                f'<polygon points="{a[0]:.1f},{a[1]:.1f} {c[0]:.1f},{c[1]:.1f} {b[0]:.1f},{b[1]:.1f}" fill="{amber[1]}" stroke="none"/>'
            )
            for (px, py), (qx, qy) in ((a, c), (c, b)):
                lines.append(
                    f'<line x1="{px:.1f}" y1="{py:.1f}" x2="{qx:.1f}" y2="{qy:.1f}" stroke="{MID}" {_ln(True)}/>'
                )
            lines.append(
                f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="{stroke}" {_ln()}/>'
            )
        elif t == "point":
            x, y = sx(p["coord"][0]), sy(p["coord"][1])
            pnt = TOKENS["point"]
            if idx in chips:
                top_layer.append(chips[idx][0])
            if p.get("hollow"):
                top_layer.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{pnt["radius"]}" fill="{PLATE}" stroke="{col}" {_ln()}/>'
                )
            else:
                top_layer.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{pnt["radius"]}" fill="{col}" stroke="{PLATE}" stroke-width="{pnt["ring"]}"/>'
                )
            if idx in chips:
                top_layer.append(chips[idx][1])
        elif t == "text":
            tcol = INK_OF.get(_spec_color(p.get("color"), HI), HI)
            top_layer.append(
                _text(
                    sx(p["coord"][0]),
                    sy(p["coord"][1]),
                    p.get("text", ""),
                    anchor=p.get("anchor", "middle"),
                    color=tcol,
                )
            )
    out.append(f'<g clip-path="url(#vp)">{"".join(lines)}</g>')
    out += top_layer
    return "\n".join(out)


def _runs(plot: dict, x0: float, x1: float) -> list[list[tuple[float, float]]]:
    if plot.get("type") == "curve":
        return [[(float(x), float(y)) for x, y in plot.get("points", [])]]
    lo, hi = plot.get("domain") or [x0, x1]
    lo, hi = max(lo, x0), min(hi, x1)
    coeffs, fn = plot.get("coefficients"), plot.get("fn")
    tree = compile_expr(fn) if fn and not coeffs else None
    runs, cur = [], []
    for i in range(121):
        x = lo + (hi - lo) * i / 120
        try:
            y = (
                sum(c * x ** (len(coeffs) - 1 - k) for k, c in enumerate(coeffs))
                if coeffs
                else evaluate(tree, {"x": x})
            )
        except (ArithmeticError, ValueError, KeyError, TypeError):
            y = None
        if y is None:
            if len(cur) > 1:
                runs.append(cur)
            cur = []
        else:
            cur.append((x, y))
    if len(cur) > 1:
        runs.append(cur)
    return runs


def _area(plot: dict, x0: float, x1: float) -> list[tuple[float, float]]:
    lo, hi = plot.get("domain") or [x0, x1]
    try:
        f1 = compile_expr(plot["fn1"])
        f2 = compile_expr(plot["fn2"]) if plot.get("fn2") else None
        xs = [lo + (hi - lo) * i / 60 for i in range(61)]
        upper = [(x, evaluate(f1, {"x": x})) for x in xs]
        lower = [(x, evaluate(f2, {"x": x}) if f2 else 0.0) for x in reversed(xs)]
    except (ArithmeticError, ValueError, KeyError, TypeError):
        return []
    return upper + lower
