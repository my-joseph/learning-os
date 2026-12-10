/**
 * Lab figure style (learner decision 2026-12-10): every drawn line is 1.5 (grid hairlines 1),
 * round caps and joins, constant at any size; no filled-triangle markers; no "Not to scale" text.
 * Run: npx tsx tests/mathFigureLab.test.tsx (from practice-studio/)
 */

import assert from "node:assert/strict";
import katex from "katex";
import { JSDOM } from "jsdom";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MathFigure } from "../src/components/MathFigure";
import { LAB, chevronPath, dashOf, labelMath, noteText, resolveColor, tickText, tint } from "../src/components/MathFigure/figureStyle";
import { placePointLabel } from "../src/lib/figureLayout";
import type { CartesianGraphSpec, Geometry2DSpec } from "../src/types/figure";

const graph: CartesianGraphSpec = {
  kind: "cartesian_graph",
  theme: "indigo",
  note: "Not to scale",
  xRange: [-6, 6],
  yRange: [-9, 9],
  xStep: 2,
  yStep: 3,
  plots: [
    { type: "function", fn: "x^2 - 4", strokeWidth: 6 },
    { type: "curve", points: [[-5, -8], [0, 0], [5, 8]], strokeWidth: 5, strokeDasharray: "6 4" },
    { type: "segment", from: [-5, 3], to: [5, 3], strokeWidth: 4, strokeDasharray: "4 4", arrow: true },
    { type: "point", coord: [-4, 2], label: "(-4, ?)", position: "top-right" },
    { type: "point", coord: [3, 5], hollow: true },
    { type: "slope_triangle", p1: [0, 0], p2: [2, 4] },
  ],
};

const geometry: Geometry2DSpec = {
  kind: "geometry_2d",
  theme: "amber",
  note: "Not to scale",
  points: { A: [0, 0], B: [4, 0], C: [0, 3], D: [2, 5] },
  shapes: [
    { type: "polygon", vertices: ["A", "B", "C"], fill: true, strokeWidth: 7 },
    { type: "segment", from: "A", to: "D", arrow: true, strokeWidth: 5, strokeDasharray: "3 3" },
    { type: "circle", center: "A", radius: 1, strokeWidth: 9 },
  ],
  markers: [
    { type: "right_angle", vertex: "A", arm1: "B", arm2: "C" },
    { type: "angle_arc", vertex: "B", arm1: "A", arm2: "C", label: "37^\\circ" },
  ],
  labels: [
    { type: "point", point: "A" },
    { type: "segment", p1: "A", p2: "B", text: "4\\text{ m}", highlight: true },
  ],
};

function render(spec: CartesianGraphSpec | Geometry2DSpec): Document {
  const html = renderToStaticMarkup(<MathFigure figure={spec} />);
  return new JSDOM(`<!doctype html><body>${html}`).window.document;
}

const STROKED = "path, line, polyline, polygon, circle, ellipse";

