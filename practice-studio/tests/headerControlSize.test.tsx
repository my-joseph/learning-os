import assert from "node:assert/strict";
import { it } from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { NewWordIconButton } from "../src/components/english/NewWordDialog";
import { ThemeToggleButton } from "../src/components/ui/ThemeToggleButton";
import { TooltipProvider } from "../src/components/ui/shadcn/Tooltip";

/** Guard: every control in the Studio header must keep the shared headerIcon size. A one-off size or min-size class made "+" larger than Theme and Playground once. */
const SIZE = /^(?:[a-z]+:)?(?:size|min-h|min-w|max-h|max-w|h|w)-/;
function sizeClasses(html: string, label: string): string[] {
  const tag = new RegExp(`<button[^>]*aria-label="${label}"[^>]*>`).exec(html)?.[0] ?? "";
  const cls = /class="([^"]*)"/.exec(tag)?.[1] ?? "";
  assert.ok(cls, `button "${label}" rendered`);
  return cls.split(/\s+/).filter((c) => SIZE.test(c)).sort();
}

it("the header '+' has exactly the same size classes as the Theme toggle (headerIcon, no override)", () => {
  const html = renderToStaticMarkup(<TooltipProvider>
    <NewWordIconButton />
    <ThemeToggleButton variant="header" theme="light" onToggle={() => {}} />
  </TooltipProvider>);
  const plus = sizeClasses(html, "New word");
  assert.deepEqual(plus, sizeClasses(html, "Switch to dark mode"));
  assert.ok(plus.includes("size-touch") && plus.includes("lg:size-control-sm"), "uses the headerIcon size");
});
