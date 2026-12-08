import assert from "node:assert/strict";
import { afterEach, beforeEach, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";

const SESSION_R = "s_1111111111111111";
const SESSION_W = "s_2222222222222222";
const TYPED = "PRIVATE-GUIDED-SENTINEL";
const base = { unitCode: "ENG-T01-C01-U01", archetypeKey: "c01", content: "grammar", role: "use", context: "class chat", instruction: "Do it." };
const mc = (n: number) => ({ ...base, itemId: `i_000000000000000${n}`, formatId: "grammar-form-choice", skillChannel: "reading", responseType: "mc", prompt: `Pick ${n}`, options: ["A one", "B two", "C three"] });
const gap = { ...base, itemId: "i_00000000000000a1", formatId: "grammar-typed-gap", skillChannel: "writing", responseType: "gap-fill", prompt: "Gap", template: "I'm ____ Brazil." };
const order = { ...base, itemId: "i_00000000000000a2", formatId: "grammar-token-order", skillChannel: "writing", responseType: "ordering", prompt: "Order", tokens: ["from", "Brazil.", "I'm"] };
const edit = { ...base, itemId: "i_00000000000000a3", formatId: "writing-edit-mechanics", skillChannel: "writing", responseType: "short-writing", prompt: "Edit", sourceText: "i'm an engineer" };
const guided = { ...base, itemId: "i_00000000000000a4", formatId: "writing-guided-mini-paragraph", skillChannel: "writing", responseType: "short-writing", prompt: "Write", rubric: ["Used from.", "Capital letters."] };
const unitRow = {
  unitCode: "ENG-T01-C01-U01", archetypes: [{ archetypeKey: "c01", name: "From and nationality" }], selectableChannels: ["reading", "writing"],
  combinedReadingWriting: true, activeSessions: { reading: null, writing: null },
};
const summaryOf = (channel: string, answered: number, total: number) => ({
  skillChannel: channel, totalItems: total, answeredItems: answered, correctCount: channel === "reading" ? answered : 0,
  incorrectCount: 0, selfCheckedCount: channel === "writing" ? answered : 0, done: answered >= total,
});
const result = (sessionId: string, item: { itemId: string; skillChannel: string }, next: unknown, answered: number, total: number, replay = false) => ({
  sessionId, itemId: item.itemId, attemptId: "a_1111111111111111", outcome: item.skillChannel === "writing" ? "self_checked" : "correct", trapTag: null,
  reveal: { answerText: "A one", exampleAnswer: "Example text." }, explanation: "Because.", feedback: null, idempotentReplay: replay,
  done: next === null, cursor: answered, totalItems: total, nextItem: next, sessionSummary: summaryOf(item.skillChannel, answered, total),
});

let dom: JSDOM;
const originalFetch = globalThis.fetch;
beforeEach(() => {
  dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost/english/practice", pretendToBeVisual: true });
  const { window } = dom;
  Object.assign(globalThis, { window, self: window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "KeyboardEvent", "HTMLTextAreaElement", "HTMLInputElement", "HTMLSelectElement"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: window[key] });
  }
});
afterEach(() => { globalThis.fetch = originalFetch; });

async function mount(timeoutMs = 12_000) {
  const { createRoot } = await import("react-dom/client");
  const { PracticeSessionClient } = await import("../src/components/english/PracticeSessionClient");
  const el = dom.window.document.getElementById("root")!;
  const root = createRoot(el);
  await act(async () => root.render(<PracticeSessionClient timeoutMs={timeoutMs} />));
  const button = (name: string) => Array.from(el.querySelectorAll("button")).find((node) => node.textContent === name);
  const click = async (name: string) => {
    const node = button(name);
    assert.ok(node, `Missing button: ${name}`);
    await act(async () => node.click());
  };
  const radio = async (label: string) => {
    const node = Array.from(el.querySelectorAll("label")).find((l) => l.textContent?.trim() === label)?.querySelector("input");
    assert.ok(node, `Missing option: ${label}`);
    await act(async () => node.click());
  };
  const type = async (node: HTMLElement, value: string) => {
    const proto = node instanceof dom.window.HTMLTextAreaElement ? dom.window.HTMLTextAreaElement.prototype : dom.window.HTMLInputElement.prototype;
    await act(async () => {
      Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(node, value);
      node.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    });
  };
  const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 60)); });
  return { el, root, button, click, radio, type, flush };
}

type Call = { method: string; body: Record<string, unknown> | null };
function install(handler: (body: Record<string, unknown> | null, signal: AbortSignal | null | undefined, calls: Call[]) => Promise<Response> | Response) {
  const calls: Call[] = [];
  globalThis.fetch = (async (input: unknown, init?: RequestInit) => {
    assert.equal(input, "/api/english/practice");
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
    calls.push({ method: init?.method ?? "GET", body });
    return handler(body, init?.signal, calls);
  }) as typeof fetch;
  return calls;
}
const never = (signal: AbortSignal | null | undefined) => new Promise<Response>((_, reject) => signal?.addEventListener("abort", () => reject(new Error("aborted"))));

