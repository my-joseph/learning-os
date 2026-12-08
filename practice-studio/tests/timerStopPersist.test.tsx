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
      makeDoc(), "Q01", "1/2", { verdict: "correct", message: "ok", ts, components: [], diagnostics: [] }, timer, fakeNow + 5000
    )!;
    assert.equal(right.nextTimerState.problems.Q01.stopped, true);
    assert.equal(getAttemptRawElapsedMs(right.nextTimerState, "Q01", fakeNow + 60_000), 0);
    const wrong = computeCheckAnswerTransition(
      makeDoc(), "Q01", "9", { verdict: "incorrect", message: "no", ts, components: [], diagnostics: [] }, timer, fakeNow + 5000
    )!;
    assert.ok(!wrong.nextTimerState.problems.Q01.stopped);
    assert.equal(getAttemptRawElapsedMs(wrong.nextTimerState, "Q01", fakeNow + 8000), 3000);
  });

  it("reset question timer shows 00:00, sends only post-reset duration, and survives refresh (both math and code)", async () => {
    doc.problems[0].state.durationMs = 12_000;
    const sentDurations: number[] = [];
    const innerFetch = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).startsWith("/api/check-answer")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as { durationMs?: number };
        if (typeof body.durationMs === "number") sentDurations.push(body.durationMs);
        return json({ verdict: "incorrect", message: "Try again.", ts: new Date(fakeNow).toISOString() });
      }
      return innerFetch(input, init);
    }) as typeof fetch;

    const first = await mount();
    advance(5000);
    assert.equal(first.display("Q01"), 17_000, "Before reset: 12 s recorded + 5 s unsent");
    await act(async () => { first.live().handleResetQuestionTimer("Q01"); });
    assert.equal(first.display("Q01"), 0, "Clock immediately shows 00:00");
    advance(3000);
    assert.equal(first.display("Q01"), 3000, "Counts on from 00:00");

    // Survives a simulated refresh before the next check
    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();
    advance(60_000); // closed time is not counted
    const second = await mount();
    assert.equal(second.display("Q01"), 3000, "Reset survives refresh without restoring old recorded time");
    advance(2000);
    assert.equal(second.display("Q01"), 5000);

    // Next check sends only post-reset time (5 s), keeping previously recorded durationMs intact
    await act(async () => { await second.live().handleCheckAnswer("Q01", "9"); });
    assert.equal(sentDurations[0], 5000, "Check sends only post-reset time");
    const probAfterCheck = second.live().getLatestDrill()!.problems[0];
    assert.equal(probAfterCheck.state.durationMs, 17_000, "Recorded duration keeps 12 s + 5 s");
    assert.equal(second.display("Q01"), 5000, "Display continues showing only post-reset time");

    // Code drill uses the same hook path
    doc = makeDoc();
    doc.drillId = "DRL-PRG-TEST-01";
    doc.subject = "PRG";
    doc.problems[0].state.durationMs = 8000;
    await act(async () => { await second.live().loadDrill("DRL-PRG-TEST-01"); });
    advance(4000);
    assert.equal(second.display("Q01"), 12_000);
    await act(async () => { second.live().handleResetQuestionTimer("Q01"); });
    assert.equal(second.display("Q01"), 0);
    advance(2500);
    assert.equal(second.display("Q01"), 2500);
  });

  it("in-flight check settled after question-timer reset never double-counts or restores old time", async () => {
    doc.problems[0].state.durationMs = 10_000;
    const sentDurations: number[] = [];
    const { live, display } = await mount();
    advance(5000); // 10s recorded + 5s unsent

    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    const innerFetch = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).startsWith("/api/check-answer")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as { durationMs?: number };
        if (typeof body.durationMs === "number") sentDurations.push(body.durationMs);
        await gate;
        return json({ verdict: "incorrect", message: "No.", ts: new Date(fakeNow).toISOString() });
      }
      return innerFetch(input, init);
    }) as typeof fetch;

    const pendingCheck = live().handleCheckAnswer("Q01", "9");
    await act(async () => { await Promise.resolve(); });
    assert.equal(sentDurations[0], 5000);

    // Learner resets question timer while check is in flight
    advance(2000);
    await act(async () => { live().handleResetQuestionTimer("Q01"); });
    assert.equal(display("Q01"), 0, "Clock immediately shows 00:00 while check is in flight");

    // 3s pass after reset before the check response returns
    advance(3000);
    assert.equal(display("Q01"), 3000);
    release();
    await act(async () => { await pendingCheck; });

    // Check settled: old 10s + 5s must NOT reappear, and post-reset 3s stays intact
    assert.equal(live().getLatestDrill()!.problems[0].state.durationMs, 15_000, "Server-recorded total is 10s + 5s");
    assert.equal(display("Q01"), 3000, "Post-reset 3s preserved; old time not restored");

    // Survives refresh after settle too
    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();
    doc.problems[0].state.durationMs = 15_000;
    advance(1000);
    const reloaded = await mount();
    assert.equal(reloaded.display("Q01"), 3000, "Old time stays hidden after refresh");

    // Next check sends only time since the reset (3s + 2s = 5s)
    advance(2000);
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).startsWith("/api/check-answer")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as { durationMs?: number };
        if (typeof body.durationMs === "number") sentDurations.push(body.durationMs);
        return json({ verdict: "correct", message: "ok", ts: new Date(fakeNow).toISOString() });
      }
      return innerFetch(input, init);
    }) as typeof fetch;
    await act(async () => { await reloaded.live().handleCheckAnswer("Q01", "1/2"); });
    assert.equal(sentDurations[1], 5000, "Next check sends only post-reset duration");
  });

  it("in-flight skip and failed check after question-timer reset behave cleanly", async () => {
    doc.problems[0].state.durationMs = 6000;
    const first = await mount();
    advance(4000);

    // 1. In-flight skip settles after reset
    const releaseSkip = hold(
      (u, b) => u.startsWith("/api/reveal") && b.includes('"skip"'),
      () => json({ ok: true, eventId: "e1" })
    );
    const pendingSkip = first.live().handleSkipProblem("Q01");
    await act(async () => { await Promise.resolve(); });
    advance(1000);
    await act(async () => { first.live().handleResetQuestionTimer("Q01"); });
    advance(2000);
    releaseSkip();
    await act(async () => { await pendingSkip; });
    assert.equal(first.live().getLatestDrill()!.problems[0].state.durationMs, 10_000);
    assert.equal(first.display("Q01"), 2000, "In-flight skip never restores pre-reset time or drops post-reset time");

    // 2. Failed check after reset leaves recorded time untouched and keeps post-reset time
    const releaseFail = hold(
      (u) => u.startsWith("/api/check-answer"),
      () => json({}, 500),
      new Error("network down")
    );
    const pendingFail = first.live().handleCheckAnswer("Q01", "9");
    await act(async () => { await Promise.resolve(); });
    advance(1000);
    await act(async () => { first.live().handleResetQuestionTimer("Q01"); });
    advance(2500);
    releaseFail();
    await act(async () => { await pendingFail; });
    assert.equal(first.live().getLatestDrill()!.problems[0].state.durationMs, 10_000, "Failed check adds nothing");
    assert.equal(first.display("Q01"), 2500, "Only post-reset time counts");
  });

  it("cannot reset question timer when problem is locked and loads legacy progress unchanged", async () => {
    doc = makeDoc(["Q01"]);
    // Legacy progress record (no displayOffsetMs, no new fields) + legacy v1 snapshot
    domWindow.sessionStorage.setItem(
      "studio.timer.v1:DRL-MTH-TEST-01",
      JSON.stringify({ v: 1, savedAt: fakeNow, problems: { Q02: { accumulatedMs: 3500, hintsRevealed: 1 } } })
    );
    const { live, display } = await mount();
    assert.equal(display("Q01"), 4000, "Legacy locked record loads unchanged");
    assert.equal(display("Q02"), 3500, "Legacy snapshot loads unchanged");
    await act(async () => { live().handleResetQuestionTimer("Q01"); });
    assert.equal(display("Q01"), 4000, "Locked problem ignores resetQuestionTimer");
  });

  it("refresh BEFORE an in-flight check settles after reset keeps offset + sentDurationMs", async () => {
    doc.problems[0].state.durationMs = 10_000;
    const first = await mount();
    advance(5000); // 10 s recorded + 5 s unsent

    hold(
      (u) => u.startsWith("/api/check-answer"),
      () => json({ verdict: "incorrect", message: "No.", ts: new Date(fakeNow).toISOString() })
    );
    void first.live().handleCheckAnswer("Q01", "9");
    await act(async () => { await Promise.resolve(); });

    // Learner resets question timer while check is in flight, waits 3 s, then refreshes BEFORE settle
    await act(async () => { first.live().handleResetQuestionTimer("Q01"); });
    advance(3000);
    assert.equal(first.display("Q01"), 3000, "Before refresh: clock shows 00:03");

    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();

    // Server recorded 15 s (10 s + 5 s) and no client settle followed
    doc = makeDoc();
    doc.problems[0].state.durationMs = 15_000;
    doc.problems[0].state.attempts = [
      { ts: "2026-12-05T10:05:00.000Z", input: "9", verdict: "incorrect", durationMs: 15_000 } as never,
    ];
    advance(1000);
    const second = await mount();
    assert.equal(second.display("Q01"), 0, "After refresh: pre-reset 15 s stays offset (shows 00:00, not 00:15)");
    advance(2000);
    assert.equal(second.display("Q01"), 2000, "Counts on cleanly after refresh");
  });

  it("reset followed by a correct answer survives refresh at the locked post-reset time", async () => {
    doc.problems[0].state.durationMs = 10_000;
    const first = await mount();
    await act(async () => { first.live().handleResetQuestionTimer("Q01"); });
    assert.equal(first.display("Q01"), 0);

    advance(3000);
    assert.equal(first.display("Q01"), 3000);

    await act(async () => { await first.live().handleCheckAnswer("Q01", "1/2"); });
    assert.equal(first.display("Q01"), 3000, "Before refresh: locked clock shows 00:03");
    advance(10_000);
    assert.equal(first.display("Q01"), 3000, "Locked clock stays at 00:03 while open");

    domWindow.dispatchEvent(new domWindow.Event("pagehide"));
    await unmount();

    // Reload locked problem with full 13 s recorded on disk
    doc = makeDoc(["Q01"]);
    doc.problems[0].state.durationMs = 13_000;
    advance(5000);
    const second = await mount();
    assert.equal(second.display("Q01"), 3000, "After refresh: locked clock still shows 00:03, not 00:13");
    advance(10_000);
    assert.equal(second.display("Q01"), 3000, "After refresh: locked clock remains frozen");
  });
});
