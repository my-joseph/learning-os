import assert from "node:assert/strict";
import { it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { delayRoute } from "./helpers/lateCommit";
import type { NewWordResult } from "../src/components/english/NewWordDialog";

const SUCCESS: NewWordResult = { ok: true, notionSynced: true, localSynced: true, playableInMyWords: true };
const reply = (code: number, body: object) => new Response(JSON.stringify(body), { status: code });

async function mount(handler: (body: Record<string, unknown>) => Response | Promise<Response>, useSession = false) {
  const { window } = new JSDOM("<div id='root'></div>", { url: "http://localhost/", pretendToBeVisual: true });
  const globals = ["document", "navigator", "HTMLElement", "HTMLInputElement", "Element", "Node", "Event", "MutationObserver", "NodeFilter", "CustomEvent", "KeyboardEvent", "HTMLTextAreaElement"] as const;
  Object.assign(globalThis, { window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of globals) Object.defineProperty(globalThis, key, { configurable: true, value: window[key] });
  for (const key of ["getComputedStyle", "requestAnimationFrame", "cancelAnimationFrame"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: window[key].bind(window) });
  }
  const calls: Record<string, unknown>[] = [];
  const added: NewWordResult[] = [];
  let planReads = 0;
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (url, init) => {
    if (String(url).startsWith("/api/english/words?view=plan")) {
      return reply(200, planReads++ ? {
        state: "ok", due: [], new: [], speed: null, caps: { maxDueItems: 12, maxNewPerDay: 2, newToday: 0 }, nothing: true,
      } : { state: "no_bank" });
    }
    assert.equal(url, "/api/english/vocab");
    const body = JSON.parse(String(init?.body));
    calls.push(body);
    return handler(body);
  }) as typeof fetch;

  const { createRoot } = await import("react-dom/client");
  const { NewWordButton } = await import("../src/components/english/NewWordDialog");
  const { WordSessionClient } = await import("../src/components/english/WordSessionClient");
  const root = createRoot(window.document.getElementById("root")!);
  await act(async () => root.render(useSession ? <WordSessionClient /> : <NewWordButton onAdded={(data) => added.push(data)} />));

  const button = (label: string, scope: ParentNode = window.document) => {
    const control = Array.from(scope.querySelectorAll("button")).find((item) => (item.getAttribute("aria-label") ?? item.textContent?.trim()) === label);
    assert.ok(control, `missing button ${label}`);
    return control;
  };
  const click = async (label: string, scope?: ParentNode) => { await act(async () => { button(label, scope).click(); }); };
  const dialog = () => window.document.querySelector<HTMLElement>('[role="dialog"]');
  const field = (label: string) => Array.from(dialog()!.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input, textarea"))
    .find((element) => (element.getAttribute("aria-label") ?? element.closest("label")?.firstChild?.textContent)?.trim() === label)!;
  const type = async (label: string, text: string) => {
    const input = field(label);
    assert.ok(input, `missing field ${label}`);
    const prototype = input instanceof window.HTMLInputElement ? window.HTMLInputElement.prototype : window.HTMLTextAreaElement.prototype;
    await act(async () => {
      Object.getOwnPropertyDescriptor(prototype, "value")!.set!.call(input, text);
      input.dispatchEvent(new window.Event("input", { bubbles: true }));
    });
  };
  const cleanup = async () => {
    await act(async () => root.unmount());
    globalThis.fetch = originalFetch;
    window.close();
  };
  return { window, added, calls, button, click, dialog, field, type, cleanup, reads: () => planReads };
}

it("validates blank words and source commas, then sends all populated fields", async () => {
  const t = await mount(() => reply(200, SUCCESS));
  try {
    await t.click("New word");
    assert.equal(t.window.document.activeElement, t.field("Word"));
    assert.equal(t.button("More details").getAttribute("aria-expanded"), "false");
    await t.click("Save word");
    assert.match(t.dialog()?.textContent ?? "", /Enter a word/);
    assert.equal(t.calls.length, 0);

    await t.type("Word", "glimbar");
    await t.click("Noun");
    await t.click("Phrase");
    assert.equal(t.button("Noun").getAttribute("aria-pressed"), "true");
    await t.type("Meaning", "synthetic meaning");
    await t.type("Example sentence", "A synthetic sentence.\nA second line.");
    await t.type("What I'd use it for", "a tool");
    await t.click("More details");
    await t.type("Where I met it", "synthetic scene");
    await t.type("Original line", "synthetic line");
    await t.type("Notes", "synthetic note");
    await t.click("Movies");
    assert.equal(t.field("Source name").value, "Movies");
    await t.type("Source name", "Movies,Coding");
    await t.click("Save word");
    assert.match(t.dialog()?.textContent ?? "", /without commas/);
    assert.equal(t.calls.length, 0);

    await t.click("Coding");
    await t.click("Pending review");
    await t.click("Save word");
    assert.deepEqual(t.calls, [{
      word: "glimbar", pos: ["Noun", "Phrase"], meaningTh: "synthetic meaning", sentence: "A synthetic sentence. A second line.",
      useFor: "a tool", metIn: "synthetic scene", originalLine: "synthetic line", note: "synthetic note",
      source: "Coding", status: "Pending review", allowDuplicate: false,
    }]);
    assert.deepEqual(t.added, [SUCCESS]);
    assert.match(t.dialog()?.textContent ?? "", /Saved to Notion and synced to My words/);
    assert.match(t.dialog()?.textContent ?? "", /enough detail for a recall prompt/);

    await t.click("Add another");
    assert.equal(t.field("Word").value, "");
    assert.equal(t.window.document.activeElement, t.field("Word"));
    assert.equal(t.button("More details").getAttribute("aria-expanded"), "false");
    await t.type("Word", "zorbant");
    await t.click("Save word");
    await t.click("Done");
    assert.equal(t.dialog(), null);
  } finally { await t.cleanup(); }
});

it("disables the form while saving and retries a confirmed duplicate only once", async () => {
  let resolve!: (response: Response) => void;
  const waiting = new Promise<Response>((done) => { resolve = done; });
  const t = await mount((body) => body.allowDuplicate ? reply(200, { ...SUCCESS, playableInMyWords: false }) : waiting);
  try {
    await t.click("New word");
    await t.type("Word", "glimbar");
    await t.click("Save word");
    assert.equal(t.dialog()?.querySelector("fieldset")?.disabled, true);
    assert.equal(t.button("Saving to Notion...").disabled, true);
    assert.ok(t.button("Saving to Notion...").querySelector('[class*="motion-reduce:animate-none"]'));
    await t.click("Saving to Notion...");
    assert.equal(t.calls.length, 1);
    await act(async () => { resolve(reply(409, { error: "duplicate_word" })); });
    assert.match(t.dialog()?.querySelector('[role="alert"]')?.textContent ?? "", /same part of speech/);
    await t.click("Add anyway");
    assert.equal(t.calls.length, 2);
    assert.equal(t.calls[1].allowDuplicate, true);
    assert.match(t.dialog()?.textContent ?? "", /Add a use or an example sentence/);
  } finally { await t.cleanup(); }
});

it("offers sync recovery and blocks resubmission after a partial save", async () => {
  const t = await mount(() => reply(500, { error: "local_save_failed", notionSynced: true, localSynced: false }));
  try {
    await t.click("New word");
    await t.type("Word", "glimbar");
    await t.click("Save word");
    assert.match(t.dialog()?.querySelector('[role="alert"]')?.textContent ?? "", /Saved to Notion.*vocab_bank sync/);
    assert.equal(t.dialog()?.querySelector('button[aria-label="Save word"]'), null);
    assert.equal(t.added.length, 0);
    await t.click("Done");
    assert.equal(t.dialog(), null);
  } finally { await t.cleanup(); }
});

it("keeps entered data for retry after service errors and a failed connection", async () => {
  const failures = [
    [503, "missing_notion_token", /Set up the Notion connection/],
    [502, "notion_rejected", /Notion rejected the save/],
    [503, "notion_unavailable", /Could not reach Notion/],
    [504, "timeout", /timed out/],
  ] as const;
  let attempt = 0;
  const t = await mount(() => {
    const failure = failures[attempt++];
    if (!failure) throw new Error("network");
    return reply(failure[0], { error: failure[1] });
  });
  try {
    await t.click("New word");
    await t.type("Word", "glimbar");
    for (const message of [...failures.map((failure) => failure[2]), /Could not confirm the save/]) {
      await t.click("Save word");
      assert.match(t.dialog()?.querySelector('[role="alert"]')?.textContent ?? "", message);
      assert.equal(t.field("Word").value, "glimbar");
      assert.equal(t.button("Save word").disabled, false);
    }
    assert.equal(t.added.length, 0);
  } finally { await t.cleanup(); }
});

it("refreshes the My words plan immediately and keeps the empty-state dialog open until Done", async () => {
  const t = await mount(() => reply(200, SUCCESS), true);
  try {
    await t.click("New word", t.window.document.querySelector("main header + div")!);
    await t.type("Word", "glimbar");
    await t.click("Save word");
    assert.equal(t.reads(), 2);
    assert.match(t.dialog()?.textContent ?? "", /Saved to Notion and synced to My words/);
    await t.click("Done");
    assert.match(t.window.document.querySelector("main")?.textContent ?? "", /Nothing is due right now/);
  } finally { await t.cleanup(); }
});

it("shows editable local drafts immediately and across reopen without fetching", async () => {
  const t = await mount(() => reply(200, SUCCESS));
  try {
    await t.click("New word");
    await t.click("Save as draft");
    assert.match(t.dialog()?.textContent ?? "", /Enter a word/);
    await t.type("Word", "glimbar");
    await act(async () => { t.dialog()?.querySelector("form")?.dispatchEvent(new t.window.Event("submit", { bubbles: true, cancelable: true })); });
    assert.equal(t.calls.length, 0, "an implicit form submission must not sync");
    await t.click("Save as draft");
    assert.match(t.dialog()?.textContent ?? "", /Saved as a local draft/);
    assert.ok(t.button("Edit draft: glimbar"));
    await t.type("Word", "zorbant");
    await t.type("Meaning", "synthetic meaning");
    await t.click("More details");
    await t.click("Learning");
    await t.type("Original line", "synthetic scene");
    await t.click("Save as draft");
    assert.equal(t.calls.length, 0);
    assert.equal(t.added.length, 0);

    await t.click("Close dialog");
    await t.click("New word");
    await t.click("Edit draft: zorbant");
    assert.equal(t.field("Meaning").value, "synthetic meaning");
    await t.click("More details");
    assert.equal(t.field("Original line").value, "synthetic scene");
    assert.equal(t.button("Learning").getAttribute("aria-pressed"), "true");
    await t.type("Word", "quelmix");
    await t.click("Save as draft");
    assert.ok(t.button("Edit draft: quelmix"));
    assert.ok(t.button("Edit draft: glimbar"));
    assert.doesNotMatch(t.dialog()?.textContent ?? "", /zorbant/);
    assert.equal(t.calls.length, 0);

    await t.click("Edit draft: quelmix");
    await t.click("Save word");
    assert.equal(t.calls.length, 1);
    assert.equal(t.calls[0].word, "quelmix");
    assert.equal(t.calls[0].status, "Learning");
    assert.equal(t.calls[0].originalLine, "synthetic scene");
    await t.click("Done");
    await t.click("New word");
    assert.ok(t.button("Edit draft: glimbar"));
    assert.doesNotMatch(t.dialog()?.textContent ?? "", /quelmix/);
  } finally { await t.cleanup(); }
});

it("blocks both saves from a stale editor and lets the latest draft be reopened", async () => {
  const t = await mount(() => reply(200, SUCCESS));
  try {
    await t.click("New word");
    await t.type("Word", "glimbar");
    await t.click("Save as draft");
    await t.click("Edit draft: glimbar");
    await t.type("Meaning", "stale edit");

    const key = "english.new-word-drafts.v1";
    const newer = JSON.parse(t.window.localStorage.getItem(key)!);
    newer[0].form.word = "quelmix";
    newer[0].form.meaningTh = "newer edit";
    const saved = JSON.stringify(newer);
    t.window.localStorage.setItem(key, saved);

    for (const action of ["Save as draft", "Save word"]) {
      await t.click(action);
      assert.match(t.dialog()?.textContent ?? "", /This draft changed in another tab/);
      assert.equal(t.field("Meaning").value, "stale edit");
      assert.equal(t.window.localStorage.getItem(key), saved);
      assert.equal(t.calls.length, 0);
    }
    await t.click("Edit draft: quelmix");
    assert.equal(t.field("Meaning").value, "newer edit");
    await t.click("Save word");
    assert.equal(t.calls.length, 1);
    assert.equal(t.calls[0].word, "quelmix");
    assert.equal(t.calls[0].meaningTh, "newer edit");
  } finally { await t.cleanup(); }
});

it("keeps a local draft after a dry run and removes it after confirmed Notion partial save", async () => {
  for (const partial of [false, true]) {
    const t = await mount(() => partial
      ? reply(500, { error: "local_save_failed", notionSynced: true, localSynced: false })
      : reply(200, { ...SUCCESS, notionSynced: false, localSynced: false }));
    try {
      await t.click("New word");
      await t.type("Word", "glimbar");
      await t.click("Save as draft");
      await t.click("Edit draft: glimbar");
      await t.click("Save word");
      assert.match(t.dialog()?.textContent ?? "", partial ? /Saved to Notion.*vocab_bank sync/ : /Dry run made no changes/);
      await t.click("Done");
      await t.click("New word");
      assert.equal(t.dialog()?.textContent?.includes("glimbar"), !partial);
      assert.equal(t.calls.length, 1);
    } finally { await t.cleanup(); }
  }
});

it("keeps a possibly committed draft after a lost response and guards against resubmitting on reopen", async () => {
  let committed = 0;
  let loseReply!: (reason: Error) => void;
  const unknown = new Promise<Response>((_, reject) => { loseReply = reject; });
  const delayed = delayRoute(async () => {
    committed++;
    return reply(200, SUCCESS);
  });
  const t = await mount((body) => {
    void delayed.fetch("/api/english/vocab", { body: JSON.stringify(body) });
    return unknown;
  });
  try {
    await t.click("New word");
    await t.type("Word", "glimbar");
    await t.click("Save as draft");
    await t.click("Edit draft: glimbar");
    await t.type("Meaning", "edited before saving");
    await t.click("Save word");
    assert.equal(t.button("Saving to Notion...").disabled, true);
    await delayed.deliver();
    await act(async () => { loseReply(new Error("lost response")); });
    assert.equal(committed, 1);
    await t.click("Close dialog");
    await t.click("New word");
    await t.click("Edit draft: glimbar");
    assert.equal(t.field("Meaning").value, "edited before saving");
    assert.match(t.dialog()?.textContent ?? "", /previous save may have reached Notion/);
    assert.equal(t.dialog()?.querySelector('button[aria-label="Save word"]'), null);
    await t.click("Not in Notion");
    assert.ok(t.button("Save word"));
    assert.equal(t.calls.length, 1);
    assert.equal(t.added.length, 0);
  } finally { await t.cleanup(); }
});

it("reports blocked browser storage without fetching or losing typed fields", async () => {
  const t = await mount(() => reply(200, SUCCESS));
  try {
    Object.defineProperty(t.window.Storage.prototype, "setItem", {
      configurable: true, value: () => { throw new Error("storage blocked"); },
    });
    await t.click("New word");
    await t.type("Word", "glimbar");
    await t.click("Save as draft");
    assert.match(t.dialog()?.textContent ?? "", /Could not save this draft in this browser/);
    assert.equal(t.field("Word").value, "glimbar");
    assert.equal(t.calls.length, 0);
    assert.equal(t.added.length, 0);
  } finally { await t.cleanup(); }
});
