import assert from "node:assert/strict";
import { it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";

it("orders chunks with keyboard movement, checks writing privately, and shows end-of-round confirmations", async () => {
  const { window } = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost/english/sentences?from=words", pretendToBeVisual: true });
  Object.assign(globalThis, { window, self: window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "KeyboardEvent", "HTMLTextAreaElement"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: window[key] });
  }
  const originalFetch = globalThis.fetch;
  const calls: Array<Record<string, unknown>> = [];
  const handoff = { session: "synthetic-shared-round", startedAt: Date.now() - 1_000, wordDue: 3 };
  const { saveSentenceHandoff } = await import("../src/lib/english/sentenceHandoff");
  saveSentenceHandoff(handoff);
  const caps = { minutes: 10, maxOrder: 5, maxWriting: 2, maxConfirm: 5, minWords: 4, maxWords: 20, maxWritingChars: 400 };
  const sentence = "I carried a basket.";
  const nextSentence = "We opened the small bottle.";
  const chunks = ["basket", "I", "a", "carried"];
  const draft = "The baskets near the door were empty.";
  const order = { kind: "order", itemId: "i_1111111111111111", chunks };
  let nextCount = 0;
  globalThis.fetch = async (input, init) => {
    assert.equal(input, "/api/english/sentences");
    if (!init?.body) return Response.json({ caps });
    const body = JSON.parse(String(init.body));
    calls.push(body);
    switch (body.action) {
      case "start": return Response.json(order);
      case "confirm": return Response.json({ kind: "confirmed" });
      case "next": {
        nextCount += 1;
        if (nextCount === 1) return Response.json({ kind: "write", itemId: "i_2222222222222222", word: "basket", scene: "" });
        if (nextCount === 2) return Response.json({ kind: "confirm", itemId: "i_3333333333333333", sentence: nextSentence });
        return Response.json({ kind: "done", reason: "finished" });
      }
      case "order": return Response.json({ kind: "ordered", matched: false, sentence });
      case "write": return Response.json({
        kind: "written", checks: { containsWord: true, wordCount: true, english: true, ownSentence: true },
      });
      default: throw new Error("Unexpected request");
    }
  };
  const { createRoot } = await import("react-dom/client");
  const { SentenceSessionClient } = await import("../src/components/english/SentenceSessionClient");
  const { ReviewGateProvider, useReviewGate } = await import("../src/components/english/ReviewGate");
  const GateProbe = () => <i data-gate={String(useReviewGate().questionOpen)} />;
  const el = window.document.getElementById("root")!;
  const root = createRoot(el);
  const button = (name: string) => Array.from(el.querySelectorAll("button")).find((node) => node.textContent === name);
  const click = async (name: string) => {
    const node = button(name);
    assert.ok(node, `Missing button: ${name}`);
    await act(async () => node.click());
  };
  try {
    await act(async () => root.render(<ReviewGateProvider><GateProbe /><SentenceSessionClient fromWords /></ReviewGateProvider>));
    const gateOpen = () => el.querySelector("[data-gate]")?.getAttribute("data-gate");
    assert.equal(gateOpen(), "false", "nothing is open before the round starts");
    await click("Continue session");
    assert.equal(gateOpen(), "true", "an open question closes What I get wrong in the side panel");
    assert.deepEqual(calls[0], { action: "start", session: handoff.session });
    assert.equal(button("Check order")?.disabled, true);
    await click("basket");
    await click("I");
    const placed = () => Array.from(el.querySelectorAll<HTMLButtonElement>('ol button'));
    await act(async () => {
      placed()[1]!.dispatchEvent(new window.KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }));
    });
    assert.equal(placed()[0]?.textContent, "I");
    assert.equal(window.document.activeElement, placed()[0]);
    await click("a");
    await click("carried");
    await click("Check order");
    assert.equal(gateOpen(), "false", "after the answer the list may open");
    assert.deepEqual(calls.find((call) => call.action === "order")?.order, [1, 0, 2, 3]);
    assert.match(el.textContent ?? "", /different from your sentence/);
    assert.ok(el.textContent?.includes(sentence));
    assert.equal(button("Check order"), undefined);
    await click("Continue");
    const area = el.querySelector("textarea")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value")!.set!.call(area, draft);
      area.dispatchEvent(new window.Event("input", { bubbles: true }));
    });
    await click("Check sentence");
    assert.equal(calls.find((call) => call.action === "write")?.text, draft);
    assert.match(el.textContent ?? "", /Checked: contains the word/);
    assert.doesNotMatch(el.textContent ?? "", /correct/i);
    assert.ok(!el.textContent?.includes(draft));
    assert.equal(el.querySelector("textarea"), null);
    await click("Continue");
    assert.match(el.textContent ?? "", /Check these sentences for next time/);
    assert.ok(el.textContent?.includes(nextSentence));
    await click("This sentence is correct");
    assert.match(el.textContent ?? "", /Session finished/);
  } finally {
    await act(async () => root.unmount());
    globalThis.fetch = originalFetch;
    window.close();
  }
});
