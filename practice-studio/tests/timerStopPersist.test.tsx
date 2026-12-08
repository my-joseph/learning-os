import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import type { Root } from "react-dom/client";
import type { DrillDocument, Problem } from "../src/types/drill";

// Hook-level checks for the question clock: frozen after a correct answer, resumed after a refresh.
// Time is faked through Date.now so "the page was closed for a minute" costs no real waiting.

const { window: domWindow } = new JSDOM("<!doctype html><html><body><div id='root'></div></body></html>", {
  url: "http://127.0.0.1:3000/math/DRL-MTH-TEST-01",
  pretendToBeVisual: true,
});
Object.assign(globalThis, { window: domWindow, IS_REACT_ACT_ENVIRONMENT: true });
for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "sessionStorage", "localStorage"] as const) {
  Object.defineProperty(globalThis, key, { configurable: true, value: (domWindow as unknown as Record<string, unknown>)[key] });
}

const realNow = Date.now;
let fakeNow = 1_800_000_000_000;
const advance = (ms: number) => { fakeNow += ms; };

function makeProblem(id: string, locked = false): Problem {
  return {
    id,
    templateKey: "tpl",
    level: 1,
    levelLabel: "Level 1",
    category: "Fractions",
    prompt: `Prompt ${id}`,
    hasSetup: false,
    hasHint: false,
    answerSpec: { type: "text" },
    state: {
      userInput: "",
      score: locked ? 1 : null,
      divergedStep: null,
      mistakes: [],
      lastCheck: locked ? { verdict: "correct", message: "ok", ts: "2026-12-05T10:05:00.000Z" } : null,
      attempts: locked
        ? [{ ts: "2026-12-05T10:05:00.000Z", input: "x", verdict: "correct", durationMs: 4000 }]
        : [],
      cycleStartedAt: "2026-12-05T10:00:00.000Z",
      ...(locked ? { durationMs: 4000 } : {}),
    },
  } as unknown as Problem;
}

