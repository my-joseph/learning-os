import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";

// A fake word engine behind fetch. Synthetic words only. The server rules are tested in englishWordsApi.test.ts;
// these tests cover what the page does with them: flow, requeue, caps, keyboard, labels and what it sends.
const w = (c: string) => `w_${c.repeat(16)}`;
const i = (c: string) => `i_${c.repeat(16)}`;
const CARD = { word: "zorbant", sentence: "The big dog had a zorbant day.", useFor: "a thing for a quiet town", meaningTh: "ภาษาไทย", metIn: "a made-up film", originalLine: "a made-up line", };
const CHOICE = { wordId: w("1"), itemId: i("1"), promptId: `p_${"1".repeat(16)}`, stage: 2, type: "pick_situation", kind: "grasp", prompt: "Which situation fits the word “glimbar”?", frame: null, options: ["a tool for a garden", "a place to wait", "very cold air"], hasHint: true, evidence: true, quality: "template-unproven" };
const TYPED = { ...CHOICE, wordId: w("2"), itemId: i("2"), stage: 3, type: "cloze_sentence", kind: "recall", prompt: "Type the missing word (adjective): The big dog had a _____ day.", options: null };

interface Call { method: string; url: string; body?: Record<string, any> }

function plan(over: Record<string, unknown> = {}) {
  return { state: "ok", today: "2030-01-01", caps: { maxDueItems: 12, maxNewPerDay: 2, newToday: 0, minutes: 10 }, due: [], new: [], speed: null, nothing: false, ...over };
}

async function mount(handler: (call: Call) => unknown) {
  const { window } = new JSDOM("<div id='root'></div>", { url: "http://localhost/", pretendToBeVisual: true });
  const globals = ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "MutationObserver", "KeyboardEvent", "HTMLInputElement"] as const;
  Object.assign(globalThis, { window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of globals) Object.defineProperty(globalThis, key, { configurable: true, value: (window as any)[key] });
  Object.defineProperty(globalThis, "getComputedStyle", { configurable: true, value: window.getComputedStyle.bind(window) });
  const calls: Call[] = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: any, init?: any) => {
    const call: Call = { method: init?.method ?? "GET", url: String(input), body: init?.body ? JSON.parse(String(init.body)) : undefined };
    calls.push(call);
    const out = call.body?.action === "start" ? (handler(call) ?? { remainingMs: 600_000 }) : handler(call);
    if (out && typeof out === "object" && "__status" in out) {
      const { __status, ...rest } = out as { __status: number } & Record<string, unknown>;
      return new Response(JSON.stringify(rest), { status: __status });
    }
    return out === undefined ? new Response("{}", { status: 500 }) : new Response(JSON.stringify(out), { status: 200 });
  }) as typeof fetch;
  const { createRoot } = await import("react-dom/client");
  const { WordSessionClient } = await import("../src/components/english/WordSessionClient");
  const { ReviewGateProvider, useReviewGate } = await import("../src/components/english/ReviewGate");
  const GateProbe = () => <i data-gate={String(useReviewGate().questionOpen)} />;
  const el = window.document.getElementById("root")!;
  const root = createRoot(el);
  await act(async () => { root.render(<ReviewGateProvider><GateProbe /><WordSessionClient /></ReviewGateProvider>); });
  const settle = async () => { await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); }); };
  await settle();
  const button = (label: RegExp | string) => Array.from(el.querySelectorAll<HTMLButtonElement>("button")).find((b) => (typeof label === "string" ? b.textContent === label : label.test(b.textContent ?? "")));
  const click = async (label: RegExp | string) => { const b = button(label); assert.ok(b, `missing button ${label}`); await act(async () => { b.click(); }); await settle(); };
  const type = async (text: string, selector = 'input[type="text"], input:not([type])') => {
    const input = el.querySelector<HTMLInputElement>(selector)!;
    assert.ok(input, "missing input");
    await act(async () => {
      Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set?.call(input, text);
      input.dispatchEvent(new window.Event("input", { bubbles: true }));
    });
  };
  const pick = async (label: string) => { const radio = el.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!; assert.ok(radio); await act(async () => { radio.click(); }); };
  const cleanup = async () => { await act(async () => { root.unmount(); }); globalThis.fetch = originalFetch; window.close(); };
  return { el, calls, button, click, type, pick, settle, cleanup, window };
}

