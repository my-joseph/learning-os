import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import type { Root } from "react-dom/client";
import { executeSaveAndRevealDetailed } from "../src/hooks/useDrill";
import { setRevealTotalTimeoutMsForTests, withDeadline } from "../src/lib/revealClient";
import { delayRoute } from "./helpers/lateCommit";
import type { DrillDocument } from "../src/types/drill";

const { window: domWindow } = new JSDOM("<!doctype html><html><body><div id='root'></div></body></html>", {
  url: "http://127.0.0.1:3000/review",
  pretendToBeVisual: true,
});
Object.assign(globalThis, { window: domWindow, self: domWindow, IS_REACT_ACT_ENVIRONMENT: true });
for (const key of [
  "document", "navigator", "HTMLElement", "HTMLInputElement", "HTMLButtonElement", "HTMLAnchorElement", "Element",
  "Node", "Event", "MutationObserver", "KeyboardEvent", "MouseEvent", "PointerEvent", "FocusEvent", "CustomEvent",
  "SVGElement", "DocumentFragment", "sessionStorage", "localStorage",
] as const) {
  const value = (domWindow as unknown as Record<string, unknown>)[key];
  if (value !== undefined) Object.defineProperty(globalThis, key, { configurable: true, value });
}
Object.defineProperty(globalThis, "ResizeObserver", {
  configurable: true,
  value: class { observe() {} unobserve() {} disconnect() {} },
});
Object.defineProperty(globalThis, "getComputedStyle", { configurable: true, value: domWindow.getComputedStyle.bind(domWindow) });
Object.defineProperty(globalThis, "requestAnimationFrame", {
  configurable: true,
  value: (cb: FrameRequestCallback) => setTimeout(() => cb(Date.now()), 0),
});
Object.defineProperty(globalThis, "cancelAnimationFrame", { configurable: true, value: (id: number) => clearTimeout(id) });
domWindow.HTMLElement.prototype.scrollIntoView = () => {};
domWindow.scrollTo = () => {};
if (!domWindow.matchMedia) {
  Object.defineProperty(domWindow, "matchMedia", {
    configurable: true,
    value: () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }),
  });
}

function doc(): DrillDocument {
  return {
    drillId: "DRL-MTH-TEST-01",
    problems: [{ id: "Q01", state: { cycleStartedAt: "2026-12-05T10:00:00.000Z" } }],
  } as unknown as DrillDocument;
}