function makeDoc(lockedIds: string[] = []): DrillDocument {
  const problems = ["Q01", "Q02"].map((id) => makeProblem(id, lockedIds.includes(id)));
  return {
    schemaVersion: "2.0",
    drillId: "DRL-MTH-TEST-01",
    subject: "MATH",
    unitCode: "MTH-T01-C04-U01",
    unitTitle: "Fractions",
    chapterCode: "MTH-T01-C04",
    topicCode: "MTH-T01",
    unitNotionUrl: null,
    createdAt: "2026-12-05T00:00:00Z",
    config: { questionCount: 2, difficulty: "ALL", difficultyMode: "Mixed" },
    mistakeTags: [],
    problems,
    sessionSummary: {
      practiceStatus: "In Progress", score: 0, maxScore: 2, accuracyPct: 0,
      mistakeCategories: [], divergedStepsSummary: "", attemptDate: null,
    },
    localFilePath: "drills/data/MTH-T01-C04/DRL-MTH-TEST-01.json",
  } as unknown as DrillDocument;
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("question clock: stops after correct, resumes after refresh", () => {
  let root: Root | null = null;
  let originalFetch: typeof fetch;
  let doc: DrillDocument;

  beforeEach(() => {
    originalFetch = globalThis.fetch;
    domWindow.sessionStorage.clear();
    fakeNow = 1_800_000_000_000;
    Date.now = () => fakeNow;
    doc = makeDoc();
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.startsWith("/api/reveal") && init?.method === "POST") {
        return json({ ok: true, cycleStartedAt: new Date(fakeNow).toISOString() });
      }
      if (url.startsWith("/api/drill")) return json(doc);
      if (url.startsWith("/api/check-answer")) {
        return json({ verdict: "correct", message: "Correct.", ts: new Date(fakeNow).toISOString() });
      }
      return json({});
    }) as typeof fetch;
  });

  afterEach(async () => {
    Date.now = realNow;
    globalThis.fetch = originalFetch;
    if (root) {
      await act(async () => { root?.unmount(); });
      root = null;
    }
  });

  async function mount() {
    const { useDrill } = await import("../src/hooks/useDrill");
    const { getProblemDisplayMs } = await import("../src/lib/telemetryTimer");
    const { createRoot } = await import("react-dom/client");
    let live!: ReturnType<typeof useDrill>;
    function Harness() {
      live = useDrill({ triggerAutoSave: () => {}, saveNow: async () => true, setStatus: () => {} });
      return null;
    }
    document.getElementById("root")!.innerHTML = "";
    root = createRoot(document.getElementById("root")!);
    await act(async () => root!.render(<Harness />));
    await act(async () => { await live.loadDrill("DRL-MTH-TEST-01"); });
    const display = (qid: string) => {
      const prob = live.getLatestDrill()!.problems.find((p) => p.id === qid)!;
      return getProblemDisplayMs(prob.state.durationMs, live.timerState, qid, fakeNow);
    };
    return { live: () => live, display };
  }

  async function unmount() {
    await act(async () => { root?.unmount(); });
    root = null;
  }

  it("freezes the clock at the recorded time after a correct answer, through a switch away and back", async () => {
    const { live, display } = await mount();
    advance(5000);
    assert.equal(display("Q01"), 5000);
    await act(async () => { await live().handleCheckAnswer("Q01", "1/2"); });
    const frozen = display("Q01");
    assert.equal(frozen, 5000, "The recorded time is shown right after the check");
    advance(30_000);
    assert.equal(display("Q01"), frozen, "The clock does not climb after a correct answer");
    await act(async () => { live().handleSelectQuestion(1); });
    advance(20_000);
    await act(async () => { live().handleSelectQuestion(0); });
    advance(20_000);
    assert.equal(display("Q01"), frozen, "Switching away and back does not restart it");
    assert.equal(display("Q02"), 20_000, "The other question counted only while it was open");
  });

  it("starts the clock again after Reset", async () => {
    const { live, display } = await mount();
    advance(3000);
    await act(async () => { await live().handleCheckAnswer("Q01", "1/2"); });
    advance(10_000);
    await act(async () => { await live().handleResetProblem("Q01"); });
    const after = display("Q01");
    advance(4000);
    assert.equal(display("Q01") - after, 4000, "Reset gives a running clock");
  });

  it("resumes the in-progress attempt after a refresh without adding the closed time", async () => {
    const first = await mount();
    advance(7000);
    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();
    advance(120_000); // page closed for two minutes
    const second = await mount();
    assert.equal(second.display("Q01"), 7000, "Resumes at the 7 s it had, not 127 s");
    advance(2000);
    assert.equal(second.display("Q01"), 9000);
    void first;
  });

  it("does not count time while the tab is hidden before a refresh", async () => {
    const first = await mount();
    advance(4000);
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    document.dispatchEvent(new domWindow.Event("visibilitychange"));
    advance(60_000);
    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();
    Object.defineProperty(document, "hidden", { configurable: true, value: false });
    const second = await mount();
    assert.equal(second.display("Q01"), 4000, "Hidden time is not added");
    void first;
  });

  it("does not add time to a locked problem after a refresh", async () => {
    doc = makeDoc(["Q01"]);
    const { display } = await mount();
    advance(15_000);
    assert.equal(display("Q01"), 4000, "Shows the recorded time only");
    await unmount();
    advance(5000);
    const again = await mount();
    advance(15_000);
    assert.equal(again.display("Q01"), 4000);
  });

  it("forgets stored time after Reset all so a refresh starts from zero", async () => {
    const { live } = await mount();
    advance(6000);
    await act(async () => { await live().handleResetAll(); });
    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();
    advance(1000);
    const second = await mount();
    assert.equal(second.display("Q01"), 0);
  });
  /** Hold one request open (check or skip) so the page can be refreshed while it is in flight. */
  function hold(match: (url: string, body: string) => boolean, answer: () => Response, failWith?: Error) {
    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    const inner = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (match(String(input), String(init?.body ?? ""))) {
        await gate;
        if (failWith) throw failWith;
        return answer();
      }
      return inner(input, init);
    }) as typeof fetch;
    return release;
  }

  it("refresh while a check is in flight does not count the attempt twice", async () => {
    const first = await mount();
    advance(7000);
    hold((u) => u.startsWith("/api/check-answer"), () => json({ verdict: "incorrect", message: "No.", ts: new Date(fakeNow).toISOString() }));
    void first.live().handleCheckAnswer("Q01", "9");
    await act(async () => { await Promise.resolve(); });
    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();
    // The server recorded 7 s on the attempt (document reloaded from disk).
    doc = makeDoc();
    doc.problems[0].state.durationMs = 7000;
    doc.problems[0].state.attempts = [{ ts: "2026-12-05T10:05:00.000Z", input: "9", verdict: "incorrect", durationMs: 7000 } as never];
    advance(1000);
    const second = await mount();
    assert.equal(second.display("Q01"), 7000, "Shows the recorded 7 s once, not 14 s");
  });

  it("refresh while a skip is in flight does not count the attempt twice", async () => {
    const first = await mount();
    advance(7000);
    hold((u, b) => u.startsWith("/api/reveal") && b.includes('"skip"'), () => json({ ok: true, eventId: "e1" }));
    void first.live().handleSkipProblem("Q01");
    await act(async () => { await Promise.resolve(); });
    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();
    doc = makeDoc();
    doc.problems[0].state.durationMs = 7000;
    doc.problems[0].state.attempts = [{ ts: "2026-12-05T10:05:00.000Z", input: "", verdict: "skipped", durationMs: 7000 } as never];
    advance(1000);
    const second = await mount();
    assert.equal(second.display("Q01"), 7000);
  });

  it("a check that fails keeps the attempt time, also across a refresh", async () => {
    const first = await mount();
    advance(7000);
    const release = hold((u) => u.startsWith("/api/check-answer"), () => json({}), new Error("network down"));
    const pending = first.live().handleCheckAnswer("Q01", "9");
    await act(async () => { await Promise.resolve(); });
    release();
    await act(async () => { await pending; });
    assert.equal(first.display("Q01"), 7000, "Nothing was recorded, time still counts");
    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();
    advance(1000);
    const second = await mount();
    assert.equal(second.display("Q01"), 7000, "The failed check did not lose the time");
  });

  it("a snapshot older than 1 hour restores nothing", async () => {
    await mount();
    advance(7000);
    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();
    advance(3_600_001);
    const second = await mount();
    assert.equal(second.display("Q01"), 0, "Stale attempt time is dropped");
  });

  it("the shared check transition (used by Daily Review) stops the clock on correct and keeps it running on wrong", async () => {
    const { computeCheckAnswerTransition } = await import("../src/hooks/useDrill");
    const { createTelemetryTimerState, getAttemptRawElapsedMs } = await import("../src/lib/telemetryTimer");
    const timer = createTelemetryTimerState("Q01", true, false, fakeNow);
    const ts = new Date(fakeNow + 5000).toISOString();
    const right = computeCheckAnswerTransition(
      makeDoc(), "Q01", "1/2", { verdict: "correct", message: "ok", ts }, timer, fakeNow + 5000
    )!;
    assert.equal(right.nextTimerState.problems.Q01.stopped, true);
    assert.equal(getAttemptRawElapsedMs(right.nextTimerState, "Q01", fakeNow + 60_000), 0);
    const wrong = computeCheckAnswerTransition(
      makeDoc(), "Q01", "9", { verdict: "incorrect", message: "no", ts }, timer, fakeNow + 5000
    )!;
    assert.ok(!wrong.nextTimerState.problems.Q01.stopped);
    assert.equal(getAttemptRawElapsedMs(wrong.nextTimerState, "Q01", fakeNow + 8000), 3000);
  });
});