it("guided writing: the typed text never leaves the page, and each format is answered with the right shape", async () => {
  const items = [gap, order, edit, guided];
  const calls = install((body) => {
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start") return Response.json({ sessionId: SESSION_W, skillChannel: "writing", totalItems: 4, cursor: 0, done: false, resumed: false, item: gap });
    const at = items.findIndex((item) => item.itemId === body.itemId);
    const next = items[at + 1] ?? null;
    return Response.json(result(SESSION_W, items[at], next, at + 1, 4));
  });
  const ui = await mount();
  await ui.flush();
  await ui.radio("Writing");
  await ui.click("Start");
  await ui.flush();
  await ui.type(ui.el.querySelector("#typed-answer")!, "from");
  await ui.click("Check answer");
  await ui.click("Next question");
  for (const word of ["from", "Brazil.", "I'm"]) await ui.click(word);
  await ui.click("Check answer");
  await ui.click("Next question");
  await ui.type(ui.el.querySelector("#typed-answer")!, "I'm an engineer.");
  await ui.click("Check answer");
  await ui.click("Next question");
  assert.ok(ui.el.querySelector("textarea"), "guided card has a textarea");
  await ui.type(ui.el.querySelector("textarea")!, TYPED);
  await act(async () => (ui.el.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')[0]).click());
  await ui.click("Done checking");
  const answers = calls.filter((call) => call.body?.cmd === "answer").map((call) => call.body!);
  assert.deepEqual(answers.map((a) => a.answer ?? a.checks), ["from", [0, 1, 2], "I'm an engineer.", [true, false]]);
  assert.deepEqual(Object.keys(answers[3]).sort(), ["checks", "cmd", "itemId", "sessionId"]);
  for (const call of calls) {
    assert.ok(!JSON.stringify(call).includes(TYPED), "learner text left the browser");
    assert.ok(!("today" in (call.body ?? {})) && !("fresh" in (call.body ?? {})), "today or fresh was sent");
  }
  assert.ok(ui.el.textContent?.includes(TYPED), "the learner can compare their text with the example");
  assert.equal(dom.window.localStorage.length, 0);
  assert.equal(dom.window.sessionStorage.length, 0);
  assert.equal(dom.window.location.href, "http://localhost/english/practice");
  await ui.click("See results");
  assert.ok(!ui.el.textContent?.includes(TYPED), "the draft clears when the learner moves on");
  assert.match(ui.el.textContent ?? "", /4 of 4 answered/);
  assert.equal(ui.el.querySelector("textarea"), null);
});

it("late commit: the lost answer is retried with the same body and counted once; restart stays off meanwhile", async () => {
  const items = [mc(1), mc(2)];
  let committed = 0;
  const calls = install((body, signal) => {
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start") return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: 2, cursor: 0, done: false, resumed: false, item: items[0] });
    const first = committed === 0;
    committed = 1; // the engine records the answer even though this reply arrives too late
    if (first) return never(signal);
    return Response.json(result(SESSION_R, items[0], items[1], 1, 2, true));
  });
  const ui = await mount(40);
  await ui.flush();
  await ui.click("Start");
  await ui.flush();
  await ui.radio("A one");
  await ui.click("Check answer");
  assert.equal(ui.button("Change practice")?.disabled, true, "no restart while the answer is in flight");
  await ui.flush();
  assert.match(ui.el.textContent ?? "", /could not confirm that answer/);
  assert.equal(ui.button("Change practice")?.disabled, true, "no restart while the answer is unsettled");
  await ui.click("Try again");
  await ui.flush();
  const answers = calls.filter((call) => call.body?.cmd === "answer").map((call) => call.body);
  assert.equal(answers.length, 2);
  assert.deepEqual(answers[1], answers[0], "the retry sends the very same answer");
  assert.match(ui.el.textContent ?? "", /Correct/);
  assert.equal(ui.button("Change practice")?.disabled, false);
  await ui.click("Next question");
  assert.match(ui.el.textContent ?? "", /question 2 of 2/);
  assert.equal(calls.filter((call) => call.body?.cmd === "answer").length, 2, "no extra answer was sent");
});

it("unknown_session on the retry shows a calm message and the saved counts, and does not loop", async () => {
  const calls = install((body, signal) => {
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start") return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: 2, cursor: 0, done: false, resumed: false, item: mc(1) });
    if (body.cmd === "summary") return Response.json({ byAxis: { "grammar:reading": { gradedCorrect: 1, gradedTotal: 1, selfChecked: 0 }, "grammar:writing": { gradedCorrect: 0, gradedTotal: 0, selfChecked: 2 } } });
    return calls.filter((call) => call.body?.cmd === "answer").length === 1 ? never(signal) : Response.json({ error: "unknown_session" }, { status: 404 });
  });
  const ui = await mount(40);
  await ui.flush();
  await ui.click("Start");
  await ui.flush();
  await ui.radio("B two");
  await ui.click("Check answer");
  await ui.flush();
  await ui.click("Try again");
  await ui.flush();
  await ui.flush();
  assert.match(ui.el.textContent ?? "", /no longer open/);
  assert.match(ui.el.textContent ?? "", /1 of 1 correct/);
  assert.match(ui.el.textContent ?? "", /2 checked by you/);
  assert.equal(ui.button("Try again"), undefined);
  await ui.flush();
  assert.equal(calls.filter((call) => call.body?.cmd === "answer").length, 2, "no automatic third attempt");
  assert.equal(calls.filter((call) => call.body?.cmd === "summary").length, 1);
  assert.ok(ui.button("Choose another practice") && !ui.button("Choose another practice")!.disabled);
});

it("combined practice scores reading and writing on separate axes", async () => {
  const calls = install((body) => {
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start_combined") return Response.json({ unitCode: "ENG-T01-C01-U01", order: ["reading", "writing"], sessions: {
      reading: { sessionId: SESSION_R, skillChannel: "reading", totalItems: 1, cursor: 0, done: false, resumed: false, item: mc(1) },
      writing: { sessionId: SESSION_W, skillChannel: "writing", totalItems: 1, cursor: 0, done: false, resumed: false, item: gap },
    } });
    if (body.cmd === "item") return Response.json({ sessionId: SESSION_W, totalItems: 1, cursor: 0, done: false, item: gap });
    if (body.cmd === "combined_summary") return Response.json({ unitCode: "ENG-T01-C01-U01", reading: summaryOf("reading", 1, 1), writing: summaryOf("writing", 1, 1) });
    return Response.json(result(body.sessionId as string, body.sessionId === SESSION_R ? mc(1) : gap, null, 1, 1));
  });
  const ui = await mount();
  await ui.flush();
  await ui.radio("Reading → Writing");
  await ui.click("Start");
  await ui.flush();
  await ui.radio("A one");
  await ui.click("Check answer");
  assert.ok(ui.button("Continue to writing"));
  await ui.click("Continue to writing");
  assert.match(ui.el.textContent ?? "", /Writing: question 1 of 1/);
  await ui.type(ui.el.querySelector("#typed-answer")!, "from");
  await ui.click("Check answer");
  await ui.click("See results");
  const sections = Array.from(ui.el.querySelectorAll("section")).map((s) => s.getAttribute("aria-label"));
  assert.deepEqual(sections, ["Reading", "Writing"]);
  assert.doesNotMatch(ui.el.textContent ?? "", /2 of 2/);
  assert.equal(calls.filter((call) => call.body?.cmd === "combined_summary").length, 1);
});

