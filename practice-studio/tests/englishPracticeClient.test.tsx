import assert from "node:assert/strict";
import { afterEach, beforeEach, it } from "node:test";
import { JSDOM } from "jsdom";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import React, { act } from "react";
import { delayRoute } from "./helpers/lateCommit";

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
const unmounts: Array<() => void> = [];
const originalFetch = globalThis.fetch;
beforeEach(() => {
  dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost/english/practice", pretendToBeVisual: true });
  const { window } = dom;
  Object.assign(globalThis, { window, self: window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "KeyboardEvent", "HTMLTextAreaElement", "HTMLInputElement", "HTMLSelectElement"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: window[key] });
  }
});
afterEach(async () => {
  await act(async () => { unmounts.splice(0).forEach((unmount) => unmount()); });
  globalThis.fetch = originalFetch;
  dom.window.close();
});

type Target = { unit?: string; channel?: "reading" | "writing" | "mixed"; review?: "reading" | "writing" };
const READING: Target = { unit: "ENG-T01-C01-U01", channel: "reading" };

/** The page opens straight on the unit and skill from the URL: there is no unit list and no skill choice to click. */
async function mount(timeoutMs = 12_000, target: Target = READING, syncTimeoutMs?: number) {
  const { createRoot } = await import("react-dom/client");
  const { AppRouterContext } = await import("next/dist/shared/lib/app-router-context.shared-runtime");
  const { PracticeSessionClient } = await import("../src/components/english/PracticeSessionClient");
  const { ReviewGateProvider, useReviewGate } = await import("../src/components/english/ReviewGate");
  const { TooltipProvider } = await import("../src/components/ui/shadcn/Tooltip");
  const el = dom.window.document.createElement("div");
  dom.window.document.body.append(el);
  const root = createRoot(el);
  unmounts.push(() => root.unmount());
  const replaced: string[] = [];
  const router = { push: () => {}, replace: (h: string) => { replaced.push(h); }, back: () => {}, forward: () => {}, refresh: () => {}, prefetch: () => {} };
  let gate: ReturnType<typeof useReviewGate> | undefined;
  const GateProbe = () => { gate = useReviewGate(); return null; };
  await act(async () => root.render(<AppRouterContext.Provider value={router as never}>
    <TooltipProvider><ReviewGateProvider>
      <GateProbe />
      <PracticeSessionClient timeoutMs={timeoutMs} syncTimeoutMs={syncTimeoutMs} unit={target.unit} channel={target.channel} review={target.review} />
    </ReviewGateProvider></TooltipProvider>
  </AppRouterContext.Provider>));
  const button = (name: string) => Array.from(el.querySelectorAll("button")).find((node) => node.textContent === name);
  const click = async (name: string) => {
    const node = button(name);
    assert.ok(node, `Missing button: ${name}`);
    await act(async () => node.click());
  };
  const radio = async (label: string) => {
    const node = Array.from(el.querySelectorAll<HTMLButtonElement>('button[role="radio"]'))
      .find((option) => option.querySelector(".text-left")?.textContent?.trim() === label);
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
  return { el, root, button, click, radio, type, flush, replaced, gate: () => gate! };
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
  const ui = await mount(12_000, { unit: "ENG-T01-C01-U01", channel: "writing" });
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

it("keeps Notion sync explicit and treats a dry-run response as synced", async () => {
  let syncCalls = 0;
  globalThis.fetch = (async (input: unknown, init?: RequestInit) => {
    assert.ok(input === "/api/english/practice" || input === "/api/english/sync-notion");
    if (input === "/api/english/sync-notion") {
      syncCalls += 1;
      return Response.json({ ok: true, dryRun: true, totalCount: 1, createdCount: 0, updatedCount: 0, skippedCount: 0, failedCount: 0 });
    }
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : null;
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start") return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: 1, cursor: 0, done: false, resumed: false, item: mc(1) });
    return Response.json(result(SESSION_R, mc(1), null, 1, 1));
  }) as typeof fetch;
  const ui = await mount(12_000);
  await ui.flush();
  await ui.radio("A one");
  await ui.click("Check answer");
  await ui.click("See results");
  assert.equal(syncCalls, 0, "summary loading must not sync implicitly");
  await ui.click("Sync to Notion");
  await ui.flush();
  assert.equal(syncCalls, 1);
  assert.match(ui.el.textContent ?? "", /Synced to Notion/);
});

it("late commit: the lost answer is retried with the same body and counted once; restart stays off meanwhile", async () => {
  const items = [mc(1), mc(2)];
  const progress = items.map((item) => ({ itemId: item.itemId, answered: false }));
  const committed = new Set<string>();
  const answerRoute: typeof fetch = async (_input, init) => {
    const body = JSON.parse(String(init?.body)) as { itemId: string };
    const replay = committed.has(body.itemId);
    committed.add(body.itemId);
    return Response.json(result(SESSION_R, items[0], items[1], committed.size, items.length, replay));
  };
  const held = delayRoute(answerRoute);
  const calls = install((body, signal) => {
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start") return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: items.length, cursor: 0, done: false, resumed: false, item: items[0], progress });
    const init = { body: JSON.stringify(body) };
    if (committed.size === 0) return Promise.race([held.fetch("/api/english/practice", init), never(signal)]);
    return answerRoute("/api/english/practice", init);
  });
  const ui = await mount(40);
  await ui.flush();
  await ui.radio("A one");
  await ui.click("Check answer");
  assert.equal(ui.button("Next")?.disabled, true, "an answer in flight keeps navigation closed");
  await held.deliver();
  assert.equal(ui.button("Change practice"), undefined, "the page has no practice picker to restart from");
  await ui.flush();
  assert.match(ui.el.textContent ?? "", /could not confirm that answer/);
  await ui.click("Try again");
  await ui.flush();
  const answers = calls.filter((call) => call.body?.cmd === "answer").map((call) => call.body);
  assert.equal(answers.length, 2);
  assert.deepEqual(answers[1], answers[0], "the retry sends the very same answer");
  assert.equal(committed.size, 1);
  assert.match(ui.el.textContent ?? "", /Correct/);
  await ui.click("Next question");
  assert.match(ui.el.textContent ?? "", /Question 2 of 2/);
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
  assert.ok(ui.button("Practise this again") && !ui.button("Practise this again")!.disabled);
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
  const ui = await mount(12_000, { unit: "ENG-T01-C01-U01", channel: "mixed" });
  await ui.flush();
  await ui.click("Next");
  assert.equal(heading(ui), "Question 2 of 2", "Writing opens before Reading is answered");
  await ui.type(ui.el.querySelector("#typed-answer")!, "from");
  await ui.click("Previous");
  await ui.radio("A one");
  await ui.click("Check answer");
  assert.ok(ui.button("Continue to writing"));
  await ui.click("Continue to writing");
  assert.match(ui.el.textContent ?? "", /Question 2 of 2/);
  assert.equal(ui.el.querySelector<HTMLInputElement>("#typed-answer")?.value, "from");
  await ui.click("Check answer");
  await ui.click("See results");
  const sections = Array.from(ui.el.querySelectorAll("section")).map((s) => s.getAttribute("aria-label"));
  assert.deepEqual(sections, ["Reading", "Writing"]);
  assert.doesNotMatch(ui.el.textContent ?? "", /2 of 2/);
  assert.equal(calls.filter((call) => call.body?.cmd === "combined_summary").length, 1);
});

it("shows error and empty states for the unit list", async () => {
  install(() => Response.json({ error: "unavailable" }, { status: 503 }));
  const failed = await mount(12_000, {});
  await failed.flush();
  assert.match(failed.el.textContent ?? "", /Could not load practice/);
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

const units = (...rows: Array<{ unitCode: string; selectableChannels: string[]; combinedReadingWriting: boolean }>) =>
  rows.map((row) => ({ ...unitRow, ...row, activeSessions: {} }));
const BOTH = { selectableChannels: ["reading", "writing"], combinedReadingWriting: true };

it("opens the questions of the picked unit and skill directly: no unit list, no skill choice, only the matching start call", async () => {
  const calls = install((body) => {
    if (!body) return Response.json({ units: [unitRow, { ...unitRow, unitCode: "ENG-T01-C02-U01" }] });
    if (body?.cmd === "start") return Response.json({ sessionId: SESSION_W, skillChannel: "writing", totalItems: 1, cursor: 0, done: false, resumed: false, item: gap });
    return Response.json({});
  });
  const ui = await mount(12_000, { unit: "ENG-T01-C02-U01", channel: "writing" });
  await ui.flush();
  assert.deepEqual(calls.map((call) => call.body), [null, { cmd: "start", unitCode: "ENG-T01-C02-U01", skillChannel: "writing" }], "availability check, then one start call");
  assert.equal(ui.el.querySelectorAll('input[type="radio"][name="unit"], input[name="channel"]').length, 0, "no unit or skill radios");
  assert.equal(ui.button("Start"), undefined);
  assert.ok(ui.el.querySelector("#typed-answer"), "the first question is on screen");
  assert.deepEqual(ui.replaced, []);
});

it("Mixed starts the combined Reading then Writing session", async () => {
  const calls = install((body) => !body ? Response.json({ units: [unitRow] }) : body?.cmd === "start_combined"
    ? Response.json({ sessions: {
      reading: { sessionId: SESSION_R, skillChannel: "reading", totalItems: 1, cursor: 0, done: false, resumed: false, item: mc(1) },
      writing: { sessionId: SESSION_W, skillChannel: "writing", totalItems: 1, cursor: 0, done: false, resumed: false, item: gap },
    } })
    : Response.json({}));
  const ui = await mount(12_000, { unit: "ENG-T01-C01-U01", channel: "mixed" });
  await ui.flush();
  assert.deepEqual(calls.map((call) => call.body), [null, { cmd: "start_combined", unitCode: "ENG-T01-C01-U01" }]);
});

it("with no usable target it moves to the last practised unit and skill, else the first one with items", async () => {
  const list = units({ unitCode: "ENG-T01-C01-U04", ...BOTH }, { unitCode: "ENG-T01-C01-U01", selectableChannels: ["writing"], combinedReadingWriting: false });
  install((body) => (!body ? Response.json({ units: list }) : Response.json({})));
  dom.window.localStorage.clear();
  let ui = await mount(12_000, {});
  await ui.flush();
  assert.deepEqual(ui.replaced, ["/english/practice?unit=ENG-T01-C01-U01&channel=writing"], "first unit (code order) with a skill that has items");

  dom.window.localStorage.setItem("practice-studio:english-last-practice", "ENG-T01-C01-U04|mixed");
  ui = await mount(12_000, {});
  await ui.flush();
  assert.deepEqual(ui.replaced, ["/english/practice?unit=ENG-T01-C01-U04&channel=mixed"], "the last practised target");

  dom.window.localStorage.setItem("practice-studio:english-last-practice", "ENG-T01-C01-U01|mixed");
  ui = await mount(12_000, {});
  await ui.flush();
  assert.deepEqual(ui.replaced, ["/english/practice?unit=ENG-T01-C01-U01&channel=writing"], "a last target that has no items any more is skipped");
});

it("a well-formed unit and skill that is greyed or unknown is never started: it moves to an available one, with no dead retry", async () => {
  const list = units({ unitCode: "ENG-T01-C01-U01", ...BOTH }, { unitCode: "ENG-T01-C01-U04", selectableChannels: ["writing"], combinedReadingWriting: false });
  for (const bad of [
    { unit: "ENG-T01-C01-U03", channel: "reading" as const },
    { unit: "ENG-T09-C09-U09", channel: "mixed" as const },
    { unit: "ENG-T01-C01-U04", channel: "reading" as const },
  ]) {
    dom.window.localStorage.clear();
    const calls = install((body) => (!body ? Response.json({ units: list }) : Response.json({})));
    const ui = await mount(12_000, bad);
    await ui.flush();
    assert.deepEqual(calls.filter((c) => c.body).length, 0, "no start call for a target that cannot start");
    assert.deepEqual(ui.replaced, ["/english/practice?unit=ENG-T01-C01-U01&channel=reading"], JSON.stringify(bad));
    assert.equal(ui.button("Try again"), undefined, "no retry that can never succeed");
  }
  // nothing available at all: a calm message, no redirect
  install((body) => (!body ? Response.json({ units: [] }) : Response.json({})));
  const ui = await mount(12_000, { unit: "ENG-T01-C01-U03", channel: "reading" });
  await ui.flush();
  assert.deepEqual(ui.replaced, []);
  assert.match(ui.el.textContent ?? "", /No practice units are available yet/);
  assert.equal(ui.button("Try again"), undefined);
});

// ---- Question numbers and Previous / Next -------------------------------------------------------------------------

const keys = async (ui: Awaited<ReturnType<typeof mount>>, key: string, target?: Element) => {
  await act(async () => { (target ?? dom.window.document.body).dispatchEvent(new dom.window.KeyboardEvent("keydown", { key, bubbles: true, cancelable: true })); });
};
const heading = (ui: Awaited<ReturnType<typeof mount>>) => ui.el.querySelector("h1")?.textContent ?? "";

/** A session that, like the server, answers only the question it is serving: anything else is stale_item. */
function sequentialSession(items: Array<{ itemId: string; skillChannel: string }>) {
  const state = { at: 0, stale: 0 };
  const calls = install((body) => {
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start") return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: items.length, cursor: 0, done: false, resumed: false, item: items[0] });
    if (body.cmd === "answer") {
      if (body.itemId !== items[state.at].itemId) { state.stale += 1; return Response.json({ error: "stale_item" }, { status: 409 }); }
      const out = result(SESSION_R, items[state.at], items[state.at + 1] ?? null, state.at + 1, items.length);
      state.at += 1;
      return Response.json(out);
    }
    return Response.json({});
  });
  return { calls, state };
}

/** A session that serves any question in any order and lists its ids: free navigation. `items` stay hidden until asked for. */
function freeSession(items: Array<{ itemId: string; skillChannel: string }>, answeredFirst: string[] = [], startCommand = "start") {
  const answered = new Set<string>(answeredFirst);
  const firstOpen = () => items.findIndex((item) => !answered.has(item.itemId));
  const state = { stale: 0 };
  const calls = install((body) => {
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === startCommand) {
      const cursor = firstOpen();
      return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: items.length, cursor: cursor < 0 ? items.length : cursor, done: cursor < 0,
        resumed: answered.size > 0, item: cursor < 0 ? null : items[cursor], progress: items.map((item) => ({ itemId: item.itemId, answered: answered.has(item.itemId) })) });
    }
    if (body.cmd === "item") {
      const at = items.findIndex((item) => item.itemId === body.itemId);
      if (body.itemId !== undefined && at < 0) { state.stale += 1; return Response.json({ error: "stale_item" }, { status: 409 }); }
      return Response.json({ sessionId: SESSION_R, totalItems: items.length, cursor: firstOpen(), done: firstOpen() < 0, item: items[at < 0 ? firstOpen() : at],
        progress: items.map((item) => ({ itemId: item.itemId, answered: answered.has(item.itemId) })) });
    }
    if (body.cmd === "answer") {
      const at = items.findIndex((item) => item.itemId === body.itemId);
      answered.add(items[at].itemId);
      const cursor = firstOpen();
      return Response.json({
        ...result(SESSION_R, items[at], cursor < 0 ? null : items[cursor], answered.size, items.length),
        cursor: cursor < 0 ? items.length : cursor,
      });
    }
    return Response.json({});
  });
  return { calls, state, answered };
}

it("Previous and Next cross unanswered questions, and answered questions can be re-read", async () => {
  const items = [mc(1), mc(2), mc(3), mc(4)];
  const { calls, state } = freeSession(items);
  const ui = await mount();
  await ui.flush();
  assert.equal(heading(ui), "Question 1 of 4");
  const nav = ui.el.querySelector('nav[aria-label="Question navigation"]')!;
  assert.deepEqual(Array.from(nav.querySelectorAll("button"), (button) => button.textContent), ["Previous", "Next"]);
  assert.equal(ui.button("Previous")?.disabled, true, "nothing before question 1");
  assert.equal(ui.button("Next")?.disabled, false);
  assert.doesNotMatch(ui.el.textContent ?? "", /unanswered|Pick 2|Pick 3|Pick 4/);
  assert.doesNotMatch(ui.el.textContent ?? "", /Example text|Because\./, "nothing is revealed before an answer");

  // jump to question 3 without answering 1: its text is fetched by item id and it can be answered
  await ui.click("Next");
  await ui.click("Next");
  await ui.flush();
  assert.equal(heading(ui), "Question 3 of 4");
  assert.match(ui.el.textContent ?? "", /Pick 3/);
  assert.deepEqual(calls.filter((c) => c.body?.cmd === "item").map((c) => c.body), [
    { cmd: "item", sessionId: SESSION_R, itemId: mc(2).itemId },
    { cmd: "item", sessionId: SESSION_R, itemId: mc(3).itemId },
  ]);
  const choices = ui.el.querySelector('[role="radiogroup"][aria-label="Select an option"]')!;
  assert.match(choices.querySelector('button[role="radio"]')?.textContent ?? "", /^A/);
  await ui.radio("B two");
  await ui.click("Check answer");
  assert.equal(calls.filter((c) => c.body?.cmd === "answer").map((c) => c.body!.itemId).join(), mc(3).itemId, "answered out of order");
  assert.match(ui.el.textContent ?? "", /Correct/);
  assert.equal(ui.button("Next question") !== undefined, true);
  await ui.click("Next question");
  assert.equal(heading(ui), "Question 4 of 4", "Next opens the next unanswered question after this one");
  await ui.click("Previous");
  assert.equal(heading(ui), "Question 3 of 4", "Previous goes to the answered question 3, read-only");
  assert.match(ui.el.textContent ?? "", /Because\./, "the answered question shows its feedback");
  assert.equal(Array.from(ui.el.querySelectorAll("button")).filter((b) => b.textContent === "Check answer" && !b.closest("[hidden]")).length, 0, "no answer button on a read-only question");
  await keys(ui, "ArrowLeft");
  assert.equal(heading(ui), "Question 2 of 4", "the keys move freely too");
  await keys(ui, "ArrowRight");
  await keys(ui, "ArrowRight");
  assert.equal(heading(ui), "Question 4 of 4");
  await keys(ui, "ArrowRight");
  assert.equal(heading(ui), "Question 4 of 4", "the last question stops the right key");

  // answer 4 and 1 and 2: the summary comes when the last one is answered
  await ui.radio("A one");
  await ui.click("Check answer");
  assert.equal(ui.button("Next question") !== undefined, true, "questions 1 and 2 are still open");
  await ui.click("Next question");
  assert.equal(heading(ui), "Question 1 of 4", "after the last one it comes back to the first unanswered");
  await ui.radio("A one");
  await ui.click("Check answer");
  await ui.click("Next");
  await ui.radio("A one");
  await ui.click("Check answer");
  assert.equal(state.stale, 0);
  assert.ok(ui.button("See results"), "all answered: the summary is next");
  assert.doesNotMatch(ui.el.textContent ?? "", /unanswered/);
  await ui.click("See results");
  assert.match(ui.el.textContent ?? "", /4 of 4 answered/);
  assert.equal(ui.el.querySelector('nav[aria-label="Question navigation"]'), null);
});

it("a half-made answer of every form is kept for its question when the learner jumps away and back, and never sent", async () => {
  const typed = { ...gap, skillChannel: "reading", itemId: "i_00000000000000c1" };
  const fields = { ...base, itemId: "i_00000000000000c2", formatId: "writing-transfer-record-to-form", skillChannel: "reading", responseType: "structured-fields", prompt: "Copy",
    sourceText: "Record text", fields: [{ key: "firstName", label: "First name" }, { key: "code", label: "Code" }] };
  const matching = { ...base, itemId: "i_00000000000000c3", formatId: "grammar-question-reply-match", skillChannel: "reading", responseType: "matching", prompt: "Match",
    left: ["Q one", "Q two"], right: ["Reply B", "Reply A"] };
  const ordering = { ...order, skillChannel: "reading", itemId: "i_00000000000000c4" };
  const items = [typed, mc(2), fields, matching, ordering];
  const { calls } = freeSession(items);
  const ui = await mount();
  await ui.flush();
  const open = async (n: number) => {
    const current = Number(heading(ui).match(/^Question (\d+)/)?.[1]);
    for (let step = 0; step < Math.abs(current - n); step += 1) {
      await ui.click(current < n ? "Next" : "Previous");
    }
    assert.equal(heading(ui), `Question ${n} of ${items.length}`);
  };
  const typedBox = () => ui.el.querySelector("#typed-answer") as HTMLInputElement;
  const labelled = (id: string) => ui.el.querySelector(`#${id}`) as HTMLInputElement;

  await ui.type(typedBox(), "fro");                      // Q1 typed
  await open(2); assert.equal(heading(ui), "Question 2 of 5");
  await ui.radio("B two");                                // Q2 choice
  await open(3);
  await ui.type(labelled("field-firstName"), "Mei");      // Q3 fields (one of two filled)
  await open(4);
  await act(async () => { const sel = labelled("match-1") as unknown as HTMLSelectElement; sel.value = "0"; sel.dispatchEvent(new dom.window.Event("change", { bubbles: true })); });
  await open(5);
  await ui.click("Brazil.");                              // Q5 ordering: one word placed
  await open(1);

  assert.equal(typedBox().value, "fro", "typed text is back");
  await open(2);
  assert.match(ui.el.querySelector('[role="radio"][aria-checked="true"]')?.textContent ?? "", /B two$/, "the choice is back");
  await open(3);
  assert.equal(labelled("field-firstName").value, "Mei", "field values are back");
  assert.equal(labelled("field-code").value, "");
  await open(4);
  assert.equal((labelled("match-1") as unknown as HTMLSelectElement).value, "0", "the match pick is back");
  assert.equal((labelled("match-0") as unknown as HTMLSelectElement).value, "");
  await open(5);
  assert.match(ui.el.querySelector('ol[aria-label="Your sentence"]')?.textContent ?? "", /Brazil\./, "the placed word is back");
  assert.equal(calls.filter((c) => c.body?.cmd === "answer").length, 0, "nothing was sent while moving around");

  // answering sends only the answer; the other half-made drafts never go to the server
  await open(1);
  await ui.click("Check answer");
  const sent = calls.filter((c) => c.body?.cmd === "answer");
  assert.deepEqual(sent.map((c) => c.body), [{ cmd: "answer", sessionId: SESSION_R, itemId: typed.itemId, answer: "fro" }]);
  assert.equal(calls.some((c) => c.body?.cmd !== "answer" && /Mei|Brazil|fro/.test(JSON.stringify(c.body))), false, "drafts stay on the page");
});

it("after a reload the answered questions stay answered and the first unanswered one opens", async () => {
  const items = [mc(1), mc(2), mc(3)];
  freeSession(items, [mc(1).itemId, mc(3).itemId]);
  const ui = await mount();
  await ui.flush();
  assert.equal(heading(ui), "Question 2 of 3");
  assert.equal(ui.button("Previous")?.disabled, true, "earlier answered ones are stepped over");
  assert.equal(ui.button("Next")?.disabled, true);
  await ui.radio("A one");
  await ui.click("Check answer");
  assert.ok(ui.button("See results"));
});

it("an engine that serves one question at a time enables Next when the next item arrives", async () => {
  const items = [mc(1), mc(2), mc(3)];
  const { calls, state } = sequentialSession(items);
  const ui = await mount();
  await ui.flush();
  assert.equal(ui.button("Next")?.disabled, true);
  await ui.radio("A one");
  await ui.click("Check answer");
  await ui.click("Next question");
  assert.equal(heading(ui), "Question 2 of 3");
  await ui.click("Previous");
  assert.equal(heading(ui), "Question 1 of 3");
  assert.match(ui.el.textContent ?? "", /Because\./);
  await ui.click("Next");
  await ui.radio("B two");
  await ui.click("Check answer");
  assert.equal(state.stale, 0);
  assert.equal(calls.filter((c) => c.body?.cmd === "answer").length, 2);
});

it("arrow keys never move the page while typing in a field", async () => {
  const items = [mc(1), gap];
  sequentialSession(items);
  const ui = await mount();
  await ui.flush();
  await ui.radio("A one");
  await ui.click("Check answer");
  await ui.click("Next question");
  assert.equal(heading(ui), "Question 2 of 2");
  const input = ui.el.querySelector("#typed-answer") as HTMLElement;
  assert.ok(input, "a text field is on screen");
  await ui.type(input, "from");
  await keys(ui, "ArrowLeft", input);
  assert.equal(heading(ui), "Question 2 of 2", "the left key stays in the text field");
  assert.equal((input as HTMLInputElement).value, "from", "the typed text is kept");
  await keys(ui, "ArrowLeft", dom.window.document.body);
  assert.equal(heading(ui), "Question 1 of 2", "the same key outside a field moves");
  // a modifier chord is never taken
  await act(async () => { dom.window.document.body.dispatchEvent(new dom.window.KeyboardEvent("keydown", { key: "ArrowRight", altKey: true, bubbles: true, cancelable: true })); });
  assert.equal(heading(ui), "Question 1 of 2");
  await keys(ui, "ArrowRight");
  assert.equal(heading(ui), "Question 2 of 2");
  assert.equal((ui.el.querySelector("#typed-answer") as HTMLInputElement).value, "from", "a half-typed answer survives a visit to question 1");
});

it("review practice uses the shared timer and free-order footer and gates the mistake list", async () => {
  const items = [mc(1), mc(2)];
  const { calls } = freeSession(items, [], "review_practice");
  const ui = await mount(12_000, { review: "reading" });
  await ui.flush();
  assert.deepEqual(calls.map((call) => call.body), [{ cmd: "review_practice", skillChannel: "reading" }], "no unit list, no unit start");
  assert.equal(heading(ui), "Question 1 of 2");
  assert.ok(ui.el.querySelector('button[aria-label="Pause timer"]'));
  assert.ok(!ui.el.querySelector('button[aria-label^="Question "]'));
  assert.equal(ui.gate().questionOpen, true);
  await ui.click("Next");
  assert.equal(heading(ui), "Question 2 of 2");
  assert.equal(ui.gate().questionOpen, true);
  assert.deepEqual(calls[1].body, { cmd: "item", sessionId: SESSION_R, itemId: items[1].itemId });
  await ui.radio("A one");
  await ui.click("Check answer");
  await ui.flush();
  assert.deepEqual(calls[2].body, { cmd: "answer", sessionId: SESSION_R, itemId: items[1].itemId, answer: 0 });
  assert.equal(ui.gate().questionOpen, false);
  assert.equal(ui.gate().refreshKey, 1);
  await ui.click("Next question");
  assert.equal(heading(ui), "Question 1 of 2");
  assert.equal(ui.gate().questionOpen, true);
  assert.equal(calls.filter((call) => call.body?.cmd === "start").length, 0);
});

it("review practice with nothing to review shows a calm message and no retry button", async () => {
  install((body) => (body?.cmd === "review_practice" ? Response.json({ error: "nothing_to_review" }, { status: 409 }) : Response.json({})));
  const ui = await mount(12_000, { review: "writing" });
  await ui.flush();
  assert.match(ui.el.textContent ?? "", /Nothing to review right now/);
  assert.equal(ui.button("Try again"), undefined);
});

it("the display clock keeps per-question and total time, pauses, and does not send timing", async ({ mock }) => {
  let now = Date.now();
  mock.method(Date, "now", () => now);
  const typed = { ...gap, skillChannel: "reading" };
  const { calls } = freeSession([mc(1), typed]);
  const ui = await mount();
  await ui.flush();
  const total = () => ui.el.querySelector('[aria-label^="Total "]')?.getAttribute("aria-label");
  const questionClock = () => ui.el.querySelector('[aria-label^="Total "]')?.parentElement?.textContent;
  const pause = () => ui.el.querySelector<HTMLButtonElement>('button[aria-label="Pause timer"]');
  const resume = () => ui.el.querySelector<HTMLButtonElement>('button[aria-label="Resume timer"]');

  now += 2_000;
  await act(async () => pause()!.click());
  assert.equal(total(), "Total 00:02");
  assert.match(questionClock() ?? "", /Paused00:02/);
  now += 5_000;
  await ui.click("Next");
  assert.equal(heading(ui), "Question 2 of 2");
  assert.equal(total(), "Total 00:02");
  assert.match(questionClock() ?? "", /Paused00:00/);
  const input = ui.el.querySelector("#typed-answer")!;
  await keys(ui, "p", input);
  assert.ok(resume(), "typing p in the answer leaves the timer paused");
  await keys(ui, "p");
  assert.ok(pause(), "the Math shortcut resumes the timer");
  now += 3_000;
  await ui.click("Previous");
  assert.equal(total(), "Total 00:05");
  assert.match(questionClock() ?? "", /00:02$/);
  await ui.click("Next");
  assert.match(questionClock() ?? "", /00:03$/);

  await ui.type(ui.el.querySelector("#typed-answer") as HTMLInputElement, "test");
  await ui.click("Check answer");
  assert.equal(total(), "Total 00:05");
  assert.deepEqual(calls.find((c) => c.body?.cmd === "answer")?.body,
    { cmd: "answer", sessionId: SESSION_R, itemId: typed.itemId, answer: "test" });
  assert.equal(dom.window.sessionStorage.length, 0);
  assert.equal(dom.window.localStorage.length, 0);
});

it("with the real engine's replies, Next opens unanswered questions using their opaque IDs", async () => {
  const previous = { root: process.env.LEARNINGOS_ROOT, progress: process.env.PROGRESS_DIR };
  process.env.LEARNINGOS_ROOT = path.resolve(process.cwd(), "..");
  process.env.PROGRESS_DIR = mkdtempSync(path.join(tmpdir(), "practice-client-engine-"));
  try {
    const root = process.env.LEARNINGOS_ROOT!;
    const python = existsSync(path.join(root, ".venv/bin/python")) ? path.join(root, ".venv/bin/python") : "python3";
    /** The real engine, one JSON request in and one reply out (what the bridge does), so a renamed field in its replies shows up here. */
    const runPracticeBridge = async (body: unknown) => {
      try {
        const out = execFileSync(python, ["-m", "english_engine.unified_session"], {
          cwd: root, input: JSON.stringify(body), encoding: "utf8", env: { ...process.env, PYTHONPATH: root },
        });
        return { ok: true as const, data: JSON.parse(out) as unknown, code: "" };
      } catch (error) {
        const out = String((error as { stdout?: string }).stdout ?? "");
        return { ok: false as const, data: null, code: (JSON.parse(out || "{}") as { error?: string }).error ?? "internal" };
      }
    };
    const { cleanProgress } = await import("../src/lib/english/practiceProgress");
    let total = 0;
    let ids: string[] = [];
    const calls = install(async (body) => {
      if (!body) return Response.json({ units: [unitRow] });
      const reply = await runPracticeBridge(body);
      if (!reply.ok) return Response.json({ error: reply.code }, { status: 409 });
      const data = cleanProgress(reply.data);
      if (body.cmd === "start") {
        const start = data as { totalItems: number; progress: Array<{ itemId: string }> };
        total = start.totalItems;
        ids = start.progress.map((row) => row.itemId);
      }
      return Response.json(data);
    });
    const ui = await mount(30_000);
    await ui.flush();
    assert.equal(ids.length, total);
    assert.equal(heading(ui), `Question 1 of ${total}`);
    for (let n = 2; n <= total; n += 1) {
      await ui.click("Next");
      assert.equal(heading(ui), `Question ${n} of ${total}`);
    }
    const opened = calls.filter((c) => c.body?.cmd === "item");
    assert.deepEqual(opened.map((c) => c.body?.itemId), ids.slice(1));
    assert.ok(!calls.some((c) => c.body?.cmd === "answer"));
  } finally {
    rmSync(process.env.PROGRESS_DIR!, { recursive: true, force: true });
    for (const [key, value] of [["LEARNINGOS_ROOT", previous.root], ["PROGRESS_DIR", previous.progress]] as const) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
  }
});

it("ResultAxes combines vocab/formChecked/selfChecked counts and renders empty fallback", async () => {
  for (const scenario of [
    {
      byAxis: {
        "grammar:reading": { gradedCorrect: 2, gradedTotal: 3, selfChecked: 0, formChecked: 0, formPassed: 0 },
        "vocabulary:reading": { gradedCorrect: 1, gradedTotal: 1, selfChecked: 0, formChecked: 0, formPassed: 0 },
        "vocabulary:writing": { gradedCorrect: 0, gradedTotal: 0, selfChecked: 2, formChecked: 1, formPassed: 1 },
      },
      readingText: /3 of 4 correct/,
      writingText: /2 checked by you.*1 form checked/,
    },
    {
      byAxis: {
        "grammar:reading": { gradedCorrect: 1, gradedTotal: 1, selfChecked: 0, formChecked: 0, formPassed: 0 },
      },
      readingText: /1 of 1 correct/,
      writingText: /Nothing saved yet\./,
    },
  ]) {
    const calls = install((body, signal) => {
      if (!body) return Response.json({ units: [unitRow] });
      if (body.cmd === "start") return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: 2, cursor: 0, done: false, resumed: false, item: mc(1) });
      if (body.cmd === "summary") return Response.json({ byAxis: scenario.byAxis });
      return calls.filter((call) => call.body?.cmd === "answer").length === 1 ? never(signal) : Response.json({ error: "unknown_session" }, { status: 404 });
    });
    const ui = await mount(40);
    await ui.flush();
    await ui.radio("A one");
    await ui.click("Check answer");
    await ui.flush();
    await ui.click("Try again");
    await ui.flush();
    await ui.flush();
    const readingSection = ui.el.querySelector('section[aria-label="Reading so far"]')?.textContent ?? "";
    const writingSection = ui.el.querySelector('section[aria-label="Writing so far"]')?.textContent ?? "";
    assert.match(readingSection, scenario.readingText);
    assert.match(writingSection, scenario.writingText);
  }
});

