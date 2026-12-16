import assert from "node:assert/strict";
import fs from "node:fs";
import { parseMathPlaceholder } from "../src/lib/mathPlaceholder";

const math = (text: string, mode: "mathlive" | "plain" = "mathlive") => parseMathPlaceholder(text, { mode });

assert.equal(math("Use $\\frac{a}{b}$ here").classification, "explicit-delimited");
assert.match(JSON.stringify(math("For example: \\dfrac{7a^3}{b^2}")), /\\tfrac/);
assert.equal(math("For example: \\sqrt{x+1}").classification, "latex-example");
assert.equal(math("For example: 3.7*10^4").classification, "ascii-math-example");
for (const [value, mode, tex] of [
  ["Enter one completely factored expression (e.g. 5u(u^2+2u+3)).", "mathlive", "5u(u^{2}+2u+3)"],
  ["Enter normalized scientific notation (e.g. 3.7*10^4).", "mathlive", "3.7\\times 10^{4}"],
  ["Enter one simplified expression with positive exponents (e.g. 7k^3/t^2).", "mathlive", "\\tfrac{7k^{3}}{t^{2}}"],
  ["Enter a simplified fraction (e.g. \\frac{3a^2}{b}).", "plain", "\\frac{3a^2}{b}"],
] as const) {
  const parsed = math(value, mode);
  assert.equal(parsed.segments[0].kind, "text");
  assert.equal(parsed.segments[0].text, value.slice(0, value.indexOf("e.g.") + 5));
  assert.equal(parsed.segments[1].kind, "math");
  assert.equal(parsed.segments[1].tex, tex);
  assert.deepEqual(parsed.segments.at(-1), { kind: "text", text: ")." });
}
assert.equal(math("For example: 5m(m - 2)").hasMath, true);
assert.equal(math("For example: 3s^2 + 4s").hasMath, true);
assert.equal(math("For example: 7m^3/s^2").hasMath, true);
for (const value of ["Enter a positive number in km/h", "For example: 12 m/s", "For example: 5 m", "For example: 60 in RPM"]) {
  assert.equal(math(value).hasMath, false, value);
}
assert.equal(math("For example: <1, -2, 3>").segments.find((s) => s.kind === "math")?.tex, "\\langle 1, -2, 3 \\rangle");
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
for (const mode of ["mathlive", "plain"] as const) {
  for (const value of [
    "Use $x$ and $y",
    "$x + 1$ and $2",
    "Use $x$ $",
    "$x$ and $$",
    "$$x$$",
    "$a + $b$",
    "$x$ + $y$ + $",
    "$a\\$",
    "$a$ and $b\\$",
    "\\\\$x$",
    "$x$ and \\frac{1}{2}",
    "Use \\frac{1}{2}, e.g. 2x + 1",
  ]) {
    const parsed = math(value, mode);
    assert.equal(parsed.classification, "fallback-malformed", `${mode}: ${value}`);
    assert.equal(parsed.hasMath, false, `${mode}: ${value}`);
    assert.equal(parsed.fallbackText, value, `${mode}: ${value}`);
    assert.deepEqual(parsed.segments, [{ kind: "text", text: value }], `${mode}: ${value}`);
  }
}
const costExample = math("Cost is \\$5, e.g. $x + 1$");
assert.equal(costExample.classification, "explicit-delimited");
assert.equal(costExample.hasMath, true);
assert.deepEqual(costExample.segments, [
  { kind: "text", text: "Cost is $5, e.g. " },
  { kind: "math", tex: "x + 1", raw: "$x + 1$" },
]);
const escapedDollar = math("$\\$5$");
assert.equal(escapedDollar.classification, "explicit-delimited");
assert.equal(escapedDollar.hasMath, true);
assert.equal(escapedDollar.segments.find((segment) => segment.kind === "math")?.tex, "\\$5");
for (const mode of ["mathlive", "plain"] as const) {
  const parsed = math("Use $\\frac{a}{b}$ and $x^2$", mode);
  assert.equal(parsed.classification, "explicit-delimited");
  assert.equal(parsed.hasMath, true);
  assert.equal(parsed.segments.filter((segment) => segment.kind === "math").length, 2);
}
assert.equal(math("For example: 3/4", "mathlive").hasMath, true);
assert.deepEqual(math("For example: 3/4.").segments.at(-1), { kind: "text", text: "." });
assert.equal(parseMathPlaceholder("For example: 3x^2", { mode: "mathlive", code: true }).hasMath, false);
assert.equal(parseMathPlaceholder("For example: \\frac{3}{4}", { mode: "mathlive", disabled: true }).hasMath, false);

const source = fs.readFileSync(new URL("../src/lib/mathPlaceholder.ts", import.meta.url), "utf8");
for (const forbidden of ["answerSpec", "accepted", "answerPlain", "answerDisplay", "trapValue"]) {
  assert.equal(source.includes(forbidden), false, `parser source must not reference ${forbidden}`);
}
console.log("mathPlaceholder tests passed");