it("shows error and empty states for the unit list", async () => {
  install(() => Response.json({ error: "unavailable" }, { status: 503 }));
  const failed = await mount();
  await failed.flush();
  assert.match(failed.el.textContent ?? "", /Could not load practice units/);
  assert.ok(failed.button("Retry"));
  install(() => Response.json({ units: [] }));
  await failed.click("Retry");
  await failed.flush();
  assert.match(failed.el.textContent ?? "", /No practice units are available yet/);
});

it("reading formats send a matching bijection and form fields in the served order", async () => {
  const matching = { ...base, itemId: "i_00000000000000b1", formatId: "grammar-question-reply-match", skillChannel: "reading", responseType: "matching", prompt: "Match",
    left: ["Q one", "Q two"], right: ["Reply B", "Reply A"] };
  const form = { ...base, itemId: "i_00000000000000b2", formatId: "writing-transfer-record-to-form", skillChannel: "reading", responseType: "structured-fields", prompt: "Copy",
    sourceText: "Record text", fields: [{ key: "firstName", label: "First name" }, { key: "code", label: "Code" }] };
  const items = [matching, form];
  const calls = install((body) => {
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start") return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: 2, cursor: 0, done: false, resumed: false, item: matching });
    const at = items.findIndex((item) => item.itemId === body.itemId);
    return Response.json(result(SESSION_R, items[at], items[at + 1] ?? null, at + 1, 2));
  });
  const ui = await mount();
  await ui.flush();
  await ui.click("Start");
  await ui.flush();
  assert.equal(ui.button("Check answer")?.disabled, true);
  const selects = Array.from(ui.el.querySelectorAll("select"));
  await act(async () => { selects[0].value = "1"; selects[0].dispatchEvent(new dom.window.Event("change", { bubbles: true })); });
  await act(async () => { selects[1].value = "0"; selects[1].dispatchEvent(new dom.window.Event("change", { bubbles: true })); });
  await ui.click("Check answer");
  await ui.click("Next question");
  await ui.type(ui.el.querySelector("#field-firstName")!, "Nadia");
  await ui.type(ui.el.querySelector("#field-code")!, "SC-308");
  await ui.click("Check answer");
  const answers = calls.filter((call) => call.body?.cmd === "answer").map((call) => call.body!.answer);
  assert.deepEqual(answers, [[1, 0], { firstName: "Nadia", code: "SC-308" }]);
});