for (const [name, spec] of [["graph", graph], ["geometry", geometry]] as const) {
  const doc = render(spec);
  const text = doc.body.textContent ?? "";
  assert.doesNotMatch(text, /not to scale/i, `${name}: no "Not to scale" text`);
  assert.equal(doc.querySelectorAll("marker").length, 0, `${name}: arrowheads are chevrons, not <marker> triangles`);
  assert.equal(doc.querySelectorAll("foreignObject [class*='backdrop-blur'], filter").length, 0, `${name}: no blur badges`);

  const card = doc.querySelector("[data-figure-card='lab']") as HTMLElement;
  assert.ok(card, `${name}: Lab card`);
  assert.match(card.getAttribute("style") ?? "", /border:\s*1px solid #e4e4e7/);
  assert.match(card.getAttribute("style") ?? "", /border-radius:\s*12px/);

  let drawn = 0;
  doc.querySelectorAll(STROKED).forEach((el) => {
    const stroke = el.getAttribute("stroke");
    if (!stroke || stroke === "none") return;
    drawn += 1;
    const isGrid = !!el.closest("[data-figure-part='grid']");
    const isRing = el.tagName === "circle"; // point / vertex dots: 1.5 ring
    const want = isGrid ? "1" : String(LAB.stroke);
    assert.equal(el.getAttribute("stroke-width"), want, `${name}: <${el.tagName}> stroke-width ${el.getAttribute("stroke-width")} should be ${want}`);
    assert.equal(el.getAttribute("vector-effect"), "non-scaling-stroke", `${name}: <${el.tagName}> keeps 1.5 at any size`);
    if (!isGrid && !isRing) {
      assert.equal(el.getAttribute("stroke-linecap"), "round", `${name}: round caps`);
    }
    const dash = el.getAttribute("stroke-dasharray");
    if (dash) assert.equal(dash, LAB.dash, `${name}: the one dash`);
  });
  assert.ok(drawn > 5, `${name}: drew lines`);
}

// Graph specifics: hairline grid, chevron axes, mono tick numbers with a real minus, chips.
{
  const doc = render(graph);
  assert.ok(doc.querySelectorAll("[data-figure-part='grid'] line").length > 4, "grid hairlines drawn");
  const ticks = [...doc.querySelectorAll("[data-figure-part='ticks'] text")].map((t) => t.textContent);
  assert.ok(ticks.some((t) => t?.startsWith("−")), "tick numbers use the real minus sign");
  assert.ok(!ticks.some((t) => t?.startsWith("-")), "no hyphen-minus in tick numbers");
  const tickStyle = (doc.querySelector("[data-figure-part='ticks'] text") as Element).getAttribute("style") ?? "";
  assert.match(tickStyle, /font-weight:\s*500/);
  assert.match(tickStyle, /font-size:\s*11px/);
  const chip = doc.querySelector("[data-figure-part='chip']") as HTMLElement;
  assert.match(chip.getAttribute("style") ?? "", /border-radius:\s*6px/);
}

// Helpers
assert.equal(tickText(-4), "−4");
assert.equal(tickText(2.5), "2.5");
assert.equal(dashOf("9 9"), "1.5 3");
assert.equal(dashOf(undefined), undefined);
assert.equal(tint("#4f46e5", 0.15), "#e5e3fb");
assert.equal(resolveColor("#94a3b8", "indigo", true), LAB.mid);
assert.equal(resolveColor("#94a3b8", "indigo"), LAB.edge);
assert.equal(resolveColor("#6366f1", "rose"), "#4f46e5");
assert.equal(resolveColor("#ea580c", "rose"), "#d97706");
assert.equal(resolveColor("amber", "indigo"), "#d97706");
assert.equal(resolveColor(undefined, "rose"), "#e11d48");
// Chevron: two 7px arms at ±150° from the tip.
{
  const nums = chevronPath(100, 100, 0).match(/-?\d+(\.\d+)?/g)!.map(Number);
  const [ax, ay, , , bx, by] = nums;
  assert.ok(Math.abs(Math.hypot(ax - 100, ay - 100) - 7) < 0.1);
  assert.ok(Math.abs(Math.hypot(bx - 100, by - 100) - 7) < 0.1);
  assert.ok(ax < 100 && bx < 100, "arms trail behind a tip pointing right");
}

// Never drop a tick number: the x range starts at 2 (axes cross at x = 2) and a dashed vline sits at x = 10.
{
  const sqrt: CartesianGraphSpec = {
    kind: "cartesian_graph",
    theme: "indigo",
    xRange: [2, 12],
    yRange: [-4, 4],
    xStep: 2,
    yStep: 2,
    plots: [
      { type: "function", fn: "sqrt(x - 3)", domain: [3, 12] },
      { type: "segment", from: [10, 0], to: [10, 2.65], strokeDasharray: "4 4" },
    ],
  };
  const doc = render(sqrt);
  const nums = Array.from(doc.querySelectorAll("[data-figure-part='ticks'] text")).map((t) => t.textContent);
  for (const n of ["2", "4", "6", "8", "10", "12"]) assert.ok(nums.includes(n), `x tick ${n} is drawn`);
  assert.ok(nums.includes("0"), "y = 0 is a real tick on the y axis when the axes cross at x = 2");
  // A real origin gets one "0".
  const origin = Array.from(render(graph).querySelectorAll("[data-figure-part='ticks'] text")).filter(
    (t) => t.textContent === "0"
  );
  assert.equal(origin.length, 1);
}

// A bare "?" is an ordinary symbol, so "=" keeps its spaces; a title is never case-changed.
assert.equal(labelMath("l = ?"), "$l = {?}$");
assert.equal(labelMath("$w = ?$"), "$w = {?}$");
assert.equal(labelMath("$x = {?}$"), "$x = {?}$");
{
  const doc = render({ ...geometry, title: "Three-Sided Enclosure" });
  assert.match(doc.body.innerHTML, />Three-Sided Enclosure</);
  assert.ok(!/uppercase|capitalize/.test(doc.body.innerHTML), "no case transform");
}

// Label size: KaTeX scales text by 1.21em, so 17px rendered means a CSS size of 17 / 1.21.
assert.equal(LAB.mathSize, 17);
assert.ok(Math.abs(LAB.labelFontSize * LAB.katexScale - 17) < 1e-9);
{
  const doc = render(geometry);
  const sizes = Array.from(doc.querySelectorAll("foreignObject span[style*='font-size']")).map((e) =>
    parseFloat(/font-size:\s*([\d.]+)px/.exec(e.getAttribute("style") ?? "")?.[1] ?? "0")
  );
  assert.ok(sizes.length > 0 && sizes.every((v) => Math.abs(v * LAB.katexScale - 17) < 0.05), "labels render at 17px");
  const chip = render(graph).querySelector("[data-figure-part='chip']") as HTMLElement;
  assert.match(chip.getAttribute("style") ?? "", /font-size:\s*14\.0\d*px/);
}

// Chip height is the token (24), not a local number.
assert.equal(LAB.chipHeight, 24);
assert.equal(
  placePointLabel({ sx: 200, sy: 150, label: "(1, 2)", axisX: 48, axisY: 336, showY: true, svgWidth: 480, svgHeight: 384, padding: 48 }).height,
  24
);

// The origin "0" is never dropped and never sits on a line through the origin (y = x crosses quadrants I and III).
{
  const diag: CartesianGraphSpec = {
    kind: "cartesian_graph",
    theme: "indigo",
    xRange: [-6, 6],
    yRange: [-6, 6],
    xStep: 2,
    yStep: 2,
    plots: [{ type: "function", fn: "x" }],
  };
  const o = render(diag).querySelector("[data-figure-part='origin']") as Element;
  assert.ok(o, "origin 0 is drawn on y = x");
  const x = parseFloat(o.getAttribute("x") ?? "0");
  const y = parseFloat(o.getAttribute("y") ?? "0");
  // Origin is at (240, 192). Quadrant III (below-left) is on the line: the label must be above-left or below-right.
  const left = o.getAttribute("text-anchor") === "end";
  const below = y > 192;
  assert.ok(left !== below, `0 left/below mismatch: x=${x} y=${y}`);
}

// Notes: only the "Not to scale" phrase goes; any other text in the note stays.
assert.equal(noteText("Not to scale"), "");
assert.equal(noteText("not to scale."), "");
assert.equal(noteText(undefined), "");
assert.equal(noteText("Diagram only. Not to scale."), "Diagram only.");
assert.equal(noteText("Not to scale; cut size x is marked"), "cut size x is marked");
assert.equal(noteText("Schematic; cut size x is not to scale."), "Schematic; cut size x");
// Shared cases with math_engine/figure_svg.py (_drop_not_to_scale); keep both lists equal.
assert.equal(noteText("NOT TO SCALE \u2014 sketch"), "sketch");
assert.equal(noteText("Sketch, drawn not to scale."), "Sketch");
assert.equal(noteText("Not to scale"), "");
assert.equal(noteText("  Not to scale.  "), "");
assert.equal(noteText("Cut size x"), "Cut size x");
{
  const kept = render({ ...geometry, note: "Cut size x is the unknown. Not to scale." }).body.innerHTML;
  assert.match(kept, /Cut size x is the unknown\./);
  assert.ok(!/not to scale/i.test(kept));
}

// A sign right after a binary operator is unary in KaTeX already (no extra space): "x - -3".
{
  const html = katex.renderToString("x - -3");
  assert.equal((html.match(/class="mbin"/g) ?? []).length, 1, "only the first minus is a binary operator");
}

// Units after a number are upright with a 0.25em gap in every renderer (the rule lives in labelMath).
{
  const GAP = /margin-right:\s*0\.25em/;
  const geo = (text: string): Geometry2DSpec => ({
    kind: "geometry_2d",
    points: { A: [0, 0], B: [4, 0] },
    shapes: [{ type: "segment", from: "A", to: "B" }],
    labels: [{ type: "segment", p1: "A", p2: "B", text }],
  });
  const html = (spec: CartesianGraphSpec | Geometry2DSpec) => renderToStaticMarkup(<MathFigure figure={spec} />);
  assert.equal(labelMath("5 cm"), "$5\\kern0.25em\\mathrm{cm}$");
  assert.equal(labelMath("$5 cm$"), "$5\\kern0.25em\\mathrm{cm}$");
  assert.match(html(geo("5 cm")), GAP, "geometry segment label 5 cm is upright with the gap");
  assert.match(html(geo("$5 cm$")), GAP, "geometry $5 cm$ is upright with the gap");
  assert.doesNotMatch(html(geo("2h")), GAP, "2h in geometry stays an italic product");
  const cart = (label: string): CartesianGraphSpec => ({
    kind: "cartesian_graph", xRange: [-6, 6], yRange: [-6, 6], xStep: 2, yStep: 2,
    plots: [{ type: "point", coord: [2, 2], label }],
  });
  assert.match(html(cart("$5 cm$")), GAP, "cartesian $5 cm$ is upright with the gap");
  assert.match(html(cart("5 cm")), GAP, "cartesian 5 cm is upright with the gap");
  assert.doesNotMatch(html(cart("2h")), GAP, "cartesian 2h stays italic");
}

console.log("mathFigureLab: ok");