it("review channel Notion sync sends opt-in { unitCode: review, skillChannel }", async () => {
  const syncBodies: Array<Record<string, unknown>> = [];
  globalThis.fetch = (async (input: unknown, init?: RequestInit) => {
    assert.ok(input === "/api/english/practice" || input === "/api/english/sync-notion");
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
    if (input === "/api/english/sync-notion") {
      syncBodies.push(body!);
      return Response.json({ ok: true, dryRun: false, totalCount: 1, createdCount: 1, updatedCount: 0, skippedCount: 0, failedCount: 0 });
    }
    if (body?.cmd === "review_practice") {
      return Response.json({ sessionId: SESSION_W, skillChannel: "writing", totalItems: 1, cursor: 0, done: false, resumed: false, item: gap });
    }
    return Response.json(result(SESSION_W, gap, null, 1, 1));
  }) as typeof fetch;

  const ui = await mount(12_000, { review: "writing" });
  await ui.flush();
  await ui.type(ui.el.querySelector("#typed-answer")!, "from");
  await ui.click("Check answer");
  await ui.click("See results");
  assert.equal(syncBodies.length, 0);
  await ui.click("Sync to Notion");
  await ui.flush();
  assert.deepEqual(syncBodies, [{ unitCode: "review", skillChannel: "writing" }]);
  assert.match(ui.el.textContent ?? "", /Synced to Notion/);
});

