# 03_STEM — Mathematics, Physics & Parametric Visual Standards

**Module Code:** `RULES-STEM`  
**Applies To:** Mathematics (`MTH`), Physics (`PHY`), scientific derivations, LaTeX formatting, and educational diagram assets  
**Prerequisite:** Must adhere to `rules/00_core.md`, `rules/01_arch.md`, and `rules/02_pedagogy.md`  

---

## PART 1 — Mathematical Notation & Derivation Standards

### 1. Vertical Step-by-Step Derivation & Anti-Clumping Rule
When showing mathematical equation solving, algebraic simplification, worked examples, or drill problem derivations:
- **Never** chain multiple `=` steps horizontally across a single line ($A = B = C = D$).
- **Always** format step-by-step mathematical working **vertically from top to bottom** with each row representing a **single discrete transformation**:
  ```latex
  \begin{aligned}
    \left(\frac{34 + 10}{2}\right) \sqrt{15^2 - \left(\frac{34 - 10}{2}\right)^2} &= A \\
    \frac{34 + 10}{2} \sqrt{15^2 - \left(\frac{34 - 10}{2}\right)^2} &= A \\
    \frac{44}{2} \sqrt{15^2 - \left(\frac{34 - 10}{2}\right)^2} &= A \\
    \frac{44}{2} \sqrt{15^2 - 12^2} &= A \\
    \frac{44}{2} \sqrt{225 - 144} &= A \\
    \frac{44}{2} \sqrt{81} &= A \\
    22 \times 9 &= A \\
    A &= 198
  \end{aligned}
  ```
- **Granular Derivation Invariant (Photomath / Line-by-Line Standard):** Each row in the drill `steps` array must represent a single calculation step. Smashing multiple operations together (e.g. $\sqrt{15^2 - 12^2} = \sqrt{225 - 144} = \sqrt{81} = 9$) is strictly forbidden because it breaks the learner's ability to click "Mark Diverged Step" on the exact operation where their scratchpad calculation diverged.

- **Structural step detail.** `step_detail_errors` checks traceable single-variable results, explicit distribution across multi-term sides, source-verified elimination before cancellation, and expansion before combining, with $i^{2}$ visible before its replacement. For implicit scaling, show both whole-side scaling and term-by-term distribution. Show the full numerator over the full denominator as one equivalent fraction before splitting a complex quotient into real and imaginary parts. The fraction can appear in the setup, an earlier working line, the previous step, or on the other side of the equality that shows the split. Show the substituted form in `work` or on either side of the current or previous equality before simplifying. Write a substituted negative coefficient explicitly before simplifying its sign. An `op` ghost alone is enough for a valid single-term isolation. The independent Reviewer checks working and readability for structures beyond the automated checks.

