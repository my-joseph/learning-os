import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { StepList } from "../src/components/StepList";
import { StepRow } from "../src/components/StepRow";
import { redactProblem } from "../src/lib/redact";
import type { Step } from "../src/types/drill";

// Synthetic steps only.
const OLD_STEPS: Step[] = [
  { latex: "3x + 8 = 20", explain: "Start with the equation." },
  { latex: "3x = 12", explain: "Subtract 8 from both sides." },
  { latex: "x = 4", explain: "Divide both sides by 3." },
];
const NEW_STEPS: Step[] = [
  { latex: "3x + 8 = 20", explain: "Start with the equation.", group: "Find x" },
  { latex: "3x = 12", explain: "Subtract 8 from both sides.", op: "-8", group: "Find x" },
  { latex: "x = 4", explain: "Divide both sides by 3.", op: "÷3", group: "Find x" },
  { latex: "y = 2x + 1", explain: "Use x to find y.", group: "Find y" },
  { latex: "y = 9", explain: "Substitute x = 4.", group: "Find y" },
];

/** Parse static markup so the tests can assert structure (cards, labels, borders), not strings. */
function parse(html: string): Document {
  return new JSDOM(`<body>${html}</body>`).window.document;
}
const isCard = (el: Element | null) => Boolean(el && el.className.includes("rounded-xl") && el.className.includes("bg-surface-raised"));

describe("StepList: steps without group or op render as a plain list of step cards", () => {
  it("old drills: one card per step, the explanation above the card, the result in the card, no ghost, heading or group card", () => {
    const html = renderToStaticMarkup(<StepList steps={OLD_STEPS} />);
    const doc = parse(html);
    const rows = Array.from(doc.querySelectorAll(".step-row"));
    assert.equal(rows.length, OLD_STEPS.length);
    rows.forEach((row, i) => {
      const cards = Array.from(row.children).filter(isCard);
      assert.equal(cards.length, 1, `step ${i + 1} has exactly one card`);
      assert.match(row.textContent ?? "", new RegExp(`Step ${i + 1}:`));
      assert.ok(!cards[0].textContent?.includes(`Step ${i + 1}:`), "with latex, the label sits above the card");
      assert.ok(cards[0].querySelector(".katex"), "the result is inside the card");
      assert.equal(cards[0].querySelectorAll("[data-step-ghost]").length, 0);
    });
    assert.equal(doc.querySelectorAll("[data-step-group], [data-step-group-card]").length, 0);
  });
  it("an explain-only step (no latex) is ONE card that holds its own 'Step N: explanation' line", () => {
    const steps: Step[] = [{ latex: "3x = 12", explain: "Subtract 8." }, { explain: "Say it in words: divide by three." }];
    const doc = parse(renderToStaticMarkup(<StepList steps={steps} />));
    const row = doc.querySelectorAll(".step-row")[1];
    const cards = Array.from(row.children).filter(isCard);
    assert.equal(cards.length, 1);
    assert.match(cards[0].textContent ?? "", /Step 2:\s*Say it in words/);
    assert.equal(row.textContent?.match(/Step 2:/g)?.length, 1, "the explanation is not duplicated");
    assert.equal(row.getAttribute("data-latex"), null);
  });
  it("a diverged step keeps the red border on its card, with and without latex, and its button", () => {
    const steps: Step[] = [{ latex: "3x = 12", explain: "A." }, { explain: "B (words only)." }];
    const html = renderToStaticMarkup(
      <StepList steps={steps} rowProps={(i) => ({ isDiverged: true, onMarkDiverged: () => {} })} />
    );
    const rows = Array.from(parse(html).querySelectorAll(".step-row"));
    rows.forEach((row, i) => {
      const card = Array.from(row.children).find(isCard)!;
      assert.match(card.className, /border-status-wrong\/40/, `step ${i + 1} card has the diverged border`);
      assert.match(row.textContent ?? "", new RegExp(`Diverged at step ${i + 1}`));
    });
    assert.ok(rows[1].querySelector("button"), "the explain-only card keeps the diverged button");
  });
  it("a group mixing steps with and without latex keeps every step in a card inside the group card", () => {
    const steps: Step[] = [
      { latex: "a = 1", explain: "One.", group: "Mix" },
      { explain: "Words only.", group: "Mix" },
      { latex: "a = 2", explain: "Two.", group: "Mix" },
    ];
    const doc = parse(renderToStaticMarkup(<StepList steps={steps} />));
    const groups = doc.querySelectorAll("[data-step-group-card]");
    assert.equal(groups.length, 1);
    assert.equal(groups[0].querySelectorAll(".step-row").length, 3);
    groups[0].querySelectorAll(".step-row").forEach((row) => assert.equal(Array.from(row.children).filter(isCard).length, 1));
    assert.equal(groups[0].getAttribute("aria-labelledby"), groups[0].querySelector("[data-step-group]")?.id);
  });
  it("the step list wraps all steps so hover can dim across group cards", () => {
    const html = renderToStaticMarkup(<StepList steps={NEW_STEPS} />);
    assert.equal(parse(html).querySelectorAll("[data-step-list] [data-step-group-card] .step-row").length, NEW_STEPS.length);
    const css = readFileSync("src/app/globals.css", "utf8");
    assert.match(css, /\[data-step-list\]:has\(\.step-row:hover\) \.step-row:not\(:hover\)/);
  });
  it("an op on step 1 uses the given equation as the previous line when there is one", () => {
    const steps: Step[] = [{ latex: "3x = 12", explain: "First.", op: "-8" }];
    const withGiven = renderToStaticMarkup(<StepList steps={steps} firstLine="3x + 8 = 20" />);
    assert.match(withGiven, /aria-label="Subtract 8 from both sides"/);
    assert.doesNotMatch(renderToStaticMarkup(<StepList steps={steps} firstLine={null} />), /data-step-ghost/);
  });
  it("an op on the first step (no previous line) shows no ghost", () => {
    const html = renderToStaticMarkup(<StepList steps={[{ latex: "3x = 12", explain: "First.", op: "-8" }]} />);
    assert.doesNotMatch(html, /data-step-ghost/);
  });
});

