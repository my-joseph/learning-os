import assert from "node:assert/strict";
import React from "react";
import fs from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { PlainAnswerField } from "../src/components/workspace/PlainAnswerField";

const props = {
  value: "",
  onChange: () => undefined,
  onCheck: () => undefined,
  placeholder: "For example: \\frac{a}{b}",
  "aria-label": "Answer",
  isChecking: false,
};

const plain = renderToStaticMarkup(<PlainAnswerField {...props} />);
assert.doesNotMatch(plain, /math-placeholder-katex/);
const opted = renderToStaticMarkup(<PlainAnswerField {...props} renderMathPlaceholder />);
assert.match(opted, /math-placeholder-katex/);
assert.match(opted, /aria-hidden="true"/);
assert.match(opted, /pointer-events-none/);
assert.match(opted, /placeholder:text-transparent/);
assert.match(opted, /placeholder="For example: \\frac\{a\}\{b\}"/);
assert.match(opted, /aria-label="Answer"/);
assert.doesNotMatch(renderToStaticMarkup(<PlainAnswerField {...props} renderMathPlaceholder value="x" />), /math-placeholder-katex/);
assert.doesNotMatch(renderToStaticMarkup(<PlainAnswerField {...props} renderMathPlaceholder placeholder="For example: 2x + 1" />), /math-placeholder-katex/);
assert.doesNotMatch(renderToStaticMarkup(<PlainAnswerField {...props} renderMathPlaceholder code />), /math-placeholder-katex/);

const mathLive = fs.readFileSync(new URL("../src/components/math/MathLiveInput.tsx", import.meta.url), "utf8");
for (const token of ["MathPlaceholderContent", "aria-hidden", "pointer-events-none", "text-foreground-faint", "aria-describedby", "useId", "!ready && !value", "isEmpty && ready"]) {
  assert.match(mathLive, new RegExp(token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")), token);
}
assert.equal((mathLive.match(/className="sr-only"/g) || []).length, 1);
console.log("mathPlaceholder field tests passed");