const base = (call: Call, extra: Record<string, unknown> = {}) => {
  if (call.method === "GET" && call.url.includes("view=summary")) return { state: "ok", today: "2030-01-01", inBank: 8, started: 2, notStarted: 6, byStage: { "1": 2, "2": 0, "3": 0, "4": 0, "5": 0 }, stageNames: { "1": "meet", "2": "grasp", "3": "recall", "4": "use", "5": "fluent" }, fluent: 0, usableNotMeasured: 0, slipping: 1, exhausted: 1, missing: 0, needsItems: true, ...extra };
  return undefined;
};

describe("My words page", () => {
  it("tells the side panel to close What I get wrong while a question is open, and opens it after the answer", async () => {
    const t = await mount((call) => {
      const summary = base(call);
      if (summary) return summary;
      if (call.method === "GET") return plan({ due: [{ wordId: w("1"), itemId: i("1") }] });
      const b = call.body!;
      if (b.action === "item") return { item: { ...CHOICE, wordId: b.wordId }, card: null };
      if (b.action === "answer") return { result: "correct", note: "exact", recorded: "recorded", stageBefore: 1, stageAfter: 2, stageChanged: true };
      return undefined;
    });
    try {
      const open = () => t.el.querySelector("[data-gate]")?.getAttribute("data-gate");
      assert.equal(open(), "false", "nothing is open on the home view");
      await t.click("Start session");
      assert.equal(open(), "true", "a question is open");
      await t.pick("a tool for a garden");
      await t.click("Check");
      assert.equal(open(), "false", "answered: the list may open");
    } finally { await t.cleanup(); }
  });

  it("runs due recall, requeues a wrong answer and meets a new word, sending only what the server needs", async () => {
    const t = await mount((call) => {
      const summary = base(call);
      if (summary) return summary;
      if (call.method === "GET") return plan({ due: [{ wordId: w("1"), itemId: i("1") }], new: [{ wordId: w("a") }] });
      const b = call.body!;
      if (b.action === "item") return b.stage === 1 ? { item: { ...CHOICE, wordId: b.wordId, stage: 1, type: "meet_display", kind: "meet", options: null }, card: CARD } : { item: CHOICE };
      if (b.action === "answer") return b.answer === "a tool for a garden" ? { result: "correct", note: "exact", recorded: "recorded", stageBefore: 1, stageAfter: 1, stageName: "meet", due: null } : { result: "wrong", note: "wrong", recorded: "recorded", stageBefore: 1, stageAfter: 1, stageName: "meet", due: null, expected: "a tool for a garden" };
      if (b.action === "meet") return { status: "recorded" };
      return undefined;
    });
    try {
      assert.match(t.el.textContent ?? "", /1\s*word to recall/);
      assert.match(t.el.textContent ?? "", /1\s*new word \(up to 2 a day; 0 met today\)/);
      await t.click("Start session");
      assert.equal(t.calls.filter((c) => c.body?.action === "item").length, 1, "one item is fetched at a time");
      assert.match(t.el.querySelector('[data-testid="prompt"]')?.textContent ?? "", /Which situation fits/);
      const submit = () => t.el.querySelector<HTMLButtonElement>('button[type="submit"]')!;
      assert.equal(submit().disabled, true, "needs an answer first");
      await t.pick("a place to wait");
      await t.click("Check");
      const status = t.el.querySelector('[role="status"]')!;
      assert.match(status.textContent ?? "", /^Not this time\./, "status has a text label, not only a colour");
      assert.match(status.textContent ?? "", /The answer is “a tool for a garden”\. It will come back later in this session\./);
      assert.ok(status.querySelector("svg"), "status has an icon");
      const answerCall = t.calls.find((c) => c.body?.action === "answer")!;
      assert.deepEqual(Object.keys(answerCall.body!).sort(), ["action", "answer", "attemptKey", "device", "firstTry", "idle", "itemId", "latencyMs", "mode", "session", "tabSwitch", "wordId"]);
      assert.equal(answerCall.body!.mode, "due");
      assert.equal(answerCall.body!.latencyMs, null, "a choice item has no first-keystroke latency");
      assert.match(String(answerCall.body!.device), /^d_[0-9a-f]{16}$/);
      assert.match(String(answerCall.body!.session), /^[A-Za-z0-9_-]{8,64}$/);
      await t.click("Continue");
      assert.equal(t.el.querySelector('[data-testid="meet-word"]')?.textContent, "zorbant", "the new word follows the due block");
      assert.match(t.el.textContent ?? "", /Shown on this computer only\./);
      await t.click("I have seen it");
      assert.equal(t.calls.filter((c) => c.body?.action === "meet").length, 1);
      assert.match(t.el.querySelector('[data-testid="prompt"]')?.textContent ?? "", /Which situation fits/, "the missed item comes back");
      const fetches = t.calls.filter((c) => c.body?.action === "item" && c.body.itemId === i("1"));
      assert.equal(fetches.length, 2, "the retest asks for the same item again");
      await t.pick("a tool for a garden");
      await t.click("Check");
      assert.match(t.el.querySelector('[role="status"]')?.textContent ?? "", /Correct\./);
      const retest = t.calls.filter((c) => c.body?.action === "answer").at(-1)!.body!;
      assert.equal(retest.firstTry, false);
      await t.click("Continue");
      assert.match(t.el.textContent ?? "", /This session/);
      assert.match(t.el.textContent ?? "", /2 answered · 1 correct · 0 spelling slips · 0 other words that work · 1 to see again · 1 new words met/);
      assert.match(t.el.textContent ?? "", /out of fresh items[\s\S]*1/i);
      assert.match(t.el.textContent ?? "", /AI-written items or your own usage checks/);
      const sentences = t.el.querySelector<HTMLAnchorElement>('a[href="/english/sentences?from=words"]')!;
      assert.ok(sentences);
      sentences.addEventListener("click", (event) => event.preventDefault());
      await act(async () => sentences.click());
      const { readSentenceHandoff } = await import("../src/lib/english/sentenceHandoff");
      assert.equal(readSentenceHandoff()?.wordDue, 2);
      assert.equal(readSentenceHandoff()?.session, answerCall.body!.session);
    } finally { await t.cleanup(); }
  });

  it("shows the almost-there message for a spelling slip, keeps the input, and retries without penalty", async () => {
    const t = await mount((call) => {
      const summary = base(call);
      if (summary) return summary;
      if (call.method === "GET") return plan({ due: [{ wordId: w("2"), itemId: i("2") }] });
      const b = call.body!;
      if (b.action === "item") return { item: TYPED };
      if (b.action === "answer") {
        if (b.mode === "due") return { result: "spelling_slip", note: "slip", recorded: "recorded", stageBefore: 2, stageAfter: 2, stageName: "grasp", due: null };
        return { result: "correct", note: "exact", recorded: "not_recorded", stageBefore: 2, stageAfter: 2, stageName: "grasp", due: null };
      }
      return undefined;
    });
    try {
      await t.click("Start session");
      await t.type("zorbanx");
      await t.click("Check");
      assert.match(t.el.querySelector('[role="status"]')?.textContent ?? "", /^Almost: check the spelling\./);
      const input = t.el.querySelector<HTMLInputElement>("input")!;
      assert.equal(input.value, "zorbanx", "the learner can fix the typo");
      assert.equal(t.button("Continue"), undefined, "no way to skip the retry by accident, no penalty");
      await t.type("zorbant");
      await t.click("Check again");
      const bodies = t.calls.filter((c) => c.body?.action === "answer").map((c) => c.body!);
      assert.deepEqual(bodies.map((b) => b.mode), ["due", "retry"]);
      assert.equal(bodies[1].firstTry, false);
      assert.match(t.el.querySelector('[role="status"]')?.textContent ?? "", /Correct\./);
      assert.equal(typeof bodies[0].latencyMs, "number", "a typed item sends its first-keystroke latency");
    } finally { await t.cleanup(); }
  });

  it("shows a valid alternative as neutral and names the word to practise", async () => {
    const t = await mount((call) => {
      const summary = base(call);
      if (summary) return summary;
      if (call.method === "GET") return plan({ due: [{ wordId: w("2"), itemId: i("2") }] });
      if (call.body!.action === "item") return { item: TYPED };
      return { result: "valid_alternative", note: "alternative", recorded: "recorded", stageBefore: 2, stageAfter: 2, stageName: "grasp", due: null, expected: "zorbant" };
    });
    try {
      await t.click("Start session");
      await t.type("gleeb");
      await t.click("Check");
      assert.match(t.el.querySelector('[role="status"]')?.textContent ?? "", /^That works too\. The word to practise is “zorbant”\./);
      await t.click("Continue");
      assert.match(t.el.textContent ?? "", /1 answered · 0 correct · 0 spelling slips · 1 other words that work · 0 to see again/);
    } finally { await t.cleanup(); }
  });

  it("works from the keyboard: number keys pick an option and Enter submits", async () => {
    const t = await mount((call) => {
      const summary = base(call);
      if (summary) return summary;
      if (call.method === "GET") return plan({ due: [{ wordId: w("1"), itemId: i("1") }] });
      if (call.body!.action === "item") return { item: CHOICE };
      return { result: "correct", note: "exact", recorded: "recorded", stageBefore: 1, stageAfter: 1, stageName: "meet", due: null };
    });
    try {
      await t.click("Start session");
      const radio = t.el.querySelector<HTMLInputElement>('input[type="radio"]')!;
      await act(async () => { radio.dispatchEvent(new t.window.KeyboardEvent("keydown", { key: "3", bubbles: true })); });
      assert.equal(t.el.querySelector<HTMLInputElement>('input[aria-label="very cold air"]')!.checked, true);
      assert.ok(t.el.querySelector("legend"), "the question is the group's label");
      assert.ok(t.el.querySelector('[role="radiogroup"]'));
      await act(async () => { t.el.querySelector("form")!.dispatchEvent(new t.window.Event("submit", { bubbles: true, cancelable: true })); });
      await t.settle();
      assert.equal(t.calls.find((c) => c.body?.action === "answer")!.body!.answer, "very cold air");
    } finally { await t.cleanup(); }
  });

  it("offers the Thai hint only on request and leaves the help flag to the server", async () => {
    const t = await mount((call) => {
      const summary = base(call);
      if (summary) return summary;
      if (call.method === "GET") return plan({ due: [{ wordId: w("1"), itemId: i("1") }] });
      const b = call.body!;
      if (b.action === "item") return { item: CHOICE };
      if (b.action === "hint") return { hint: "คำใบ้" };
      return { result: "correct", note: "exact", recorded: "recorded", stageBefore: 1, stageAfter: 1, stageName: "meet", due: null };
    });
    try {
      await t.click("Start session");
      assert.doesNotMatch(t.el.textContent ?? "", /คำใบ้/);
      await t.click(/Show Thai hint/);
      assert.match(t.el.textContent ?? "", /Thai hint \(counts as help\): คำใบ้/);
      await t.pick("very cold air");
      await t.click("Check");
      const hintCall = t.calls.find((c) => c.body?.action === "hint")!.body!;
      assert.match(String(hintCall.session), /^[A-Za-z0-9_-]{8,64}$/, "the server tracks the hint per session and item");
      const answerBody = t.calls.find((c) => c.body?.action === "answer")!.body!;
      assert.equal(answerBody.session, hintCall.session);
      assert.ok(!("help" in answerBody), "help is decided by the server, never sent by the client");
    } finally { await t.cleanup(); }
  });

  it("shows the empty states: no word list, an empty list, and nothing due", async () => {
    for (const [state, text] of [["no_bank", /No words yet/], ["empty_bank", /Your word list is empty/]] as const) {
      const t = await mount((call) => (call.method === "GET" ? plan({ state }) : undefined));
      try { assert.match(t.el.textContent ?? "", text); assert.equal(t.button("Start session"), undefined); } finally { await t.cleanup(); }
    }
    const onlyDrafts = await mount((call) => (call.method === "GET" ? plan({ state: "empty_bank", onlyDrafts: true }) : undefined));
    try {
      const text = onlyDrafts.el.textContent ?? "";
      assert.match(text, /Your words are drafts\. Finish them in Notion \(Drafts view\)/);
      assert.doesNotMatch(text, /import your existing vocabulary|vocab_bank sync/);
    } finally { await onlyDrafts.cleanup(); }
    const t = await mount((call) => base(call) ?? (call.method === "GET" ? plan({ nothing: true, outOfItems: 2 }) : undefined));
    try {
      assert.match(t.el.textContent ?? "", /Nothing is due right now, and some words are out of fresh items\./);
      assert.equal(t.button("Start session"), undefined);
      await t.click("See my progress");
      assert.match(t.el.textContent ?? "", /My words by stage/);
    } finally { await t.cleanup(); }
  });

  it("shows words per stage, fluent count, slipping and out-of-items, and lists words only on request", async () => {
    const t = await mount((call) => {
      const summary = base(call);
      if (summary) return summary;
      if (call.method === "GET") return plan({ nothing: true });
      if (call.body!.action === "words") return { words: [{ wordId: w("9"), word: "okdrun" }] };
      return undefined;
    });
    try {
      await t.click("See my progress");
      const text = t.el.textContent ?? "";
      assert.match(text, /1 · meet2/);
      assert.match(text, /Not met yet6/);
      assert.match(text, /Fluent: 0/);
      assert.match(text, /Slipping: 1 word missed recently or dropped a stage/);
      assert.match(text, /Out of fresh items: 1 \(1 used up, 0 with no item yet\)/);
      assert.doesNotMatch(text, /okdrun/);
      assert.ok(t.el.querySelector("table caption"), "the stage table has a caption");
      await t.click("Show: Slipping words");
      assert.match(t.el.textContent ?? "", /Slipping words[\s\S]*okdrun/);
    } finally { await t.cleanup(); }
  });

  it("runs calibration then an optional speed round that never shows a failure", async () => {
    const t = await mount((call) => {
      const summary = base(call);
      if (summary) return summary;
      if (call.method === "GET") return plan({ speed: { eligible: 1, ready: [{ wordId: w("2"), itemId: i("2") }], calibrationTrials: 0, calibrationNeeded: 3 } });
      const b = call.body!;
      if (b.action === "item") return { item: TYPED };
      if (b.action === "calibrate") return { trials: 1, ready: false };
      if (b.action === "answer") return { result: "wrong", note: "wrong", recorded: "recorded", stageBefore: 4, stageAfter: 4, stageName: "use", due: null, expected: "zorbant" };
      return undefined;
    });
    try {
      assert.match(t.el.textContent ?? "", /optional speed round for 1 word/);
      await t.click("Start session");
      assert.match(t.el.textContent ?? "", /Set your typing baseline/);
      for (const word of ["window", "garden", "market"]) {
        assert.match(t.el.textContent ?? "", new RegExp(word));
        await t.type(word);
        await t.click("Next");
      }
      const trials = t.calls.filter((c) => c.body?.action === "calibrate").map((c) => c.body!);
      assert.equal(trials.length, 3);
      assert.ok(trials.every((b) => Number.isInteger(b.latencyMs) && b.latencyMs > 0 && /^d_[0-9a-f]{16}$/.test(b.device)));
      assert.match(t.el.textContent ?? "", /Speed round · step 1 of 1/);
      assert.deepEqual(t.calls.filter((c) => c.body?.action === "item").at(-1)?.body, {
        action: "item", wordId: w("2"), itemId: i("2"), mode: "speed",
      });
      await t.type("nope");
      await t.click("Check");
      const status = t.el.querySelector('[role="status"]')!.textContent ?? "";
      assert.match(status, /^Next time\./);
      assert.doesNotMatch(status, /wrong|fail|incorrect/i);
      assert.equal(t.calls.filter((c) => c.body?.action === "answer").at(-1)!.body!.mode, "speed");
      await t.click("Continue");
      assert.match(t.el.textContent ?? "", /This session/);
    } finally { await t.cleanup(); }
  });

  it("does not show an answer key or other words in anything it renders before an answer", async () => {
    const t = await mount((call) => {
      if (call.method === "GET") return plan({ due: [{ wordId: w("2"), itemId: i("2") }] });
      if (call.body!.action === "item") return { item: TYPED };
      return undefined;
    });
    try {
      await t.click("Start session");
      const html = t.el.innerHTML;
      for (const word of ["glimbar", "okdrun", "venzilo", "tramby"]) assert.ok(!html.includes(word));
      assert.ok(!html.includes("zorbant"), "the target word is not on the screen");
    } finally { await t.cleanup(); }
  });

  it("offers a retry when the plan cannot load", async () => {
    let fail = true;
    const t = await mount((call) => (call.method === "GET" && fail ? undefined : call.method === "GET" ? plan({ nothing: true }) : undefined));
    try {
      assert.match(t.el.textContent ?? "", /Could not load your words/);
      fail = false;
      await t.click("Retry");
      assert.match(t.el.textContent ?? "", /Nothing is due right now/);
    } finally { await t.cleanup(); }
  });

  it("stops with Time box reached when start returns time_box", async () => {
    const t = await mount((call) => {
      const summary = base(call);
      if (summary) return summary;
      if (call.method === "GET") return plan({ due: [{ wordId: w("1"), itemId: i("1") }] });
      if (call.body?.action === "start") return { __status: 409, error: "time_box" };
      return undefined;
    });
    try {
      await t.click("Start session");
      assert.match(t.el.textContent ?? "", /Time box reached/);
    } finally { await t.cleanup(); }
  });
});