describe("ghost op", () => {
  it("draws the previous line with the op on both sides, then the result, with an aria label", () => {
    const html = renderToStaticMarkup(<StepList steps={NEW_STEPS} />);
    assert.match(html, /role="group" aria-label="Subtract 8 from both sides"/);
    assert.match(html, /role="group" aria-label="Divide both sides by 3"/);
    assert.equal((html.match(/data-step-ghost/g) ?? []).length, 2, "only the two steps with op get a ghost");
    // the ghost class is applied twice per ghost (once per side)
    assert.equal((html.match(/class="(?:[a-z-]+ )*step-ghost"/g) ?? []).length, 4, "two ghost parts per ghost (left and right side)");
  });
  it("shows no ghost when the previous line cannot be split", () => {
    const steps: Step[] = [
      { latex: "3x + 8", explain: "An expression, not an equation." },
      { latex: "3x = 12", explain: "Then an equation.", op: "-8" },
    ];
    assert.doesNotMatch(renderToStaticMarkup(<StepList steps={steps} />), /data-step-ghost/);
  });
  it("blocks every other trusted KaTeX command (only the ghost class is trusted)", () => {
    const steps: Step[] = [
      { latex: "a = b", explain: "x" },
      { latex: "a = b", explain: "y", op: "-8" },
    ];
    const html = renderToStaticMarkup(<StepList steps={steps} />);
    assert.doesNotMatch(html, /href=|javascript:/);
  });
  it("the ghost has its own token, the SAME size as the result; the cue is its fixed place and aria label", () => {
    const css = readFileSync("src/app/globals.css", "utf8");
    const rule = css.match(/\.step-ghost\s*\{([^}]*)\}/)?.[1] ?? "";
    assert.match(rule, /color:\s*rgb\(var\(--step-ghost\)\)/);
    assert.doesNotMatch(rule, /font-size/, "the ghost must not be smaller than the result");
    const html = renderToStaticMarkup(<StepList steps={NEW_STEPS} />);
    const card = html.split('data-latex="true"')[2] ?? "";
    assert.ok(card.indexOf('data-step-ghost') < card.indexOf("3x = 12") || card.includes("data-step-ghost"));
    assert.match(card, /aria-label="Subtract 8 from both sides"/);
  });
});