### 2. KaTeX Notation & UI Rendering Standards
- **Inline Math:** Use KaTeX inline syntax (`$expr$`) for isolated symbols, variables, units, and short expressions (e.g., $x \in \mathbb{R}$, $v = 10\text{ m/s}$, $a^2 + b^2 = c^2$).
- **Step display fields.** `op` shows one operation applied to both sides of the previous single equation. It takes one operator (`+ - × ÷`) and one operand in plain syntax. An unreadable equation or operand fails validation. `work` holds 1–6 LaTeX lines shown before the result, after the operation ghost if present. Each line must equal the result side by side and trace to known equations from the setup or prior steps. The checker verifies scaling, elimination, substitution, and rearrangement against those sources. Repeated or reordered copies, added `+0`, multiplication or division by `1`, and fabricated cancelling terms are rejected. Show coefficients in brackets when grouping like terms. `group` is a plain English heading of 1–40 characters, with every step in a contiguous group and at least two distinct groups when used. `state` is an optional "Current equations" box of 1–4 equations, allowed only on the last step of a group: each line must equal a given or an earlier step result (never a `work` line), a variable already solved may appear only as its `var = value` line or in a live equation that some later step still uses (written like that step's source, never a substituted form from a later step), every value found so far must be listed, every equation the next group uses must be listed (more than 4 lines needed means split the group) (both roots of a quadratic, as a `\pm` line or two lines), variables are checked as written (`x - x + y` still uses `x`), and duplicates or unreadable lines are rejected. `work`, `op`, `group`, and `state` do not count as L2 real steps and stay within `steps[]` so they unlock with the solution.
- **Conjugate notation.** For algebra checks, `\bar{v}` and `\overline{v}` accept a single letter and give its conjugate a separate symbolic name. Nested, numeric, and compound bars, `\bar{i}`, `\bar{I}`, and raw internal names are rejected by the restricted parser.
- In new drills, wrap every equation, quantity, sign, variable, and math symbol in `steps[].explain` in `$...$`. `Replace $i^2$ with $-1$` passes and `Replace i^2 with -1.` fails.
- **No period after a sentence-final equation or math span:** Never put a period after `$...$`, `$$...$$`, `\(...\)`, or `\[...\]` at the end of a sentence (including at the end of the text, before a newline, right before a closing quote, bracket, or bold/italic marker, or right after closing emphasis markers `**`, `*`, `_`, `__` in any order or nesting), because the learner may read it as a multiplication dot. Drop the period after the equation or rephrase so the sentence ends in a word. Applies to every learner-visible text field (`prompt`, `context`, `checkpointHint`, `inputHint`, `placeholder`, `category`, `steps[].explain`, `steps[].group`, `answerSpec.options[].label`, `examples[].explanation`, `constraints[]`, `visibleTests[].name`, and `figure` text fields; Practice Studio fenced code blocks and inline code spans are ignored). Existing drills and active variants are grandfathered in the shrink-only `tests/data/math_period_baseline.json` (`python -m math_engine.ai_drill_ingest --math-period-gate`); new drills and variants must pass.
- **Prose Inside LaTeX:** Any English words or prose inside LaTeX (`display`, `steps[].latex`, `answerDisplay`) must be wrapped in `\text{...}` (never bare words, which KaTeX runs together in italics; enforced at ingest).
- **Block Equations:** Use native Notion `equation` blocks for major formulas, theorems, multi-line systems, and formal derivations.
- **Annotated Steps:** Pair complex algebraic transformations with brief explanatory text preceding or following the equation block to explain *why* an operation was performed (e.g., *"Divide both sides by the non-zero coefficient"*).
- **Mandatory `<FormattedText />` for Mistake Tags & UI Pills:** Whenever a `mistakeTags[].label`, `context`, `option.label`, or diagnostic message in `practice-studio` contains inline LaTeX (`$...$`), it **MUST** be rendered through `<FormattedText text={label} />` (never raw string `{t.label}`), and its pill container must use flexible height (`min-h-[28px] py-1`) rather than rigid fixed height so fractions (e.g., `$\frac{1}{2}$`) and exponents never clip or display raw `$` delimiters.

---

## PART 2 — Parametric Educational Diagrams & Vector Engine

### 3. Mandatory Parametric Diagram Generation for Spatial & Physical Content
Whenever illustrating geometric configurations (triangles, angles, circles, polygons, 3D solids), coordinate graphs, or physics diagrams (force vectors, free-body diagrams):
- AI must generate visual assets **programmatically** using structured mathematical parameters (via `math_engine.figure_builder`, attached automatically from the archetype's `figureBuilders` in the reasoning vault by `math_engine.figure_autofill`) rather than manually drawing static arbitrary coordinates.
- **Unified Design System Invariants ("Lab" figure style).** Every figure drawn from now on follows this. The values live in one place, `math_engine/figure_tokens.json`, the source of truth for `math_engine/figure_svg.py` (Notion). The Studio mirrors it by hand in the style file of the Studio `MathFigure` component (`figureStyle.ts`), and a parity test fails when the two differ; change the JSON first, then the mirror.
  - **Scope:** new figures only. Figures already on Notion pages stay as they are (no re-render, no re-upload, no spec migration). Studio figures restyle by themselves because they draw live from the spec.
  - **Card and colours:** white plate, 1px `#e4e4e7` border, `rx 12`, default size 480 x 384. Neutrals: hi `#18181b` (geometry lines, label text, vertex dots), edge `#71717a` (axes, ticks, tick numbers), mid `#d4d4d8` (dashed helper and leader lines), lo `#e4e4e7` (grid, borders). Themes `indigo`, `emerald`, `amber`, `rose` (diagrams only): line 600 (`#4f46e5`, `#059669`, `#d97706`, `#e11d48`), text ink 700 on coloured elements, fill = line colour mixed with white at 15%. Colour is a light tint plus a line of the same hue, no heavy fills. Studio answer-status colours stay in `practice-studio/src/lib/statusTone.ts`; amber is never an answer status colour.
  - **One line width:** every drawn line is 1.5 with round caps and joins (curves, shapes, arcs, axes, ticks, markers, arrowheads); grid hairlines are 1. Dashes are `1.5 3`. A per-shape `strokeWidth` in a spec is still accepted but ignored.
  - **Shapes:** arrowheads are open chevrons (two 7px arms), never filled triangles. Filled point r4 with a white ring, hollow point white with a line stroke, vertex dot r3.5 in hi, right-angle marker a 14px square corner. Axes in edge colour with chevrons at the positive ends; tick numbers go on the side away from the curve or a dashed line, and a tick number is never dropped. Where the axes do not cross at 0, label the crossing value on both axes (for y = √(x−3) on x from 2 to 12: "2" on x and "0" on y, since y = 0 is a real tick); only a real origin gets a single "0".
  - **Math text:** KaTeX's own fonts, as in Notion equations and the Studio (numbers and operators upright in `KaTeX_Main`, single-letter variables italic in `KaTeX_Math`, a real minus sign −), 17px, every glyph placed from KaTeX advance widths (0.2778em around `=`, 0.2222em around binary `+`/`−`, none for a sign, 0.1667em after a comma, superscripts 0.7 size raised 0.42em, stacked fractions, a radical with a bar over the radicand and no added brackets, as KaTeX draws it). Axis tick numbers are the only mono text: Geist Mono 500, 11px. `figure_svg.py` embeds all three fonts (`math_engine/fonts/`: KaTeX MIT, Geist OFL), so Notion shows them on any machine. Prose words (rare) use the sans UI font. A unit right after a number (`mm cm m km g kg s ms min h L mL N J W Pa rad`) is upright text with a normal space (`5 cm`, as KaTeX `\text{cm}`); a bare `m` or `s` elsewhere is a variable. A bare `?` in a label is an ordinary symbol (rendered `{?}`), so `l = ?` keeps equal spaces around `=`. Titles and labels are shown as stored (the renderer never changes case; write new titles in sentence case, old data stays). Write captions in sentence case with math in `$...$`.
  - **Labels and notes:** a point label is a chip (white rect, `rx 6`, 1px lo border) joined to its point by a dashed mid leader. No "Not to scale" note, and no banners, badges or alert boxes inside a figure. A summary relation (`∠1 + ∠2 = 90°`) is one plain math line under the drawing (the figure's `note`).
  - **Zero-leak is unchanged** (§6, and §3.1 below): never mark an answer.
  - **Parity:** `math_engine/figure_svg.py` and `practice-studio/src/components/MathFigure` draw the same spec with the same tokens; change both together.

### 3.1 Automatic Figure Attachment (Rule 11)
- **Every archetype decides about figures.** It declares either `figureBuilders` or `"figureNone": "<why a picture adds nothing>"`. Geometry, graphs of functions, number lines (inequalities, intervals), the complex plane, vectors, and anything a learner would sketch to understand the problem get `figureBuilders`. **Guard:** ingest and `--check` reject a problem whose archetype has neither (`require_figure_decision`). Older archetypes get the field the first time a drill uses them. The learner never has to ask for a picture.
- `figureBuilders`: `fn` from `math_engine/figure_builder.py`; `args` are numeric expressions over `givens` keys (`math_engine.safe_expr`: `+ - * / ^`, `sqrt`, `abs`, `exp`, `ln`, `log`, `sin`, `cos`, `tan`, `pi`); `labels` are string arguments as format strings over givens (`"{base:g} m"`), including the curve itself for `build_function_graph_figure` (`"expr": "{a:g}*(x-{h:g})^2+{k:g}"`). List several builders when drills name their givens differently; the first that builds is used.
- `ai_drill_ingest.ingest_ai_drill` calls `math_engine/figure_autofill.py` to attach `figure` automatically from `givens`, so the figure always matches the numbers in the prompt.
- **Unknowns are labelled `?`, not hidden.** For a reverse or multi-step problem, compute the unknown's size from the givens in `args` (e.g. `"radius": "sqrt(V/(pi*h))"`) and label it `"r = ?"`. The figure carries no "Not to scale" note. Never plot the unknown on a grid where it could be read off (a point whose coordinates are the answer, the roots of the equation being solved); there, use `figureNone`/`figureWaiver` or show only the givens.
- `figureWaiver` (a reason) on a single problem is only for a figure that would give the answer away even with `?` labels. **Guard:** if an archetype declares `figureBuilders` and no figure can be built from `givens` (and no `figureWaiver`), ingestion raises `AiContractError`.
- Builders for T02: `build_function_graph_figure` (any `safe_expr` function including piecewise `a if x < c else b` and `cbrt`; marked points on either curve; free and hollow points, so a relation given as ordered pairs needs no curve; dashed `vlines`/`hlines` for asymptotes and line tests; a second curve), `build_mapping_diagram_figure` (domain and range ovals with an arrow per pair), `build_number_line_figure` (interval notation, open/closed ends, rays), `build_complex_plane_figure` (points as arrows from 0, conjugate, modulus). A shape no builder draws: add a builder (code change) before writing archetypes for it.
- **Domain & Range archetypes (`answerSpec.type: "interval"`):** Ask for the domain or range in interval notation using `{"type": "interval", "value": "..."}` rather than a scalar endpoint or `choice`. For graph-reading problems, use `build_function_graph_figure` showing the curve and its solid/hollow endpoints (never plot the domain/range projection on a number line, which would give the answer away); for algebraic domain problems without a graph, set `figureNone` so the figure does not reveal the excluded values or endpoints.
- The Studio (`practice-studio/src/components/MathFigure`) and the SVG export (`math_engine/figure_svg.py`, used for Notion) draw the same spec; a new shape, marker or plot type goes into both.

---

## PART 3 — Native Asset Hosting & Hotlink Elimination

### 4. Strict Prohibition of External Image Hotlinking (Error 429 & 403 Prevention)
- AI must **NEVER** hotlink external third-party image URLs (such as `upload.wikimedia.org`, Wikipedia, or unauthenticated web servers) inside Notion image blocks.
- **Root Cause:** External hotlinks trigger aggressive automated rate-limiting (`HTTP 429 Too Many Requests`) and anti-hotlinking permission blocks (`HTTP 403 Forbidden`) on Notion clients, causing broken image placeholders for users.

### 5. Mandatory Native Notion File Upload API (`/v1/file_uploads`)
All visual assets (SVGs, diagrams, charts) must be uploaded directly to Notion's official cloud storage:
1. Initialize upload: `POST https://api.notion.com/v1/file_uploads` with payload `{"mode": "single_part"}`.
2. Binary upload: Send `multipart/form-data` with form field strictly named `file` containing the binary payload to the provided `upload_url`.
3. Block attachment: attach it as an image block:
   ```json
   {"object": "block", "type": "image", "image": {"type": "file_upload", "file_upload": {"id": "<file_upload_id>"}}}
   ```
   This is implemented in `notion_sync/figures.py` (`upload_svg`, `figure_block`); unit and chapter pages get figures through `figure` blocks in the `notion_sync.unit_page` spec, rendered from the same builders as drills.
4. **Centred, natural size (learner 2026-12-10):** a figure on a page is centred, not left-aligned, and is not stretched to full width (figures are 420px wide and stay that size). The Notion API has no image alignment field, so `figure_block` puts the image block in the middle column of a `column_list` with three columns: side 0.2 (one empty paragraph, because a column needs a child) | middle 0.6 (the image, caption kept on it) | side 0.2; the ratios sum to 1. Only a top-level figure is wrapped; a figure inside a toggle or list item stays a plain image, because the wrapper would nest past the API's two-level limit. Figures already on pages stay left-aligned: moving them means delete and recreate, which `rules/02` §7a forbids; `--refigure` redraws an old figure in place. Code that numbers page images (`unit_page._image_at` for `--recaption N` and `--refigure N`, and `scripts/page_audit.py`) goes through `notion_sync.figures.images_in_order`, which counts bare top-level images and the image inside exactly this wrapper (`centred_figure_image`: three columns 0.2/0.6/0.2, empty side paragraphs, one image in the middle); any other `column_list`, such as the learner's own layout, is never opened or counted, so the audit's suggested `--recaption N` always names the image `_image_at` edits. The snapshot shows a `column_list` or `column` as layout only, without extra indent.
*(Notion automatically converts this into a permanent native AWS S3 hosted file with type `file`, guaranteeing instant loading, zero rate-limiting, and 100% vector sharpness).*

### 6. Strict Zero-Leak Placeholder & Hint Invariant in Math & Physics Drills
- When generating STEM drills (`math_engine.ai_drill_ingest`, `math_engine.variant_bank`, or manual problem JSONs):
  - `inputHint` and `placeholder` must specify the expected unit or syntax (e.g., `Enter the integer angle measure in degrees`, `Enter leg length in meters`).
  - **Never** include the solution value in an example (e.g., writing `(e.g. 53)` when the solution is `53^\circ`, or `(e.g. 12)` when the solution is `12\text{ feet}`).
  - Intermediate hints (`checkpointHint`) must provide mathematical formulas or invariant identities (e.g., `Complementary angles sum to $90^\circ$`), never the numerical result of the current problem.