describe("Steps spinner always ends (aad5fd)", () => {
  it("1. a hung save cannot hold the steps fetch forever", async () => {
    const hungSave = () => new Promise<boolean>(() => {});
    const reveal = delayRoute((async () => new Response("{}", { status: 200 })) as typeof fetch);
    const out = await Promise.race([
      executeSaveAndRevealDetailed(doc(), "Q01", ["steps"], reveal.fetch, hungSave, 30),
      new Promise<"stuck">((r) => setTimeout(() => r("stuck"), 500)),
    ]);
    assert.notEqual(out, "stuck", "spinner would spin forever");
    assert.equal((out as { timedOut: boolean }).timedOut, true);
    assert.ok((out as { errors: Record<string, string> }).errors.steps, "retry error is shown");
  });

  it("2. withDeadline resolves with the fallback when the work never settles", async () => {
    const v = await withDeadline(new Promise<string>(() => {}), 20, "late");
    assert.equal(v, "late");
    assert.equal(await withDeadline(Promise.resolve("ok"), 20, "late"), "ok");
  });

  it("3. a rejecting task passes through withDeadline", async () => {
    await assert.rejects(withDeadline(Promise.reject(new Error("x")), 20, "late"), /x/);
  });
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const tick = (ms: number) => new Promise((r) => setTimeout(r, ms));

describe("Daily Review steps/set-up control always ends (aad5fd)", () => {
  let root: Root | null = null;
  const originalFetch = globalThis.fetch;
  afterEach(async () => {
    setRevealTotalTimeoutMsForTests(null);
    globalThis.fetch = originalFetch;
    if (root) {
      await act(async () => { root?.unmount(); });
      root = null;
    }
  });

  function reviewDrill(id: string): DrillDocument {
    return {
      schemaVersion: "2.0", drillId: id, subject: "MATH", unitCode: "MTH-T01-C04-U01",
      unitTitle: "Fractions", chapterCode: "MTH-T01-C04", topicCode: "MTH-T01", unitNotionUrl: null,
      createdAt: "2026-12-05T00:00:00Z", config: { questionCount: 1, difficulty: "ALL", difficultyMode: "Mixed" },
      mistakeTags: [],
      problems: [{
        id: "Q01", templateKey: "tpl", level: 1, levelLabel: "Level 1", category: "Fractions", prompt: "Prompt Q01",
        hasSetup: true, hasHint: false, answerSpec: { type: "text" },
        state: { userInput: "", score: null, divergedStep: null, mistakes: [], lastCheck: null, attempts: [],
          cycleStartedAt: "2026-12-05T10:00:00.000Z" },
      }],
      sessionSummary: { practiceStatus: "In Progress", score: 0, maxScore: 1, accuracyPct: 0,
        mistakeCategories: [], divergedStepsSummary: "", attemptDate: null },
      localFilePath: "drills/data/MTH-T01-C04/DRL-MTH-TEST-01.json",
    } as unknown as DrillDocument;
  }

  /** Mount the page; `startReview` decides how POST start-review answers (held, delayed, ...). */
  // A held request stays queued per drill in the practice-action module, so each test gets its own drill.
  let drillCounter = 0;
  async function mountReview(startReview: () => Promise<Response>) {
    const drillId = `DRL-MTH-TEST-${String(++drillCounter).padStart(2, "0")}`;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/review-items")) {
        return json({ today: "2026-12-08", totalDue: 1, unitTitles: {}, items: [{
          drillId, qid: "Q01", unitCode: "MTH-T01-C04-U01", subject: "MTH",
          commonTrapTag: "t", archetypeKey: "a", level: 1, lastReviewed: "2026-12-01", dueDate: "2026-12-08",
          revisitNote: null,
        }] });
      }
      if (url.startsWith("/api/drill")) return json(reviewDrill(drillId));
      if (url.startsWith("/api/reveal") && method === "POST") {
        if (String(init?.body).includes("start-review")) return startReview();
        return json({ ok: true, cycleStartedAt: "2026-12-08T10:00:00.000Z" });
      }
      // The GET for the set-up itself never answers, so only the ceiling can end the spinner.
      if (url.startsWith("/api/reveal")) return new Promise<Response>(() => {});
      return json({});
    }) as typeof fetch;
    const { DailyReviewPage } = await import("../src/components/review/DailyReviewPage");
    const { SearchParamsContext } = await import("next/dist/shared/lib/hooks-client-context.shared-runtime");
    const { createRoot } = await import("react-dom/client");
    const container = document.getElementById("root")!;
    container.innerHTML = "";
    root = createRoot(container);
    await act(async () => {
      root!.render(
        <SearchParamsContext.Provider value={new URLSearchParams() as never}>
          <DailyReviewPage />
        </SearchParamsContext.Provider>
      );
    });
    for (let i = 0; i < 20; i++) await act(async () => { await tick(10); });
    const text = () => container.textContent || "";
    const button = (label: string) =>
      Array.from(container.querySelectorAll("button")).find((b) => b.textContent?.includes(label));
    return { text, button };
  }

  it("4. a held start-review ends in an error with Retry within the ceiling", async () => {
    setRevealTotalTimeoutMsForTests(300);
    const { text, button } = await mountReview(() => new Promise<Response>(() => {}));
    const show = button("Show equation set-up");
    assert.ok(show, "the control is visible: " + text().slice(0, 200));
    await act(async () => { show.click(); });
    for (let i = 0; i < 5; i++) await act(async () => { await tick(10); });
    assert.match(text(), /Loading equation set-up/, "spinner shows while the request is held");
    for (let i = 0; i < 12; i++) await act(async () => { await tick(50); });
    assert.doesNotMatch(text(), /Loading equation set-up/, "spinner must end at the ceiling");
    assert.ok(button("Retry"), "an error with Retry is shown");
  });

  it("5. a start-review that answers after the ceiling cannot bring the spinner back or block Retry", async () => {
    setRevealTotalTimeoutMsForTests(300);
    let answer!: () => void;
    const gate = new Promise<void>((r) => { answer = r; });
    const { text, button } = await mountReview(async () => {
      await gate;
      return json({ ok: true, cycleStartedAt: "2026-12-08T10:00:00.000Z" });
    });
    const show = button("Show equation set-up");
    assert.ok(show);
    await act(async () => { show.click(); });
    for (let i = 0; i < 12; i++) await act(async () => { await tick(50); });
    assert.ok(button("Retry"), "the ceiling already released the control");
    // The late reply arrives with a new cycle: the finished run must not write any status.
    answer();
    for (let i = 0; i < 10; i++) await act(async () => { await tick(10); });
    assert.doesNotMatch(text(), /Loading equation set-up/, "no spinner returns after the control settled");
    assert.ok(button("Retry"), "Retry is still available");
  });
});