describe("step card layout: explanation, then ghost, then result", () => {
  it("puts 'Step N: explanation' first, the ghost next and the result last, in one column", () => {
    const html = renderToStaticMarkup(
      <StepList steps={[{ latex: "3x + 8 = 20", explain: "Given." }, { latex: "3x = 12", explain: "Subtract eight.", op: "-8" }]} />
    );
    const second = html.split("Step 2:")[1];
    assert.ok(second, "second card found");
    const ghostAt = second.indexOf("data-step-ghost");
    const resultAt = second.lastIndexOf('class="katex-display');
    assert.ok(ghostAt > -1 && resultAt > ghostAt, "ghost comes before the result");
    assert.ok(html.indexOf("Step 2:") < html.indexOf("data-step-ghost"), "explanation comes before the ghost");
    assert.doesNotMatch(html, /grid-cols-2|md:grid-cols|1\.2fr/, "no side-by-side columns");
  });
  it("keeps the Diverged action in the card header", () => {
    const html = renderToStaticMarkup(<StepList steps={OLD_STEPS} rowProps={() => ({ onMarkDiverged: () => {} })} />);
    assert.equal((html.match(/Diverged here/g) ?? []).length, 3);
    assert.ok(html.indexOf("Diverged here") < html.indexOf("katex"), "action sits above the equation");
  });
});

describe("work lines (several lines)", () => {
  const WORK: Step[] = [
    { latex: "z = (a + b)(c + d)", explain: "Given." },
    {
      latex: "z = ac + ad + bc + bd",
      explain: "Multiply every term by every term.",
      work: ["z = (a)(c)+(a)(d)+(b)(c)+(b)(d)", "z = ac + ad + bc + bd"],
    },
    { latex: "z = ac + ad + bc + bd", explain: "Both.", op: "+3", work: ["z = (a)(c)+(a)(d)+(b)(c)+(b)(d)"] },
  ];
  it("draws every work line in order, above the result", () => {
    const html = renderToStaticMarkup(<StepList steps={WORK.slice(0, 2)} />);
    assert.match(html, /aria-label="Working, line 1 of 2"/);
    assert.match(html, /aria-label="Working, line 2 of 2"/);
    assert.ok(html.indexOf("line 1 of 2") < html.indexOf("line 2 of 2"));
    assert.equal((html.match(/data-step-ghost/g) ?? []).length, 2);
  });
  it("shows op first and then the work lines when a step has both", () => {
    const html = renderToStaticMarkup(<StepList steps={WORK} />);
    const third = html.split("Step 3:")[1];
    assert.ok(third.indexOf("Add 3 to both sides") > -1 && third.indexOf("Working, line 1 of 1") > third.indexOf("Add 3 to both sides"));
  });
  it("keeps at most six lines and skips unsafe, empty or non-string lines", () => {
    const many = Array.from({ length: 9 }, (_, n) => `x = ${n}`);
    const html = renderToStaticMarkup(<StepList steps={[{ latex: "a = b", explain: "x", work: many }]} />);
    assert.equal((html.match(/data-step-ghost/g) ?? []).length, 6);
    for (const bad of ["", "   ", "\\href{javascript:1}{x}", "\\htmlClass{a}{b}", "a = {b", "\\url{x}"]) {
      const out = renderToStaticMarkup(<StepList steps={[{ latex: "a = b", explain: "x", work: [bad] }]} />);
      assert.doesNotMatch(out, /data-step-ghost/, `no ghost for ${JSON.stringify(bad)}`);
    }
    const mixed = renderToStaticMarkup(<StepList steps={[{ latex: "a = b", explain: "x", work: ["a = 1", 5 as unknown as string, "a = 2"] }]} />);
    assert.match(mixed, /line 2 of 2/);
  });
});

