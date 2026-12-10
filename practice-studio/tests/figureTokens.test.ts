/**
 * Token parity: math_engine/figure_tokens.json (source of truth, rules/03_stem.md section 3)
 * must equal the Studio style file figureStyle.ts. Fails on any difference.
 * Run: npx tsx tests/figureTokens.test.ts (from practice-studio/)
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import katex from "katex";
import { LAB, LAB_THEMES } from "../src/components/MathFigure/figureStyle";
import { UNITS, UNIT_SPACE_EM, toMathText } from "../src/lib/mathText";

const file = path.resolve(__dirname, "../../math_engine/figure_tokens.json");
const t = JSON.parse(readFileSync(file, "utf8"));

const eq = (name: string, actual: unknown, expected: unknown) =>
  assert.deepEqual(actual, expected, `${name}: figureStyle.ts has ${JSON.stringify(actual)}, tokens JSON has ${JSON.stringify(expected)}`);

eq("size", [LAB.width, LAB.height], [t.size.width, t.size.height]);
eq("color.plate", LAB.plate, t.color.plate);
eq("color.hi", LAB.hi, t.color.hi);
eq("color.edge", LAB.edge, t.color.edge);
eq("color.mid", LAB.mid, t.color.mid);
eq("color.lo", LAB.lo, t.color.lo);
eq("stroke", LAB.stroke, t.stroke);
eq("gridStroke", LAB.grid, t.gridStroke);
eq("dash", LAB.dash, t.dash);
eq("card.radius", LAB.cardRadius, t.card.radius);

for (const name of Object.keys(t.themes)) {
  const theme = LAB_THEMES[name as keyof typeof LAB_THEMES];
  assert.ok(theme, `theme ${name} missing in figureStyle.ts`);
  eq(`themes.${name}.line`, theme.line, t.themes[name].line);
  eq(`themes.${name}.ink`, theme.ink, t.themes[name].ink);
  eq(`themes.${name}.fill`, theme.fill, t.themeFillMix);
}
eq("theme names", Object.keys(LAB_THEMES).sort(), Object.keys(t.themes).sort());

eq("chevron.size", LAB.chevronArm, t.chevron.size);
eq("chevron.angleDeg", LAB.chevronAngle, t.chevron.angleDeg);
eq("point.radius", LAB.pointRadius, t.point.radius);
eq("point.ring", LAB.ring, t.point.ring);
eq("point.vertexRadius", LAB.vertexRadius, t.point.vertexRadius);
eq("point.rightAngle", LAB.rightAngle, t.point.rightAngle);
eq("chip.radius", LAB.chipRadius, t.chip.radius);
eq("chip.height", LAB.chipHeight, t.chip.height);
eq("chip.padX", LAB.chipPadX, t.chip.padX);
eq("axis.tick", LAB.tickHalf, t.axis.tick);
eq("tick.size", LAB.tickFontSize, t.tick.size);
eq("tick.letterSpacingEm", LAB.tickLetterSpacing, `${t.tick.letterSpacingEm}em`.replace(/^0\./, "."));
eq("tick.font", LAB.tickFont, t.tick.font);
eq("tick.weight", LAB.tickWeight, t.tick.weight);
eq("fonts.mono", LAB.tickFont, t.fonts.mono);

// Chip text and axis letters are KaTeX text, so they are compared as rendered px, not CSS px.
// Not compared on purpose: math.* spacing/fractionSize/supScale/..., advanceEm and fonts.main/fonts.math. They are
// engine-only: figure_svg.py lays glyphs out by hand, while the Studio lets KaTeX lay out the math itself.
// Label size: the rendered px matches the JSON; the CSS size is that divided by KaTeX's 1.21em scale.
eq("math.size", LAB.mathSize, t.math.size);
assert.ok(Math.abs(LAB.labelFontSize * LAB.katexScale - t.math.size) < 1e-9, "labelFontSize * katexScale must equal math.size");

// Units after a number: the Studio list equals `_UNITS` in math_engine/figure_svg.py, and the gap is 0.25em.
const py = readFileSync(path.resolve(__dirname, "../../math_engine/figure_svg.py"), "utf8");
const unitsMatch = /^_UNITS\s*=\s*\{([^}]*)\}/m.exec(py);
assert.ok(unitsMatch, "_UNITS not found in math_engine/figure_svg.py");
const engineUnits = [...unitsMatch[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]).sort();
eq("units", [...UNITS].sort(), engineUnits);
eq("unit space em", UNIT_SPACE_EM, 0.25);
const html = katex.renderToString(toMathText("5 cm").slice(1, -1), { throwOnError: true, strict: "error" });
assert.match(html, /margin-right:\s*0\.25em/, "rendered unit gap must be exactly 0.25em in the KaTeX DOM");

console.log("figureTokens: ok");
