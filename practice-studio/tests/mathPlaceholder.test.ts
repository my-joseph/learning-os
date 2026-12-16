import assert from "node:assert/strict";
import fs from "node:fs";
import { parseMathPlaceholder } from "../src/lib/mathPlaceholder";

const math = (text: string, mode: "mathlive" | "plain" = "mathlive") => parseMathPlaceholder(text, { mode });

assert.equal(math("Use $\\frac{a}{b}$ here").classification, "explicit-delimited");
assert.match(JSON.stringify(math("For example: \\dfrac{7a^3}{b^2}")), /\\tfrac/);
assert.equal(math("For example: \\sqrt{x+1}").classification, "latex-example");
assert.equal(math("For example: 3.7*10^4").classification, "ascii-math-example");
for (const value of ["For example: 6r^3+2r^5", "For example: 5q(q - 2)", "For example: 2x + 1", "For example: 3 - 4i", "For example: <1, -2, 3>", "For example: (-5, 4)", "For example: {-5, 4}", "For example: (-inf, a) U (a, inf)"]) {
  assert.equal(math(value).hasMath, true, value);
}
for (const value of ["For example: km/h", "For example: m/s", "For example: in RPM", "For example: ordinary words", "Enter interval, e.g. [a, b) or (-inf, a) U (a, inf)..."]) {
  assert.equal(math(value).hasMath, false, value);
}
for (const value of ["For example: \\frac{a}{b", "For example: \\href{https://x.test}{x}", "For example: \\htmlClass{bad}{x}", "For example: \\def\\x{y} x"]) {
  assert.equal(math(value).hasMath, false, value);
}
assert.equal(math("For example: 3/4", "plain").hasMath, false);
assert.equal(math("For example: \\frac{3}{4}", "plain").classification, "latex-example");
assert.equal(math("$x + 1").classification, "fallback-malformed");
assert.equal(math("$\\frac{a}{b}$ and $\\sqrt{x}$").segments.filter((s) => s.kind === "math").length, 2);
assert.equal(math("For example: 3/4", "mathlive").hasMath, true);
assert.equal(parseMathPlaceholder("For example: 3x^2", { mode: "mathlive", code: true }).hasMath, false);
assert.equal(parseMathPlaceholder("For example: \\frac{3}{4}", { mode: "mathlive", disabled: true }).hasMath, false);

const source = fs.readFileSync(new URL("../src/lib/mathPlaceholder.ts", import.meta.url), "utf8");
for (const forbidden of ["answerSpec", "accepted", "answerPlain", "answerDisplay", "trapValue"]) {
  assert.equal(source.includes(forbidden), false, `parser source must not reference ${forbidden}`);
}
console.log("mathPlaceholder tests passed");