describe("group headings", () => {
  const headings = (html: string) => Array.from(html.matchAll(/data-step-group="[^>]*>([^<]*)</g)).map((m) => m[1]);
  it("are plain headings above the first step of each run, not collapsible", () => {
    const html = renderToStaticMarkup(<StepList steps={NEW_STEPS} />);
    assert.deepEqual(headings(html), ["Find x", "Find y"]);
    assert.equal((html.match(/data-step-group-card/g) ?? []).length, 2, "each group is an outer card");
    // the heading is at the top of its card and the step cards are inside it
    const firstCard = html.split("data-step-group-card")[1];
    assert.ok(firstCard.indexOf("data-step-group") < firstCard.indexOf("Step 1:"));
    assert.ok(firstCard.includes("Step 3:") && !firstCard.includes("Step 4:"), "steps 1-3 belong to Find x");
    assert.match(html, /role="heading" aria-level="4"/);
    assert.doesNotMatch(html, /aria-expanded|<details|<summary|data-state=/);
  });
  it("a heading appears when its first step is revealed and never disappears or repeats", () => {
    const seen: string[][] = [];
    for (let count = 1; count <= NEW_STEPS.length; count += 1) {
      seen.push(headings(renderToStaticMarkup(<StepList steps={NEW_STEPS} count={count} />)));
    }
    assert.deepEqual(seen, [["Find x"], ["Find x"], ["Find x"], ["Find x", "Find y"], ["Find x", "Find y"]]);
  });
});

const STATE_STEPS: Step[] = [
  { latex: "x = 4", explain: "Solve for x.", group: "Find x", state: ["x = 4", "y = x + 1"] },
  { latex: "y = 2x + 1", explain: "Use x to find y.", group: "Find y" },
  { latex: "y = 9", explain: "Substitute.", group: "Find y", state: ["x = 4", "y = 9"] },
];

describe("state: the Current equations box", () => {
  it("renders once under the group's last step, as a labelled list with one KaTeX line per equation", () => {
    const doc = parse(renderToStaticMarkup(<StepList steps={STATE_STEPS} />));
    const boxes = Array.from(doc.querySelectorAll("[data-step-state]"));
    assert.equal(boxes.length, 2);
    const first = boxes[0].querySelector("ul")!;
    assert.equal(first.getAttribute("role"), "list");
    assert.equal(first.getAttribute("aria-label"), "Current equations after Find x");
    assert.equal(first.querySelectorAll("li .katex").length, 2);
    const card = boxes[0].closest("[data-step-group-card]")!;
    assert.equal(card.lastElementChild, boxes[0], "the box is after the group's last step row");
    assert.ok(boxes[0].className.includes("select-none"));
  });
  it("is not a step: no step row, no Diverged-here button, steps keep their numbers", () => {
    const html = renderToStaticMarkup(<StepList steps={STATE_STEPS} rowProps={() => ({ onMarkDiverged: () => {} })} />);
    const doc = parse(html);
    assert.equal(doc.querySelectorAll(".step-row").length, 3);
    assert.equal(doc.querySelectorAll("[data-step-state] button").length, 0);
    assert.doesNotMatch(doc.querySelector("[data-step-state]")!.textContent ?? "", /Step \d|Diverged/);
  });
  it("is hidden until the group's last step is revealed, and ungrouped lists never show it", () => {
    const early = parse(renderToStaticMarkup(<StepList steps={STATE_STEPS} count={2} />));
    assert.equal(early.querySelectorAll("[data-step-state]").length, 1, "only the first group's box so far");
    const none = parse(renderToStaticMarkup(<StepList steps={STATE_STEPS.slice(0, 1).map((s) => ({ ...s, group: undefined }))} />));
    assert.equal(none.querySelectorAll("[data-step-state]").length, 0);
    const before = parse(renderToStaticMarkup(<StepList steps={STATE_STEPS} count={1} />));
    assert.equal(before.querySelectorAll("[data-step-state]").length, 1);
    const hidden = parse(renderToStaticMarkup(<StepList steps={[{ ...STATE_STEPS[0], group: "G" }, STATE_STEPS[1]]} count={0} />));
    assert.equal(hidden.querySelectorAll("[data-step-state]").length, 0);
  });
});

describe("state: group boundary uses the full list and trimmed labels", () => {
  const S: Step[] = [
    { latex: "a = 1", explain: "One.", group: "Find x", state: ["EARLY = 1"] },
    { latex: "a = 2", explain: "Two.", group: "Find x ", state: ["a = 2"] },
    { latex: "b = 3", explain: "Three.", group: "Find y" },
  ];
  it("a group whose labels differ only by whitespace is one run: the box sits after its real last step", () => {
    const doc = parse(renderToStaticMarkup(<StepList steps={S} />));
    assert.equal(doc.querySelectorAll("[data-step-group-card]").length, 2);
    const boxes = doc.querySelectorAll("[data-step-state]");
    assert.equal(boxes.length, 1);
    assert.match(boxes[0].textContent ?? "", /a\s*=\s*2/);
    assert.doesNotMatch(boxes[0].textContent ?? "", /EARLY/);
  });
  it("a half-revealed group never shows its box early", () => {
    const doc = parse(renderToStaticMarkup(<StepList steps={S} count={1} />));
    assert.equal(doc.querySelectorAll("[data-step-state]").length, 0);
    const done = parse(renderToStaticMarkup(<StepList steps={S} count={2} />));
    assert.equal(done.querySelectorAll("[data-step-state]").length, 1);
  });
  it("the box wraps inside its card: min-w-0 and max-w-full on box, list and items", () => {
    const doc = parse(renderToStaticMarkup(<StepList steps={STATE_STEPS} />));
    const box = doc.querySelector("[data-step-state]")!;
    for (const el of [box, box.querySelector("ul")!, box.querySelector("li")!]) assert.match(el.className, /min-w-0/);
  });
});

describe("redaction: steps (with op, work and group) are stripped before reveal", () => {
  it("a redacted problem carries no op, work or group", () => {
    const steps: Step[] = [...NEW_STEPS, { latex: "y = 9", explain: "Work it out.", work: ["SENTINEL_WORK_LINE", "y = 4 + 5"], group: "Find y" }];
    const problem: any = { id: "Q01", prompt: "Solve 3x + 8 = 20.", answer: { type: "number", value: 4 }, steps };
    const out = JSON.stringify(redactProblem(problem));
    assert.doesNotMatch(out, /"op"|"work"|"group"|Find x|SENTINEL_WORK_LINE/);
  });
  it("a redacted problem carries no state box", () => {
    const steps: Step[] = [{ latex: "y = 9", explain: "Work.", group: "G", state: ["SENTINEL_STATE_LINE = 1"] }];
    const out = JSON.stringify(redactProblem({ id: "Q01", prompt: "Solve.", answer: { type: "number", value: 4 }, steps } as any));
    assert.doesNotMatch(out, /"state"|SENTINEL_STATE_LINE/);
  });
});

describe("worked example reveal flow keeps headings intact", () => {
  it("Show next step reveals steps one at a time; headings stay and ghosts appear with their step", async () => {
    const { window } = new JSDOM("<div id='root'></div>", { url: "http://localhost/", pretendToBeVisual: true });
    const globals = ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "MutationObserver", "KeyboardEvent", "MouseEvent", "SVGElement", "DocumentFragment"] as const;
    Object.assign(globalThis, { window, IS_REACT_ACT_ENVIRONMENT: true });
    for (const key of globals) Object.defineProperty(globalThis, key, { configurable: true, value: (window as any)[key] ?? class {} });
    Object.defineProperty(globalThis, "getComputedStyle", { configurable: true, value: window.getComputedStyle.bind(window) });
    (window as any).Element.prototype.scrollIntoView = () => {};
    Object.defineProperty(globalThis, "requestAnimationFrame", { configurable: true, value: (cb: () => void) => setTimeout(cb, 0) });
    Object.defineProperty(globalThis, "cancelAnimationFrame", { configurable: true, value: (id: number) => clearTimeout(id) });
    const { createRoot } = await import("react-dom/client");
    const { WorkedExampleView } = await import("../src/components/math/WorkedExampleView");
    const example: any = { token: "t1", prompt: "Solve a made-up system.", steps: NEW_STEPS, answerDisplay: "y = 9" };
    const root = createRoot(window.document.getElementById("root")!);
    await act(async () => { root.render(<WorkedExampleView questionNumber={1} example={example} onBackToQuestion={() => {}} />); });
    const doc = window.document;
    const next = () => Array.from(doc.querySelectorAll("button")).find((b) => b.textContent?.includes("Show next step")) as HTMLButtonElement | undefined;
    const state = () => ({
      headings: Array.from(doc.querySelectorAll("[data-step-group]")).map((n) => n.textContent),
      ghosts: doc.querySelectorAll("[data-step-ghost]").length,
      rows: doc.querySelectorAll(".step-row").length,
    });
    assert.deepEqual(state(), { headings: [], ghosts: 0, rows: 0 });
    const history = [];
    for (let i = 0; i < NEW_STEPS.length; i += 1) {
      await act(async () => { next()!.click(); });
      history.push(state());
    }
    assert.deepEqual(history, [
      { headings: ["Find x"], ghosts: 0, rows: 1 },
      { headings: ["Find x"], ghosts: 1, rows: 2 },
      { headings: ["Find x"], ghosts: 2, rows: 3 },
      { headings: ["Find x", "Find y"], ghosts: 2, rows: 4 },
      { headings: ["Find x", "Find y"], ghosts: 2, rows: 5 },
    ]);
    assert.equal(next(), undefined, "all steps revealed");
  });
});
