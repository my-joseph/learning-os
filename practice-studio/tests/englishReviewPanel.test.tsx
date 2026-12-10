import assert from "node:assert/strict";
import { afterEach, beforeEach, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { publicDue, publicReviewRow, publicWrong } from "../src/lib/english/reviewRows";

const SECRET = "SECRET-TRAP-OR-ANSWER";
/** The engine row, with fields the panel must never show: a trap tag, a stage, dates, ids and a stray answer. */
const engineRow = (name: string, skillChannel: string, misses: number) => ({
  unitCode: "ENG-T01-C01-U01", archetypeKey: "c01", name, skillChannel, trapTag: SECRET, misses, recurring: misses >= 2,
  stage: 2, dueDate: "2026-12-11", lastMissDate: "2026-12-10", due: true, answerText: SECRET, itemId: "i_0000000000000001",
});

let dom: JSDOM;
const originalFetch = globalThis.fetch;
beforeEach(() => {
  dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost/english/practice", pretendToBeVisual: true });
  const { window } = dom;
  Object.assign(globalThis, { window, self: window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Event"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: window[key] });
  }
});
afterEach(() => { globalThis.fetch = originalFetch; });

function serve(due: Record<string, unknown> | null, wrong: Record<string, unknown> | null) {
  const calls: string[] = [];
  globalThis.fetch = (async (_input: unknown, init?: RequestInit) => {
    const cmd = (JSON.parse(String(init?.body)) as { cmd: string }).cmd;
    calls.push(cmd);
    const data = cmd === "review_due" ? due : wrong;
    return data ? Response.json(data) : Response.json({ error: "unavailable" }, { status: 503 });
  }) as typeof fetch;
  return calls;
}

async function mount() {
  const { createRoot } = await import("react-dom/client");
  const { EnglishReviewPanel } = await import("../src/components/english/ReviewPanel");
  const { ReviewGateProvider, useReviewGate } = await import("../src/components/english/ReviewGate");
  const el = dom.window.document.getElementById("root")!;
  const root = createRoot(el);
  let gate: ReturnType<typeof useReviewGate> | null = null;
  const Probe = () => { gate = useReviewGate(); return null; };
  await act(async () => root.render(<ReviewGateProvider><Probe /><EnglishReviewPanel /></ReviewGateProvider>));
  await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
  return { el, gate: () => gate!, text: () => el.textContent ?? "", links: () => Array.from(el.querySelectorAll("a")).map((a) => a.getAttribute("href")) };
}

const DUE = { dueCount: 3, byChannel: { reading: 2, writing: 1 }, entries: [engineRow("Hidden", "reading", 1)] };
const WRONG = { total: 3, entries: [engineRow("Nationality adjectives", "reading", 3), engineRow("Capital letters", "writing", 1)] };

it("shows the due count, the list ranked as sent, plain names and a Practise button per skill", async () => {
  const calls = serve(DUE, WRONG);
  const ui = await mount();
  assert.deepEqual(calls.sort(), ["review_due", "wrong_list"]);
  assert.match(ui.text(), /Due today/);
  assert.match(ui.text(), /3\s*due · reading 2 · writing 1/);
  assert.match(ui.text(), /What I get wrong/);
  const names = Array.from(ui.el.querySelectorAll("li")).map((li) => li.textContent);
  assert.equal(names.length, 2);
  assert.match(names[0]!, /Nationality adjectives.*Reading · missed 3 times · keeps coming back/);
  assert.match(names[1]!, /Capital letters.*Writing · missed 1 time$/);
  assert.deepEqual(ui.links(), ["/english/practice?review=reading", "/english/practice?review=writing"]);
});

it("zero-leak: no trap tag, answer, id, stage or date reaches the panel, even if the engine sends one", async () => {
  serve(DUE, WRONG);
  const ui = await mount();
  assert.ok(!ui.el.innerHTML.includes(SECRET));
  assert.ok(!ui.el.innerHTML.includes("i_0000000000000001"));
  assert.ok(!/2026-12-1\d/.test(ui.el.innerHTML));
  assert.deepEqual(Object.keys(publicReviewRow(engineRow("Name", "reading", 2))!).sort(), ["misses", "name", "recurring", "skillChannel"]);
  assert.equal(publicReviewRow(engineRow("Name", "listening", 2)), null, "listening and speaking never appear");
  assert.equal(JSON.stringify([publicDue(DUE), publicWrong(WRONG)]).includes(SECRET), false);
});

it("the list stays closed while a question is open and opens again after the answer", async () => {
  serve(DUE, WRONG);
  const ui = await mount();
  assert.equal(ui.el.querySelectorAll("li").length, 2);
  await act(async () => ui.gate().setQuestionOpen(true));
  assert.equal(ui.el.querySelectorAll("li").length, 0, "no names while a question is waiting");
  assert.match(ui.text(), /Opens after you answer/);
  const header = Array.from(ui.el.querySelectorAll("button")).find((b) => b.textContent === "What I get wrong")!;
  assert.equal(header.disabled, true);
  assert.equal(header.getAttribute("aria-expanded"), "false");
  await act(async () => ui.gate().setQuestionOpen(false));
  assert.equal(ui.el.querySelectorAll("li").length, 2);
});

it("empty state: nothing due, nothing wrong, and no Practise button", async () => {
  serve({ dueCount: 0, byChannel: { reading: 0, writing: 0 }, entries: [] }, { total: 0, entries: [] });
  const ui = await mount();
  assert.match(ui.text(), /Nothing to review yet/);
  assert.match(ui.text(), /Nothing you keep getting wrong yet/);
  assert.deepEqual(ui.links(), []);
});

it("a failed load says so calmly", async () => {
  serve(null, null);
  const ui = await mount();
  assert.match(ui.text(), /Could not load your review/);
});

it("it reads the numbers again after an answer", async () => {
  const calls = serve(DUE, WRONG);
  const ui = await mount();
  await act(async () => ui.gate().refresh());
  await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
  assert.equal(calls.filter((c) => c === "review_due").length, 2);
});