it("combined sync handles partial failure and retries only the failed channel", async () => {
  const syncChannels: string[] = [];
  let writingAttempt = 0;
  globalThis.fetch = (async (input: unknown, init?: RequestInit) => {
    assert.ok(input === "/api/english/practice" || input === "/api/english/sync-notion");
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
    if (input === "/api/english/sync-notion") {
      const ch = String(body?.skillChannel);
      syncChannels.push(ch);
      if (ch === "reading") {
        return Response.json({ ok: true, dryRun: false, totalCount: 1, createdCount: 1, updatedCount: 0, skippedCount: 0, failedCount: 0 });
      }
      writingAttempt += 1;
      if (writingAttempt === 1) {
        return Response.json({ ok: false, error: "sync_failed" }, { status: 502 });
      }
      return Response.json({ ok: true, dryRun: false, totalCount: 1, createdCount: 1, updatedCount: 0, skippedCount: 0, failedCount: 0 });
    }
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start_combined") {
      return Response.json({
        unitCode: "ENG-T01-C01-U01",
        order: ["reading", "writing"],
        sessions: {
          reading: { sessionId: SESSION_R, skillChannel: "reading", totalItems: 1, cursor: 0, done: false, resumed: false, item: mc(1) },
          writing: { sessionId: SESSION_W, skillChannel: "writing", totalItems: 1, cursor: 0, done: false, resumed: false, item: gap },
        },
      });
    }
    if (body.cmd === "combined_summary") return Response.json({ unitCode: "ENG-T01-C01-U01", reading: summaryOf("reading", 1, 1), writing: summaryOf("writing", 1, 1) });
    return Response.json(result(body.sessionId as string, body.sessionId === SESSION_R ? mc(1) : gap, null, 1, 1));
  }) as typeof fetch;

  const ui = await mount(12_000, { unit: "ENG-T01-C01-U01", channel: "mixed" });
  await ui.flush();
  await ui.radio("A one");
  await ui.click("Check answer");
  await ui.click("Continue to writing");
  await ui.type(ui.el.querySelector("#typed-answer")!, "from");
  await ui.click("Check answer");
  await ui.click("See results");

  await ui.click("Sync to Notion");
  await ui.flush();
  assert.deepEqual(syncChannels, ["reading", "writing"]);
  assert.equal(ui.button("Synced to Notion"), undefined);
  assert.ok(ui.button("Retry failed sync"));
  assert.match(ui.el.textContent ?? "", /Reading: Synced Reading/);
  assert.match(ui.el.textContent ?? "", /Writing: Retry Writing/);

  await ui.click("Retry failed sync");
  await ui.flush();
  assert.deepEqual(syncChannels, ["reading", "writing", "writing"]);
  assert.equal(ui.button("Synced to Notion")?.disabled, true);
  assert.match(ui.el.textContent ?? "", /Reading: Synced Reading/);
  assert.match(ui.el.textContent ?? "", /Writing: Synced Writing/);
});

