import assert from "node:assert/strict";
import React from "react";
import fs from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { PlainAnswerField } from "../src/components/workspace/PlainAnswerField";
import { MathLiveInput } from "../src/components/math/MathLiveInput";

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
assert.match(renderToStaticMarkup(<PlainAnswerField {...props} renderMathPlaceholder locked />), /math-placeholder-katex/);
assert.doesNotMatch(renderToStaticMarkup(<PlainAnswerField {...props} renderMathPlaceholder value="x" />), /math-placeholder-katex/);
assert.doesNotMatch(renderToStaticMarkup(<PlainAnswerField {...props} renderMathPlaceholder placeholder="For example: 2x + 1" />), /math-placeholder-katex/);
assert.doesNotMatch(renderToStaticMarkup(<PlainAnswerField {...props} renderMathPlaceholder code />), /math-placeholder-katex/);

const mathLive = fs.readFileSync(new URL("../src/components/math/MathLiveInput.tsx", import.meta.url), "utf8");
for (const token of ["MathPlaceholderContent", "aria-hidden", "pointer-events-none", "text-foreground-faint", "aria-describedby", "useId", "!ready && !value", "isEmpty && ready"]) {
  assert.match(mathLive, new RegExp(token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")), token);
}
assert.equal((mathLive.match(/className="sr-only"/g) || []).length, 1);
const emptyLoading = renderToStaticMarkup(<MathLiveInput value="" placeholder="For example: \\frac{a}{b}" ariaLabel="Answer" onChange={() => undefined} onCheck={() => undefined} />);
const nonEmptyLoading = renderToStaticMarkup(<MathLiveInput value="x" placeholder="For example: \\frac{a}{b}" ariaLabel="Answer" onChange={() => undefined} onCheck={() => undefined} />);
const disabledEmpty = renderToStaticMarkup(<MathLiveInput value="" placeholder="For example: \\frac{a}{b}" ariaLabel="Answer" disabled onChange={() => undefined} onCheck={() => undefined} />);
for (const markup of [emptyLoading, disabledEmpty]) {
  assert.match(markup, /katex/);
  assert.match(markup, /aria-label="Answer"/);
  assert.equal((markup.match(/class="sr-only"/g) || []).length, 1);
}
assert.match(nonEmptyLoading, />x</);
assert.match(nonEmptyLoading, /aria-label="Answer"/);
assert.equal((nonEmptyLoading.match(/class="sr-only"/g) || []).length, 1);
const globals = fs.readFileSync(new URL("../src/app/globals.css", import.meta.url), "utf8");
assert.match(globals, /\.math-placeholder-katex \.katex\s*\{[\s\S]*font-size:\s*1em;[\s\S]*line-height:\s*1;/);
console.log("mathPlaceholder field tests passed");
