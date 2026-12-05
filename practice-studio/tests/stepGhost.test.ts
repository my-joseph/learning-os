import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import katex from "katex";
import { normalizeLatex } from "../src/components/MathRender";
import { describe, it } from "node:test";
import { buildGhost, buildWorkGhosts, GHOST_CLASS, ghostAriaLabel, givenLine, parseOp, splitSides } from "../src/lib/stepGhost";

// Synthetic lines for the unit cases below.
describe("parseOp", () => {
  it("accepts one operator and one operand", () => {
    assert.deepEqual(parseOp("-8"), { sign: "-", operand: "8" });
    assert.deepEqual(parseOp("−8"), { sign: "-", operand: "8" });
    assert.deepEqual(parseOp("+3x"), { sign: "+", operand: "3x" });
    assert.deepEqual(parseOp("×2"), { sign: "×", operand: "2" });
    assert.deepEqual(parseOp("÷4"), { sign: "÷", operand: "4" });
    assert.deepEqual(parseOp("×(3-4i)"), { sign: "×", operand: "(3-4i)" });
    assert.deepEqual(parseOp("\\times 2"), { sign: "×", operand: "2" });
  });
  it("rejects anything outside the grammar", () => {
    for (const bad of ["", "8", "x", "-", "+ +", "-8+", "-\\frac{1}{2}", "-8=3", "-{8}", "*8", "-(8", null, undefined, 8, "-8 and 3"]) {
      assert.equal(parseOp(bad as unknown), null, `rejects ${JSON.stringify(bad)}`);
    }
  });
});

describe("splitSides", () => {
  it("splits at the one top-level equals sign", () => {
    assert.deepEqual(splitSides("3x + 8 = 20"), ["3x + 8", "20"]);
    assert.deepEqual(splitSides("\\frac{a}{2} = b"), ["\\frac{a}{2}", "b"]);
  });
  it("returns null when the line is not clearly two sides (UNSPLITTABLE)", () => {
    for (const bad of [
      "3x + 8", // no equals
      "a = b = c", // two equals
      "x \\leq 4", // inequality
      "x \\neq 4",
      "x < 4",
      "\\begin{aligned} a &= b \\end{aligned}",
      "a = b \\\\ c = d",
      "f(x = 3",
      "= 4",
      "4 =",
      "",
      "\\text{if } x = 3 \\text{ then } y = 4",
    ]) {
      assert.equal(splitSides(bad), null, `unsplittable: ${bad}`);
    }
    assert.equal(splitSides(undefined), null);
  });
  it("ignores an equals sign inside brackets and refuses one inside text", () => {
    assert.equal(splitSides("f(a = 1) + 2"), null);
    assert.deepEqual(splitSides("f(a = 1) + x = 5"), ["f(a = 1) + x", "5"]);
    assert.equal(splitSides("\\text{(a=1)} + x = 5"), null);
  });
});

describe("buildGhost", () => {
  const ghost = (latex: string) => `\\htmlClass{step-ghost}{${latex}}`;
  it("adds the op to both sides", () => {
    const g = buildGhost("3x + 8 = 20", "-8")!;
    assert.equal(g.latex, `3x + 8${ghost(" - 8")} = 20${ghost(" - 8")}`);
    assert.equal(g.aria, "Subtract 8 from both sides");
  });
  it("wraps a side with a sum in brackets before multiply and divide", () => {
    const g = buildGhost("x + 2 = 7", "×3")!;
    assert.equal(g.latex, `${ghost("(")}x + 2${ghost(")")}${ghost(" \\times 3")} = 7${ghost(" \\times 3")}`);
    assert.equal(g.aria, "Multiply both sides by 3");
    const d = buildGhost("3x = 12", "÷3")!;
    assert.equal(d.latex, `3x${ghost(" \\div 3")} = 12${ghost(" \\div 3")}`);
    assert.equal(d.aria, "Divide both sides by 3");
  });
  it("keeps a bracketed operand and wraps a sum operand when subtracting", () => {
    assert.equal(buildGhost("a = b", "×(3-4i)")!.latex, `a${ghost(" \\times (3-4i)")} = b${ghost(" \\times (3-4i)")}`);
    assert.equal(buildGhost("a = b", "-x+1")!.latex, `a${ghost(" - (x+1)")} = b${ghost(" - (x+1)")}`);
    assert.equal(buildGhost("a = b", "+3x")!.aria, "Add 3x to both sides");
  });
  it("speaks squares and powers", () => {
    assert.equal(ghostAriaLabel(parseOp("-x^2")!), "Subtract x squared from both sides");
  });
  it("shows NO ghost when the previous line cannot be split, or the op is invalid, or there is no previous line", () => {
    assert.equal(buildGhost("3x + 8", "-8"), null);
    assert.equal(buildGhost("x \\leq 4", "-8"), null);
    assert.equal(buildGhost("3x + 8 = 20", "minus eight"), null);
    assert.equal(buildGhost(null, "-8"), null);
    assert.equal(buildGhost(undefined, "-8"), null);
    assert.equal(buildGhost("3x + 8 = 20", undefined), null);
  });
});