it("late commit: timed-out Notion sync stays retryable after delayed server commit and round restart drops stale sync reply", async () => {
  // 1. Timed-out sync while server commits late -> Retry sync succeeds.
  let syncAttempt = 0;
  const syncCommits: number[] = [];
  const delayedTimeout = delayRoute(async () => {
    syncCommits.push(1);
    return Response.json({ ok: true, dryRun: false, totalCount: 1, createdCount: 1, updatedCount: 0, skippedCount: 0, failedCount: 0 });
  });
  globalThis.fetch = (async (input: unknown, init?: RequestInit) => {
    if (input === "/api/english/sync-notion") {
      syncAttempt += 1;
      if (syncAttempt === 1) {
        return Promise.race([delayedTimeout.fetch("/api/english/sync-notion", init), never(init?.signal)]);
      }
      return Response.json({ ok: true, dryRun: false, totalCount: 1, createdCount: 1, updatedCount: 0, skippedCount: 0, failedCount: 0 });
    }
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start") return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: 1, cursor: 0, done: false, resumed: false, item: mc(1) });
    return Response.json(result(SESSION_R, mc(1), null, 1, 1));
  }) as typeof fetch;

  const ui1 = await mount(12_000, READING, 40);
  await ui1.flush();
  await ui1.radio("A one");
  await ui1.click("Check answer");
  await ui1.click("See results");
  await ui1.click("Sync to Notion");
  await delayedTimeout.deliver();
  assert.equal(syncCommits.length, 1);
  await ui1.flush();
  assert.ok(ui1.button("Retry sync"));
  assert.match(ui1.el.textContent ?? "", /Could not sync to Notion\. Try again\./);
  await ui1.click("Retry sync");
  await ui1.flush();
  assert.match(ui1.el.textContent ?? "", /Synced to Notion/);

  // 2. Round restart ("Practise this again") while sync is still in flight ignores stale sync completion.
  let staleCalls = 0;
  const heldStale = delayRoute(async () =>
    Response.json({ ok: true, dryRun: false, totalCount: 1, createdCount: 1, updatedCount: 0, skippedCount: 0, failedCount: 0 })
  );
  globalThis.fetch = (async (input: unknown, init?: RequestInit) => {
    if (input === "/api/english/sync-notion") {
      staleCalls += 1;
      if (staleCalls === 1) {
        return Promise.race([heldStale.fetch("/api/english/sync-notion", init), never(init?.signal)]);
      }
      return Response.json({ ok: true, dryRun: false, totalCount: 1, createdCount: 1, updatedCount: 0, skippedCount: 0, failedCount: 0 });
    }
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null;
    if (!body) return Response.json({ units: [unitRow] });
    if (body.cmd === "start") return Response.json({ sessionId: SESSION_R, skillChannel: "reading", totalItems: 1, cursor: 0, done: false, resumed: false, item: mc(1) });
    return Response.json(result(SESSION_R, mc(1), null, 1, 1));
  }) as typeof fetch;

  const ui2 = await mount(12_000, READING, 5_000);
  await ui2.flush();
  await ui2.radio("A one");
  await ui2.click("Check answer");
  await ui2.click("See results");
  await ui2.click("Sync to Notion");
  await ui2.click("Practise this again");
  await heldStale.deliver();
  await ui2.flush();
  assert.equal(heading(ui2), "Question 1 of 1");
  assert.equal(ui2.button("Synced to Notion"), undefined);
  await ui2.radio("A one");
  await ui2.click("Check answer");
  await ui2.click("See results");
  assert.ok(ui2.button("Sync to Notion"));
  await ui2.click("Sync to Notion");
  await ui2.flush();
  assert.equal(staleCalls, 2);
  assert.match(ui2.el.textContent ?? "", /Synced to Notion/);
});