describe("givenLine (the line before step 1)", () => {
  it("prefers display when it is one equation", () => {
    assert.equal(givenLine("3x + 8 = 20", "Solve $a = b$ and $c = d$."), "3x + 8 = 20");
  });
  it("falls back to the prompt's only inline equation", () => {
    assert.equal(givenLine(undefined, "Solve $3x + 8 = 20$ for x."), "3x + 8 = 20");
    assert.equal(givenLine("not an equation", "Solve $3x + 8 = 20$ for x."), "3x + 8 = 20");
  });
  it("is null when unclear, so no ghost is drawn", () => {
    assert.equal(givenLine(undefined, "Solve $a = b$ and $c = d$."), null);
    assert.equal(givenLine(undefined, "No math here."), null);
    assert.equal(givenLine(undefined, "Evaluate $3x + 8$."), null);
    assert.equal(givenLine(undefined, undefined), null);
  });
});

describe("buildWorkGhosts", () => {
  it("wraps each line in the ghost class and numbers the aria labels", () => {
    const g = buildWorkGhosts(["z = (a)(c)+(a)(d)", "z = ac + ad"]);
    assert.equal(g[0].latex, "\\htmlClass{step-ghost}{z = (a)(c)+(a)(d)}");
    assert.deepEqual(g.map((x) => x.aria), ["Working, line 1 of 2", "Working, line 2 of 2"]);
  });
  it("keeps six lines at most and skips empty, long, unbalanced or command-injecting lines", () => {
    assert.equal(buildWorkGhosts(Array.from({ length: 9 }, (_, n) => `x = ${n}`)).length, 6);
    for (const bad of [undefined, null, 3, "x", "", "  ", ["x".repeat(401)], ["a = {b"], ["}a{"], ["\\href{x}{y}"], ["\\url{x}"], ["\\htmlClass{x}{y}"], ["\\def\\a{b}"], ["a\u0000b"], [5]]) {
      assert.deepEqual(buildWorkGhosts(bad as unknown), [], `rejects ${JSON.stringify(bad)}`);
    }
  });
});

it("renders every Q03 working line, operation ghost, and result accessibly", () => {
  const path = new URL("../../drills/data/MTH-T02-C01-U01/DRL-MTH-T02-C01-U01-07.json", import.meta.url);
  const fixture = JSON.parse(readFileSync(path, "utf8"));
  const pilot = fixture.problems.find((problem: { id: string }) => problem.id === "Q03");
  assert.equal(pilot?.steps.length, 17);
  let previous = givenLine(pilot.display, pilot.prompt);
  let operationCount = 0;
  let workCount = 0;
  for (const [index, step] of pilot.steps.entries()) {
    const render = (latex: string, kind: string) => {
      try {
        katex.renderToString(latex, {
          throwOnError: true,
          strict: (code) => code === "htmlExtension" ? "ignore" : "error",
          trust: (ctx) => ctx.command === "\\htmlClass" && ctx.class === GHOST_CLASS,
        });
      } catch {
        assert.fail(`Q03 step ${index + 1} has a KaTeX error in its ${kind}`);
      }
    };
    if (step.op) {
      const ghost = buildGhost(previous ? normalizeLatex(previous) : null, step.op);
      assert.ok(ghost, `Q03 step ${index + 1} must keep its operation ghost`);
      assert.match(ghost.aria, /^(?:(?:Add|Subtract) .+ both sides|(?:Multiply|Divide) both sides by .+)$/);
      render(ghost.latex, "operation ghost");
      operationCount++;
    }
    const work = buildWorkGhosts(step.work, normalizeLatex);
    assert.equal(work.length, step.work?.length ?? 0, `Q03 step ${index + 1} must keep all working lines`);
    for (const [line, ghost] of work.entries()) {
      assert.equal(ghost.aria, `Working, line ${line + 1} of ${work.length}`);
      render(ghost.latex, "working line");
      workCount++;
    }
    render(normalizeLatex(step.latex), "result");
    previous = step.latex;
  }
  assert.equal(operationCount, 4);
  assert.equal(workCount, 17);
});
