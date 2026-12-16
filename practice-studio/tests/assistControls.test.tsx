import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { after, afterEach, beforeEach, describe, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import type { Root } from "react-dom/client";
import { NextRequest } from "next/server";
import { delayRoute } from "./helpers/lateCommit";
import type { DrillDocument, Problem, ProblemState } from "../src/types/drill";

function installDom() {
  const { window } = new JSDOM("<!doctype html><html><body><div id='root'></div></body></html>", {
    url: "http://127.0.0.1:3000/math/DRL-MTH-TEST-01",
  });
  const globals = [
    "document",
    "navigator",
    "HTMLElement",
    "HTMLInputElement",
    "HTMLButtonElement",
    "HTMLAnchorElement",
    "Element",
    "Node",
    "Event",
    "MutationObserver",
    "KeyboardEvent",
    "MouseEvent",
    "PointerEvent",
    "FocusEvent",
    "CustomEvent",
    "SVGElement",
    "DocumentFragment",
    "localStorage",
    "sessionStorage",
  ] as const;
  Object.assign(globalThis, { window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of globals) {
    if ((window as unknown as Record<string, unknown>)[key] !== undefined) {
      Object.defineProperty(globalThis, key, {
        configurable: true,
        value: (window as unknown as Record<string, unknown>)[key],
      });
    }
  }
  Object.defineProperty(globalThis, "getComputedStyle", {
    configurable: true,
    value: window.getComputedStyle.bind(window),
  });
  Object.defineProperty(globalThis, "ResizeObserver", {
    configurable: true,
    value: class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  });
  Object.defineProperty(globalThis, "requestAnimationFrame", {
    configurable: true,
    value: (cb: FrameRequestCallback) => setTimeout(() => cb(Date.now()), 0),
  });
  Object.defineProperty(globalThis, "cancelAnimationFrame", {
    configurable: true,
    value: (id: number) => clearTimeout(id),
  });
  Object.defineProperty(globalThis, "self", {
    configurable: true,
    value: window,
  });
  if (!window.HTMLElement.prototype.scrollIntoView) {
    window.HTMLElement.prototype.scrollIntoView = () => {};
  }
  window.scrollTo = () => {};
  if (!("oninput" in window.document)) {
    Object.defineProperty(window.document, "oninput", { value: null, configurable: true });
  }
  window.matchMedia = (() => ({
    matches: false,
    media: "",
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  window.localStorage.setItem("practice_studio_math_input_mode", "plain");
  return window;
}

const domWindow = installDom();
let createRootFn: typeof import("react-dom/client").createRoot;
async function mountRoot(container: Element) {
  if (!createRootFn) {
    ({ createRoot: createRootFn } = await import("react-dom/client"));
  }
  return createRootFn(container);
}

function makeProblem(id: string, overrides: Partial<Problem> = {}): Problem {
  return {
    id,
    templateKey: "tpl-frac",
    level: 1,
    levelLabel: "Level 1",
    category: "Fractions",
    prompt: `Simplify $\\frac{4}{8}$ (${id}).`,
    hasSetup: true,
    hasHint: true,
    checkpointHint: "Divide numerator and denominator by 4.",
    answerSpec: { type: "text" },
    state: {
      userInput: "",
      score: null,
      divergedStep: null,
      mistakes: [],
      lastCheck: null,
      attempts: [],
      cycleStartedAt: "2026-12-05T10:00:00.000Z",
    },
    ...overrides,
  };
}

function makeDrillDoc(problems: Problem[]): DrillDocument {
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
    config: { questionCount: problems.length, difficulty: "ALL", difficultyMode: "Mixed" },
    mistakeTags: [],
    problems,
    sessionSummary: {
      practiceStatus: "In Progress",
      score: 0,
      maxScore: problems.length,
      accuracyPct: 0,
      mistakeCategories: [],
      divergedStepsSummary: "",
      attemptDate: null,
    },
    localFilePath: "drills/data/MTH-T01-C04/DRL-MTH-TEST-01.json",
  };
}

async function flushTicks(ms = 40) {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms));
  });
}

async function assistRoutes(drillId: string) {
  const reveal = await import("../src/app/api/reveal/route");
  const variant = await import("../src/app/api/variant/route");
  const drill = await import("../src/app/api/drill/route");
  const check = await import("../src/app/api/check-answer/route");
  const reviewItems = await import("../src/app/api/review-items/route");
  const { readProgress } = await import("../src/lib/progress");
  const request = (input: RequestInfo | URL, init?: RequestInit) =>
    new NextRequest(new URL(String(input), "http://127.0.0.1:3000"), {
      method: init?.method,
      body: init?.body as string | undefined,
    });
  const revealPostRequest: typeof fetch = async (input, init) => reveal.POST(request(input, init));
  const variantPostRequest: typeof fetch = async (input, init) => variant.POST(request(input, init));
  const revealGetRequest: typeof fetch = async (input, init) => reveal.GET(request(input, init));
  const post = (route: typeof fetch, url: string, body: object) =>
    route(url, { method: "POST", body: JSON.stringify({ drillId, qid: "Q01", ...body }) });
  const revealPost = (body: object) => post(revealPostRequest, "/api/reveal", body);
  const variantRevealUrl = (token: string, part: string) =>
    `/api/reveal?drill=${drillId}&q=Q01&variantToken=${token}&part=${part}`;
  return {
    revealPostRequest,
    variantPostRequest,
    fetch: (async (input, init) => {
      const req = request(input, init);
      switch (req.nextUrl.pathname) {
        case "/api/drill": return drill.GET(req);
        case "/api/variant": return req.method === "POST" ? variant.POST(req) : variant.GET(req);
        case "/api/check-answer": return check.POST(req);
        case "/api/review-items": return req.method === "POST" ? reviewItems.POST(req) : reviewItems.GET(req);
        case "/api/reveal": return req.method === "POST" ? reveal.POST(req) : reveal.GET(req);
        default: throw new Error(`Unexpected route: ${req.nextUrl.pathname}`);
      }
    }) as typeof fetch,
    revealGetRequest,
    revealPost,
    variantPost: (body: object) => post(variantPostRequest, "/api/variant", body),
    variantRevealUrl,
    variantReveal: (token: string, part: string) => revealGetRequest(variantRevealUrl(token, part)),
    state: () => readProgress(drillId)?.problems?.Q01 as ProblemState,
    reset: async (cycleStartedAt: string | null) => {
      const response = await revealPost({ action: "reset", cycleStartedAt });
      assert.equal(response.status, 200);
      return (await response.json()).cycleStartedAt as string;
    },
  };
}

describe("Studio assist controls root causes & hardening", () => {
  let root: Root | null = null;
  let originalFetch: typeof fetch;

  beforeEach(() => {
    domWindow.document.getElementById("root")!.innerHTML = "";
    domWindow.localStorage.clear();
    domWindow.localStorage.setItem("practice_studio_math_input_mode", "plain");
    domWindow.history.replaceState(null, "", "/math/DRL-MTH-TEST-01");
    originalFetch = globalThis.fetch;
  });

  afterEach(async () => {
    if (root) {
      await act(async () => {
        root?.unmount();
      });
      root = null;
    }
    globalThis.fetch = originalFetch;
    (await import("../src/lib/revealClient")).setRevealTotalTimeoutMsForTests(null);
  });

  after(() => {
    domWindow.close();
  });

  it("1. Hung POST /api/reveal in practiceActions must time out and never wedge subsequent actions", async () => {
    const practiceActions = await import("../src/lib/practiceActions");
    let aborted = false;
    const hungFetch = ((_input: RequestInfo | URL, init?: RequestInit) =>
      new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          aborted = true;
          reject(new DOMException("Aborted", "AbortError"));
        });
      })) as typeof fetch;

    const okFetch = (async () =>
      new Response(JSON.stringify({ ok: true }), { status: 200 })) as typeof fetch;

    // If sendPracticeAction lacks timeoutMs support, this race will reject with timeout.
    const firstPromise = (
      practiceActions.sendPracticeAction as (
        drillId: string,
        qid: string,
        action: { action: "hint" | "setup" | "steps" },
        cycleStartedAt?: string | null,
        fetchFn?: typeof fetch,
        timeoutMs?: number
      ) => Promise<unknown>
    )("DRL-MTH-HUNG-01", "Q01", { action: "hint" }, null, hungFetch, 30);

    const firstSettled = await Promise.race([
      firstPromise.then(() => "settled"),
      new Promise<string>((r) => setTimeout(() => r("wedged"), 150)),
    ]);
    assert.equal(firstSettled, "settled", "Hung POST /api/reveal must time out instead of hanging");
    assert.equal(aborted, true, "Timed-out POST /api/reveal must abort fetch signal");

    const secondPromise = (
      practiceActions.sendPracticeAction as (
        drillId: string,
        qid: string,
        action: { action: "hint" | "setup" | "steps" },
        cycleStartedAt?: string | null,
        fetchFn?: typeof fetch,
        timeoutMs?: number
      ) => Promise<{ ok?: boolean } | null>
    )("DRL-MTH-HUNG-01", "Q01", { action: "setup" }, null, okFetch, 100);

    const secondResult = await Promise.race([
      secondPromise,
      new Promise<string>((r) => setTimeout(() => r("wedged"), 150)),
    ]);
    assert.notEqual(secondResult, "wedged", "Subsequent action must not wedge behind timed-out request");
    assert.deepEqual(secondResult, { ok: true });
  });

  it("2. mergeRevealedPatchIntoDrill must reject stale pre-reset patches from an older cycle", async () => {
    const { mergeRevealedPatchIntoDrill } = await import("../src/hooks/useDrill");
    const resetDoc = makeDrillDoc([
      makeProblem("Q01", {
        state: {
          userInput: "",
          score: null,
          divergedStep: null,
          mistakes: [],
          lastCheck: null,
          attempts: [],
          cycleStartedAt: "2026-12-05T10:05:00.000Z",
        },
      }),
    ]);

    const merged = (
      mergeRevealedPatchIntoDrill as (
        prev: DrillDocument | null,
        drillId: string,
        probId: string,
        patch: Partial<Problem>,
        expectedCycleStartedAt?: string | null
      ) => DrillDocument | null
    )(
      resetDoc,
      resetDoc.drillId,
      "Q01",
      { steps: [{ latex: "1/2", explain: "Leaked step" }], display: "\\frac{4}{8}" },
      "2026-12-05T10:00:00.000Z"
    );

    assert.equal(
      merged?.problems[0].steps,
      undefined,
      "Stale reveal from pre-reset cycle must not leak steps into the reset cycle"
    );
    assert.equal(
      merged?.problems[0].display,
      undefined,
      "Stale reveal from pre-reset cycle must not leak display into the reset cycle"
    );
  });

  it("3. MathItemView resets Hint / Setup / Steps when cycleStartedAt changes externally even without prior attempts", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathItemView } = await import("../src/components/math/MathItemView");
    const container = document.getElementById("root")!;
    root = await mountRoot(container);

    const initialProb = makeProblem("Q01", {
      display: "\\frac{4}{8}",
      plainText: "4/8",
    });

    const renderView = async (prob: Problem) => {
      await act(async () => {
        root!.render(
          <MotionProvider>
            <MathItemView
              problem={prob}
              header={<span>Question 1</span>}
              mistakeTags={[]}
              onInputChange={() => {}}
              onCheckAnswer={() => {}}
              onReset={() => {}}
            />
          </MotionProvider>
        );
      });
    };

    await renderView(initialProb);

    const hintBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Hint")
    );
    assert.ok(hintBtn, "Hint button should render");
    await act(async () => {
      hintBtn.click();
    });
    assert.match(container.textContent || "", /Divide numerator and denominator by 4\./);

    const setupBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Show equation set-up")
    );
    assert.ok(setupBtn, "Show equation set-up button should render");
    await act(async () => {
      setupBtn.click();
    });
    assert.match(container.textContent || "", /4\/8/);

    // External reset bumps cycleStartedAt without changing problem.id, lastCheck, or skipped
    const resetProb = makeProblem("Q01", {
      state: {
        ...initialProb.state,
        cycleStartedAt: "2026-12-05T10:05:00.000Z",
      },
    });
    await renderView(resetProb);

    const hideHint = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Hide hint")
    );
    const hideSetup = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Hide equation set-up")
    );
    assert.equal(Boolean(hideHint), false, "Hint disclosure must reset when cycleStartedAt changes");
    assert.equal(Boolean(hideSetup), false, "Equation set-up disclosure must reset when cycleStartedAt changes");
  });

  it("4. Failed or timed-out /api/reveal shows visible error + Retry and never leaves controls disabled", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathWorkspace } = await import("../src/components/math/MathWorkspace");
    const { useDrill } = await import("../src/hooks/useDrill");

    const doc = makeDrillDoc([
      makeProblem("Q01", {
        state: {
          userInput: "1/3",
          score: 0,
          divergedStep: null,
          mistakes: [],
          lastCheck: {
            verdict: "incorrect",
            message: "Not quite.",
            components: [],
            diagnostics: [],
          },
          attempts: [
            { input: "1/3", ts: "2026-12-05T10:01:00.000Z", verdict: "incorrect" },
          ],
          cycleStartedAt: "2026-12-05T10:00:00.000Z",
        },
      }),
    ]);

    let failMode: "fail" | "recover" = "fail";
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/drill")) {
        return new Response(JSON.stringify(doc), { status: 200 });
      }
      if (url === "/api/save-state") {
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.startsWith("/api/reveal")) {
        if (failMode === "fail") {
          return new Response(JSON.stringify({ error: "Server error" }), { status: 500 });
        }
        if (method === "POST") {
          return new Response(JSON.stringify({ ok: true }), { status: 200 });
        }
        if (url.includes("part=display")) {
          return new Response(
            JSON.stringify({ display: "\\frac{4}{8}", plainText: "4/8" }),
            { status: 200 }
          );
        }
        if (url.includes("part=steps")) {
          return new Response(
            JSON.stringify({
              steps: [{ latex: "\\frac{1}{2}", explain: "Divide by 4." }],
              answerDisplay: "\\frac{1}{2}",
              answerPlain: "1/2",
            }),
            { status: 200 }
          );
        }
      }
      return new Response("{}", { status: 404 });
    }) as typeof fetch;

    function Harness() {
      const [, setStatus] = React.useState<{ text: string; type: "pass" | "warn" | "fail" } | null>(null);
      const drill = useDrill({
        triggerAutoSave: () => {},
        saveNow: async () => true,
        setStatus,
      });
      React.useEffect(() => {
        void drill.loadDrill(doc.drillId, "Q01");
        // eslint-disable-next-line react-hooks/exhaustive-deps
      }, []);
      if (!drill.currentDrill) return null;
      const prob = drill.currentDrill.problems[drill.currentProblemIndex];
      return (
        <MotionProvider>
          <MathWorkspace
            problem={prob}
            drillId={drill.currentDrill.drillId}
            index={drill.currentProblemIndex}
            totalQuestions={drill.currentDrill.problems.length}
            mistakeTags={[]}
            onInputChange={(v) => drill.handleInputChange(prob.id, v)}
            onCheckAnswer={(v) => drill.handleCheckAnswer(prob.id, v)}
            onMarkDivergedStep={(s) => drill.handleMarkDivergedStep(prob.id, s)}
            onSetScore={(s) => drill.handleSetScore(prob.id, s)}
            onToggleMistakeTag={(t) => drill.handleToggleMistakeTag(prob.id, t)}
            onMistakeNoteChange={(n) => drill.handleMistakeNoteChange(prob.id, n)}
            onResetProblem={() => drill.handleResetProblem(prob.id)}
            onHintRevealed={() => drill.handleHintRevealed(prob.id)}
            onSetupRevealed={() => drill.handleSetupRevealed(prob.id)}
            onSolutionRevealed={() => drill.handleSolutionRevealed(prob.id)}
            loadingSteps={drill.isStepsLoading?.(prob.id)}
            stepsError={drill.getRevealError?.(prob.id, "steps")}
            onRetrySteps={() => drill.retryReveal?.(prob.id, "steps")}
            loadingSetup={drill.isSetupLoading?.(prob.id)}
            setupError={drill.getRevealError?.(prob.id, "display")}
            onRetrySetup={() => drill.retryReveal?.(prob.id, "display")}
          />
        </MotionProvider>
      );
    }

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(<Harness />);
    });
    await flushTicks(60);

    // Click Show equation set-up while /api/reveal fails
    const setupBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Show equation set-up")
    );
    assert.ok(setupBtn, "Show equation set-up button must be visible");
    await act(async () => {
      setupBtn.click();
    });
    await flushTicks(60);

    assert.equal(setupBtn.disabled, false, "Failed reveal must never leave setup button disabled");
    const setupRetry = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Retry"
    );
    assert.ok(setupRetry, "Failed equation set-up reveal must display a visible Retry button");

    // Click Show steps while /api/reveal fails
    const stepsBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Show steps")
    );
    assert.ok(stepsBtn, "Show steps button must be visible after wrong attempt");
    await act(async () => {
      stepsBtn.click();
    });
    await flushTicks(60);

    assert.equal(stepsBtn.disabled, false, "Failed reveal must never leave Show steps button disabled");
    const retryButtons = Array.from(container.querySelectorAll("button")).filter(
      (b) => b.textContent?.trim() === "Retry"
    );
    assert.equal(retryButtons.length, 2, "Both failed setup and failed steps must show visible Retry actions");

    // Recover and retry steps
    failMode = "recover";
    await act(async () => {
      retryButtons[1].click();
    });
    await flushTicks(60);
    assert.match(container.textContent || "", /Divide by 4\./, "Retrying steps must load and show steps");
  });

  it("4b. Show steps with a hung save never spins forever: it ends in steps within the deadline (aad5fd)", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathWorkspace } = await import("../src/components/math/MathWorkspace");
    const { useDrill } = await import("../src/hooks/useDrill");
    const doc = makeDrillDoc([
      makeProblem("Q01", {
        state: {
          userInput: "1/3", score: 0, divergedStep: null, mistakes: [],
          lastCheck: { verdict: "incorrect", message: "Not quite.", components: [], diagnostics: [] },
          attempts: [{ input: "1/3", ts: "2026-12-05T10:01:00.000Z", verdict: "incorrect" }],
          cycleStartedAt: "2026-12-05T10:00:00.000Z",
        },
      }),
    ]);
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/drill")) return new Response(JSON.stringify(doc), { status: 200 });
      if (url.startsWith("/api/reveal") && method === "POST") return new Response(JSON.stringify({ ok: true }), { status: 200 });
      if (url.includes("part=steps")) {
        return new Response(JSON.stringify({
          steps: [{ latex: "\\frac{1}{2}", explain: "Divide by 4." }],
          answerDisplay: "\\frac{1}{2}", answerPlain: "1/2",
        }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    }) as typeof fetch;
    function Harness() {
      const [, setStatus] = React.useState<{ text: string; type: "pass" | "warn" | "fail" } | null>(null);
      // The progress save never answers (a held save-state request).
      const drill = useDrill({ triggerAutoSave: () => {}, saveNow: () => new Promise<boolean>(() => {}), setStatus });
      React.useEffect(() => { void drill.loadDrill(doc.drillId, "Q01"); }, []); // eslint-disable-line react-hooks/exhaustive-deps
      if (!drill.currentDrill) return null;
      const prob = drill.currentDrill.problems[drill.currentProblemIndex];
      return (
        <MotionProvider>
          <MathWorkspace
            problem={prob} drillId={drill.currentDrill.drillId} index={0}
            totalQuestions={1} mistakeTags={[]}
            onInputChange={(v) => drill.handleInputChange(prob.id, v)}
            onCheckAnswer={(v) => drill.handleCheckAnswer(prob.id, v)}
            onMarkDivergedStep={(st) => drill.handleMarkDivergedStep(prob.id, st)}
            onSetScore={(sc) => drill.handleSetScore(prob.id, sc)}
            onToggleMistakeTag={(t) => drill.handleToggleMistakeTag(prob.id, t)}
            onMistakeNoteChange={(n) => drill.handleMistakeNoteChange(prob.id, n)}
            onResetProblem={() => drill.handleResetProblem(prob.id)}
            onHintRevealed={() => drill.handleHintRevealed(prob.id)}
            onSetupRevealed={() => drill.handleSetupRevealed(prob.id)}
            onSolutionRevealed={() => drill.handleSolutionRevealed(prob.id)}
            loadingSteps={drill.isStepsLoading?.(prob.id)}
            stepsError={drill.getRevealError?.(prob.id, "steps")}
            onRetrySteps={() => drill.retryReveal?.(prob.id, "steps")}
          />
        </MotionProvider>
      );
    }
    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => { root!.render(<Harness />); });
    await flushTicks(60);
    const stepsBtn = Array.from(container.querySelectorAll("button")).find((b) => b.textContent?.includes("Show steps"));
    assert.ok(stepsBtn);
    await act(async () => { stepsBtn.click(); });
    await flushTicks(20);
    assert.match(container.textContent || "", /Loading steps/, "spinner shows while the save is held");
    await act(async () => { await new Promise((r) => setTimeout(r, 8_600)); });
    await flushTicks(60);
    assert.doesNotMatch(container.textContent || "", /Loading steps/, "spinner must end within the deadline");
    assert.match(container.textContent || "", /Divide by 4\./, "steps are shown once the held save times out");
  });

  it("4c. A Show steps action that answers after the ceiling cannot bring the spinner back or block Retry (aad5fd)", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathWorkspace } = await import("../src/components/math/MathWorkspace");
    const { useDrill } = await import("../src/hooks/useDrill");
    const doc = makeDrillDoc([
      makeProblem("Q01", {
        state: {
          userInput: "1/3", score: 0, divergedStep: null, mistakes: [],
          lastCheck: { verdict: "incorrect", message: "Not quite.", components: [], diagnostics: [] },
          attempts: [{ input: "1/3", ts: "2026-12-05T10:01:00.000Z", verdict: "incorrect" }],
          cycleStartedAt: "2026-12-05T10:00:00.000Z",
        },
      }),
    ]);
    const { setRevealTotalTimeoutMsForTests } = await import("../src/lib/revealClient");
    setRevealTotalTimeoutMsForTests(300);
    let stepGets = 0;
    let open!: () => void;
    const gate = new Promise<void>((r) => { open = r; });
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/drill")) return new Response(JSON.stringify(doc), { status: 200 });
      if (url.startsWith("/api/reveal") && method === "POST") {
        await gate;
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.includes("part=steps")) {
        stepGets += 1;
        return new Response(JSON.stringify({
          steps: [{ latex: "\\frac{1}{2}", explain: "Divide by 4." }],
          answerDisplay: "\\frac{1}{2}", answerPlain: "1/2",
        }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    }) as typeof fetch;
    function Harness() {
      const [, setStatus] = React.useState<{ text: string; type: "pass" | "warn" | "fail" } | null>(null);
      
      const drill = useDrill({ triggerAutoSave: () => {}, saveNow: async () => true, setStatus });
      React.useEffect(() => { void drill.loadDrill(doc.drillId, "Q01"); }, []); // eslint-disable-line react-hooks/exhaustive-deps
      if (!drill.currentDrill) return null;
      const prob = drill.currentDrill.problems[drill.currentProblemIndex];
      return (
        <MotionProvider>
          <MathWorkspace
            problem={prob} drillId={drill.currentDrill.drillId} index={0}
            totalQuestions={1} mistakeTags={[]}
            onInputChange={(v) => drill.handleInputChange(prob.id, v)}
            onCheckAnswer={(v) => drill.handleCheckAnswer(prob.id, v)}
            onMarkDivergedStep={(st) => drill.handleMarkDivergedStep(prob.id, st)}
            onSetScore={(sc) => drill.handleSetScore(prob.id, sc)}
            onToggleMistakeTag={(t) => drill.handleToggleMistakeTag(prob.id, t)}
            onMistakeNoteChange={(n) => drill.handleMistakeNoteChange(prob.id, n)}
            onResetProblem={() => drill.handleResetProblem(prob.id)}
            onHintRevealed={() => drill.handleHintRevealed(prob.id)}
            onSetupRevealed={() => drill.handleSetupRevealed(prob.id)}
            onSolutionRevealed={() => drill.handleSolutionRevealed(prob.id)}
            loadingSteps={drill.isStepsLoading?.(prob.id)}
            stepsError={drill.getRevealError?.(prob.id, "steps")}
            onRetrySteps={() => drill.retryReveal?.(prob.id, "steps")}
          />
        </MotionProvider>
      );
    }
    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => { root!.render(<Harness />); });
    await flushTicks(60);
    const stepsBtn = Array.from(container.querySelectorAll("button")).find((b) => b.textContent?.includes("Show steps"));
    assert.ok(stepsBtn);
    await act(async () => { stepsBtn.click(); });
    await flushTicks(20);
    assert.match(container.textContent || "", /Loading steps/, "spinner shows while the action is held");
    await act(async () => { await new Promise((r) => setTimeout(r, 600)); });
    await flushTicks(20);
    assert.doesNotMatch(container.textContent || "", /Loading steps/, "spinner ends at the ceiling");
    assert.ok(
      Array.from(container.querySelectorAll("button")).some((x) => x.textContent?.trim() === "Retry"),
      "an error with Retry is shown"
    );
    // The held action now answers late: the finished reveal must not write status or fetch steps.
    open();
    await act(async () => { await new Promise((r) => setTimeout(r, 100)); });
    await flushTicks(40);
    assert.doesNotMatch(container.textContent || "", /Loading steps/, "no spinner returns after the control settled");
    assert.equal(stepGets, 0, "the late run does not start a steps fetch");
    assert.ok(
      Array.from(container.querySelectorAll("button")).some((x) => x.textContent?.trim() === "Retry"),
      "Retry is still available"
    );
  });

  it("5. Similar variant Hint / Setup / Steps show error + Retry on failed /api/reveal and do not leak loading across tabs", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathWorkspace } = await import("../src/components/math/MathWorkspace");

    const mainProb = makeProblem("Q01", {
      hasVariants: true,
      state: {
        userInput: "1/3",
        score: 0,
        divergedStep: null,
        mistakes: [],
        lastCheck: {
          verdict: "incorrect",
          message: "Not quite.",
          components: [],
          diagnostics: [],
        },
        attempts: [{ input: "1/3", ts: "2026-12-05T10:01:00.000Z", verdict: "incorrect" }],
        similarSlots: ["vtok1", "vtok2"],
        variants: {
          vtok1: {
            role: "try",
            servedAt: "2026-12-05T10:02:00.000Z",
            attempts: [{ input: "1/4", ts: "2026-12-05T10:02:30.000Z", verdict: "incorrect", kind: "variant" }],
            hintsRevealed: 0,
            setupRevealed: false,
            stepsRevealed: false,
            durationMs: 0,
          },
          vtok2: {
            role: "try",
            servedAt: "2026-12-05T10:03:00.000Z",
            attempts: [],
            hintsRevealed: 0,
            setupRevealed: false,
            stepsRevealed: false,
            durationMs: 0,
          },
        },
        cycleStartedAt: "2026-12-05T10:00:00.000Z",
      },
    });

    let hintShouldFail = true;
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/variant") && url.includes("mode=list")) {
        return new Response(
          JSON.stringify({
            unlocked: true,
            tabs: [
              { token: "vtok1", slot: 1, status: "wrong" },
              { token: "vtok2", slot: 2, status: "untried" },
            ],
            exhausted: false,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/variant") && url.includes("mode=open")) {
        const tok = url.includes("vtok2") ? "vtok2" : "vtok1";
        return new Response(
          JSON.stringify({
            mode: "open",
            drillId: "DRL-MTH-TEST-01",
            qid: "Q01",
            token: tok,
            slot: tok === "vtok2" ? 2 : 1,
            total: 2,
            variant: {
              token: tok,
              id: tok,
              level: 1,
              prompt: `Variant ${tok} prompt`,
              answerSpec: { type: "text" },
              hasSetup: true,
              hasHint: true,
            },
            session: {
              attempts: tok === "vtok1"
                ? [{ input: "1/4", ts: "2026-12-05T10:02:30.000Z", verdict: "incorrect", kind: "variant" }]
                : [],
              hintsRevealed: 0,
              setupRevealed: false,
              stepsRevealed: false,
              durationMs: 0,
              servedAt: "2026-12-05T10:02:00.000Z",
            },
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/reveal") && url.includes("part=hint")) {
        if (hintShouldFail) {
          return new Response(JSON.stringify({ error: "Hint failed" }), { status: 500 });
        }
        return new Response(JSON.stringify({ checkpointHint: "Variant hint loaded!" }), {
          status: 200,
        });
      }
      return new Response("{}", { status: 500 });
    }) as typeof fetch;

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(
        <MotionProvider>
          <MathWorkspace
            problem={mainProb}
            drillId="DRL-MTH-TEST-01"
            index={0}
            totalQuestions={1}
            mistakeTags={[]}
            onInputChange={() => {}}
            onCheckAnswer={() => {}}
            onMarkDivergedStep={() => {}}
            onSetScore={() => {}}
            onToggleMistakeTag={() => {}}
            onMistakeNoteChange={() => {}}
            onResetProblem={() => {}}
          />
        </MotionProvider>
      );
    });
    await flushTicks(60);

    // Switch to Similar 1 tab (Radix Tabs activates on mouseDown/click, and AnimatePresence mode="wait" exits over ~100ms)
    const s1Tab = Array.from(container.querySelectorAll('[role="tab"]')).find((el) =>
      el.textContent?.includes("Similar 1")
    ) as HTMLElement | undefined;
    assert.ok(s1Tab, "Similar 1 tab must render");
    await act(async () => {
      s1Tab.dispatchEvent(new window.MouseEvent("mousedown", { bubbles: true, button: 0 }));
      s1Tab.click();
    });
    await flushTicks(220);
    assert.match(container.textContent || "", /Variant vtok1 prompt/, "Similar 1 tab panel must mount");

    // Click Hint on Similar 1 while /api/reveal?part=hint returns 500
    const hintBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Hint")
    );
    assert.ok(hintBtn, "Hint button on Similar 1 must render");
    await act(async () => {
      hintBtn.click();
    });
    await flushTicks(60);

    const retryBtn = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Retry"
    );
    assert.ok(retryBtn, "Failed Similar Hint fetch must show visible error with Retry instead of rendering nothing");

    hintShouldFail = false;
    await act(async () => {
      retryBtn.click();
    });
    await flushTicks(60);
    assert.match(container.textContent || "", /Variant hint loaded!/, "Retrying Hint must load the variant hint");
  });

  it("6. Triggering openSteps() while steps are locked before an attempt says why instead of silent no-op", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathItemView } = await import("../src/components/math/MathItemView");
    const ref = React.createRef<import("../src/components/math/MathItemView").MathItemViewHandle>();

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(
        <MotionProvider>
          <MathItemView
            ref={ref}
            problem={makeProblem("Q01")}
            header={<span>Question 1</span>}
            mistakeTags={[]}
            onInputChange={() => {}}
            onCheckAnswer={() => {}}
            onReset={() => {}}
          />
        </MotionProvider>
      );
    });

    await act(async () => {
      ref.current?.openSteps();
    });

    assert.match(
      container.textContent || "",
      /Steps unlock after you check an answer or skip/i,
      "Locked steps open attempt must explain why instead of silently doing nothing"
    );
  });

  it("7. Navigation sequence: Next, Back, Similar variant, Reset, Skip, then Hint / Setup / Steps all open", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathWorkspace } = await import("../src/components/math/MathWorkspace");
    const { useDrill } = await import("../src/hooks/useDrill");

    let currentCycle = "2026-12-05T10:00:00.000Z";
    const doc = makeDrillDoc([
      makeProblem("Q01", {
        hasVariants: true,
        checkpointHint: "Q01 hint text.",
        state: {
          userInput: "1/3",
          score: 0,
          divergedStep: null,
          mistakes: [],
          lastCheck: { verdict: "incorrect", message: "Try again.", components: [], diagnostics: [] },
          attempts: [{ input: "1/3", ts: "2026-12-05T10:01:00.000Z", verdict: "incorrect" }],
          similarSlots: ["vtok1"],
          variants: {
            vtok1: {
              role: "try",
              servedAt: "2026-12-05T10:02:00.000Z",
              attempts: [],
              hintsRevealed: 0,
              setupRevealed: false,
              stepsRevealed: false,
              durationMs: 0,
            },
          },
          cycleStartedAt: currentCycle,
        },
      }),
      makeProblem("Q02", {
        checkpointHint: "Q02 hint text.",
        display: "2x = 6",
        plainText: "2*x = 6",
      }),
    ]);

    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/drill")) {
        return new Response(JSON.stringify(doc), { status: 200 });
      }
      if (url === "/api/save-state") {
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.includes("/api/variant") && url.includes("mode=list")) {
        return new Response(
          JSON.stringify({
            unlocked: true,
            tabs: [{ token: "vtok1", slot: 1, status: "untried" }],
            exhausted: false,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/variant") && url.includes("mode=open")) {
        return new Response(
          JSON.stringify({
            mode: "open",
            drillId: doc.drillId,
            qid: "Q01",
            token: "vtok1",
            slot: 1,
            total: 1,
            variant: {
              token: "vtok1",
              id: "vtok1",
              level: 1,
              prompt: "Variant Q01 prompt",
              answerSpec: { type: "text" },
              hasSetup: true,
              hasHint: true,
            },
            session: {
              attempts: [],
              hintsRevealed: 0,
              setupRevealed: false,
              stepsRevealed: false,
              durationMs: 0,
              servedAt: "2026-12-05T10:02:00.000Z",
            },
          }),
          { status: 200 }
        );
      }
      if (url === "/api/check-answer" && method === "POST") {
        return new Response(
          JSON.stringify({
            verdict: "incorrect",
            message: "Not quite.",
            components: [],
            diagnostics: [],
          }),
          { status: 200 }
        );
      }
      if (url === "/api/variant" && method === "POST") {
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url === "/api/reveal" && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}")) as { action?: string };
        if (body.action === "reset") {
          currentCycle = "2026-12-05T10:10:00.000Z";
          return new Response(JSON.stringify({ cycleStartedAt: currentCycle }), { status: 200 });
        }
        if (body.action === "skip") {
          return new Response(
            JSON.stringify({ eventId: "evt-skip-1", ts: "2026-12-05T10:11:00.000Z" }),
            { status: 200 }
          );
        }
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.startsWith("/api/reveal") && method === "GET") {
        if (url.includes("part=hint")) {
          return new Response(JSON.stringify({ checkpointHint: "Variant Q01 hint." }), { status: 200 });
        }
        if (url.includes("part=display")) {
          return new Response(
            JSON.stringify({ display: "\\frac{4}{8}", plainText: "4/8" }),
            { status: 200 }
          );
        }
        if (url.includes("part=steps")) {
          return new Response(
            JSON.stringify({
              steps: [{ latex: "\\frac{1}{2}", explain: "Q01 final step." }],
              answerDisplay: "\\frac{1}{2}",
              answerPlain: "1/2",
            }),
            { status: 200 }
          );
        }
      }
      return new Response("{}", { status: 404 });
    }) as typeof fetch;

    function NavHarness() {
      const [, setStatus] = React.useState<{ text: string; type: "pass" | "warn" | "fail" } | null>(null);
      const drill = useDrill({
        triggerAutoSave: () => {},
        saveNow: async () => true,
        setStatus,
      });
      React.useEffect(() => {
        void drill.loadDrill(doc.drillId, "Q01");
        // eslint-disable-next-line react-hooks/exhaustive-deps
      }, []);
      if (!drill.currentDrill) return null;
      const prob = drill.currentDrill.problems[drill.currentProblemIndex];
      return (
        <MotionProvider>
          <MathWorkspace
            key={prob.id}
            problem={prob}
            drillId={drill.currentDrill.drillId}
            index={drill.currentProblemIndex}
            totalQuestions={drill.currentDrill.problems.length}
            mistakeTags={[]}
            onInputChange={(v) => drill.handleInputChange(prob.id, v)}
            onCheckAnswer={(v) => drill.handleCheckAnswer(prob.id, v)}
            onSkip={(opts) => drill.handleSkipProblem(prob.id, opts)}
            onMarkDivergedStep={(s) => drill.handleMarkDivergedStep(prob.id, s)}
            onSetScore={(s) => drill.handleSetScore(prob.id, s)}
            onToggleMistakeTag={(t) => drill.handleToggleMistakeTag(prob.id, t)}
            onMistakeNoteChange={(n) => drill.handleMistakeNoteChange(prob.id, n)}
            onResetProblem={() => drill.handleResetProblem(prob.id)}
            onHintRevealed={() => drill.handleHintRevealed(prob.id)}
            onSetupRevealed={() => drill.handleSetupRevealed(prob.id)}
            onSolutionRevealed={() => drill.handleSolutionRevealed(prob.id)}
            onPrevQuestion={drill.handlePrevQuestion}
            onNextQuestion={drill.handleNextQuestion}
            loadingSetup={drill.isSetupLoading(prob.id)}
            setupError={drill.getRevealError(prob.id, "display")}
            onRetrySetup={() => drill.retryReveal(prob.id, "display")}
            loadingSteps={drill.isStepsLoading(prob.id)}
            stepsError={drill.getRevealError(prob.id, "steps")}
            onRetrySteps={() => drill.retryReveal(prob.id, "steps")}
          />
        </MotionProvider>
      );
    }

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(<NavHarness />);
    });
    await flushTicks(80);

    const clickBtn = async (text: string, exact = false) => {
      const btn = Array.from(container.querySelectorAll("button")).find((b) =>
        exact ? b.textContent?.trim() === text : b.textContent?.includes(text)
      );
      assert.ok(btn, `Expected button "${text}"`);
      await act(async () => {
        btn.click();
      });
    };

    // Next -> Q02
    await clickBtn("Next", true);
    await flushTicks(60);
    assert.match(container.textContent || "", /Question 2 of 2/);

    // Back -> Q01
    await clickBtn("Previous", true);
    await flushTicks(80);
    assert.match(container.textContent || "", /Question 1 of 2/);

    // Switch to Similar 1 variant and open Hint + Set-up + Steps
    const s1Tab = Array.from(container.querySelectorAll('[role="tab"]')).find((el) =>
      el.textContent?.includes("Similar 1")
    ) as HTMLElement | undefined;
    assert.ok(s1Tab, "Similar 1 tab must exist on Q01");
    await act(async () => {
      s1Tab.dispatchEvent(new window.MouseEvent("mousedown", { bubbles: true, button: 0 }));
      s1Tab.click();
    });
    await flushTicks(220);
    assert.match(container.textContent || "", /Variant Q01 prompt/);

    await clickBtn("Hint");
    await flushTicks(60);
    assert.match(container.textContent || "", /Variant Q01 hint\./);

    await clickBtn("Show equation set-up");
    await flushTicks(60);
    assert.match(container.textContent || "", /4\/8/);

    // Submit an answer on Similar 1 so Show steps unlocks per existing reveal rules, then click Show steps
    const simInput = container.querySelector("input[type='text']") as HTMLInputElement | null;
    assert.ok(simInput, "Similar 1 answer input must render");
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
      setter?.call(simInput, "99");
      simInput.dispatchEvent(new window.Event("input", { bubbles: true }));
      simInput.dispatchEvent(new window.Event("change", { bubbles: true }));
    });
    const checkBtn = container.querySelector('button[aria-label="Check answer"]') as HTMLButtonElement | null;
    assert.ok(checkBtn, "Check answer button must render");
    assert.equal(checkBtn.disabled, false, "Check button must enable after input");
    await act(async () => {
      checkBtn.click();
    });
    await flushTicks(80);

    await clickBtn("Show steps");
    await flushTicks(60);
    assert.match(container.textContent || "", /Q01 final step\./);

    // Back to Question 1 tab, then Reset Q01, then Skip Q01, then verify setup & steps open
    const q1Tab = Array.from(container.querySelectorAll('[role="tab"]')).find((el) =>
      el.textContent?.includes("Question 1")
    ) as HTMLElement | undefined;
    assert.ok(q1Tab);
    await act(async () => {
      q1Tab.dispatchEvent(new window.MouseEvent("mousedown", { bubbles: true, button: 0 }));
      q1Tab.click();
    });
    await flushTicks(220);

    await clickBtn("Reset");
    await flushTicks(80);
    assert.doesNotMatch(container.textContent || "", /Q01 final step\./, "Reset must clear steps");

    // Hint & Set-up before attempt after Reset
    await clickBtn("Hint");
    await flushTicks(40);
    assert.match(container.textContent || "", /Q01 hint text\./);

    // Skip Q01 -> auto-reveals set-up and steps
    await clickBtn("Skip");
    await flushTicks(80);
    assert.match(container.textContent || "", /Q01 final step\./, "Skip must reveal steps");
    assert.match(container.textContent || "", /4\/8/, "Skip must reveal equation set-up");
  });

  it("8. Similar variant Setup/Steps errors offer Retry, loading does not leak across tabs, and variant Reset discards stale in-flight reveals", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathWorkspace } = await import("../src/components/math/MathWorkspace");

    const mainProb = makeProblem("Q01", {
      hasVariants: true,
      state: {
        userInput: "1/3",
        score: 0,
        divergedStep: null,
        mistakes: [],
        lastCheck: { verdict: "incorrect", message: "Not quite.", components: [], diagnostics: [] },
        attempts: [{ input: "1/3", ts: "2026-12-05T10:01:00.000Z", verdict: "incorrect" }],
        similarSlots: ["vtok1", "vtok2"],
        variants: {
          vtok1: {
            role: "try",
            servedAt: "2026-12-05T10:02:00.000Z",
            attempts: [{ input: "1/4", ts: "2026-12-05T10:02:30.000Z", verdict: "incorrect", kind: "variant" }],
            hintsRevealed: 0,
            setupRevealed: false,
            stepsRevealed: false,
            durationMs: 0,
          },
          vtok2: {
            role: "try",
            servedAt: "2026-12-05T10:03:00.000Z",
            attempts: [{ input: "1/5", ts: "2026-12-05T10:03:30.000Z", verdict: "incorrect", kind: "variant" }],
            hintsRevealed: 0,
            setupRevealed: false,
            stepsRevealed: false,
            durationMs: 0,
          },
        },
        cycleStartedAt: "2026-12-05T10:00:00.000Z",
      },
    });

    let resolveSlowS1Steps: ((r: Response) => void) | null = null;
    let setupFail = true;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.includes("/api/variant") && url.includes("mode=list")) {
        return new Response(
          JSON.stringify({
            unlocked: true,
            tabs: [
              { token: "vtok1", slot: 1, status: "wrong" },
              { token: "vtok2", slot: 2, status: "wrong" },
            ],
            exhausted: false,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/variant") && url.includes("mode=open")) {
        const tok = url.includes("vtok2") ? "vtok2" : "vtok1";
        return new Response(
          JSON.stringify({
            mode: "open",
            drillId: "DRL-MTH-TEST-01",
            qid: "Q01",
            token: tok,
            slot: tok === "vtok2" ? 2 : 1,
            total: 2,
            variant: {
              token: tok,
              id: tok,
              level: 1,
              prompt: `Variant ${tok} prompt`,
              answerSpec: { type: "text" },
              hasSetup: true,
              hasHint: true,
            },
            session: {
              attempts: [{ input: "1/4", ts: "2026-12-05T10:02:30.000Z", verdict: "incorrect", kind: "variant" }],
              hintsRevealed: 0,
              setupRevealed: false,
              stepsRevealed: false,
              durationMs: 0,
              servedAt: "2026-12-05T10:02:00.000Z",
            },
          }),
          { status: 200 }
        );
      }
      if (url === "/api/check-answer" && method === "POST") {
        return new Response(
          JSON.stringify({
            verdict: "incorrect",
            message: "Not quite.",
            components: [],
            diagnostics: [],
          }),
          { status: 200 }
        );
      }
      if (url === "/api/variant" && method === "POST") {
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.startsWith("/api/reveal") && url.includes("part=display")) {
        if (setupFail) {
          return new Response(JSON.stringify({ error: "Setup failed" }), { status: 500 });
        }
        return new Response(JSON.stringify({ display: "2x=4", plainText: "2*x=4" }), { status: 200 });
      }
      if (url.startsWith("/api/reveal") && url.includes("part=steps") && url.includes("vtok1")) {
        return new Promise<Response>((resolve) => {
          resolveSlowS1Steps = resolve;
        });
      }
      return new Response("{}", { status: 500 });
    }) as typeof fetch;

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(
        <MotionProvider>
          <MathWorkspace
            problem={mainProb}
            drillId="DRL-MTH-TEST-01"
            index={0}
            totalQuestions={1}
            mistakeTags={[]}
            onInputChange={() => {}}
            onCheckAnswer={() => {}}
            onMarkDivergedStep={() => {}}
            onSetScore={() => {}}
            onToggleMistakeTag={() => {}}
            onMistakeNoteChange={() => {}}
            onResetProblem={() => {}}
          />
        </MotionProvider>
      );
    });
    await flushTicks(80);

    const selectTab = async (label: string) => {
      const tab = Array.from(container.querySelectorAll('[role="tab"]')).find((el) =>
        el.textContent?.includes(label)
      ) as HTMLElement | undefined;
      assert.ok(tab, `Expected tab ${label}`);
      await act(async () => {
        tab.dispatchEvent(new window.MouseEvent("mousedown", { bubbles: true, button: 0 }));
        tab.click();
      });
      await flushTicks(220);
    };

    await selectTab("Similar 1");

    // Setup fails -> Retry -> recovers
    const setupBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Show equation set-up")
    )!;
    await act(async () => {
      setupBtn.click();
    });
    await flushTicks(60);
    const retrySetup = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Retry"
    );
    assert.ok(retrySetup, "Failed variant setup must show Retry");
    setupFail = false;
    await act(async () => {
      retrySetup.click();
    });
    await flushTicks(60);
    assert.match(container.textContent || "", /2\*x=4/);

    // Trigger slow steps fetch on Similar 1, then switch to Similar 2 while in flight
    const stepsBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Show steps")
    )!;
    await act(async () => {
      stepsBtn.click();
    });
    await flushTicks(40);
    assert.match(container.textContent || "", /Loading steps…/);

    await selectTab("Similar 2");
    assert.doesNotMatch(
      container.textContent || "",
      /Loading steps…/,
      "Similar 1 loadingSteps must never leak onto Similar 2"
    );

    // Switch back to Similar 1, Reset Similar 1, then resolve the pre-reset slow steps response
    await selectTab("Similar 1");
    const resetBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Reset")
    )!;
    await act(async () => {
      resetBtn.click();
    });
    await flushTicks(40);

    resolveSlowS1Steps!(
      new Response(
        JSON.stringify({
          steps: [{ latex: "x = 2", explain: "Stale pre-reset step" }],
          answerDisplay: "2",
          answerPlain: "2",
        }),
        { status: 200 }
      )
    );
    await flushTicks(60);
    assert.doesNotMatch(
      container.textContent || "",
      /Stale pre-reset step/,
      "Stale in-flight reveal from before Similar Reset must not leak into reset variant"
    );
  });

  it("9. executeSaveAndRevealDetailed handles slow, failed, and hung /api/reveal cleanly", async () => {
    const { executeSaveAndRevealDetailed } = await import("../src/hooks/useDrill");
    const doc = makeDrillDoc([makeProblem("Q01")]);

    // Slow (succeeds under timeout)
    const slowFetch = (async () => {
      await new Promise((r) => setTimeout(r, 25));
      return new Response(
        JSON.stringify({ display: "2x=4", plainText: "2*x=4" }),
        { status: 200 }
      );
    }) as typeof fetch;
    const slowRes = await executeSaveAndRevealDetailed(
      doc,
      "Q01",
      ["display"],
      slowFetch,
      async () => true,
      200
    );
    assert.equal(slowRes.timedOut, false);
    assert.equal(slowRes.patch.plainText, "2*x=4");
    assert.equal(slowRes.errors.display, undefined);

    // Failed (HTTP 500)
    const failFetch = (async () =>
      new Response(JSON.stringify({ error: "Reveal unavailable" }), { status: 500 })) as typeof fetch;
    const failRes = await executeSaveAndRevealDetailed(
      doc,
      "Q01",
      ["steps"],
      failFetch,
      async () => true,
      200
    );
    assert.equal(failRes.timedOut, false);
    assert.equal(failRes.errors.steps, "Couldn't load steps. Try again.");

    // Hung (aborted at 30ms timeout)
    let aborted = false;
    const hungFetch = ((_url: RequestInfo | URL, init?: RequestInit) =>
      new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          aborted = true;
          reject(new DOMException("Aborted", "AbortError"));
        });
      })) as typeof fetch;
    const hungRes = await executeSaveAndRevealDetailed(
      doc,
      "Q01",
      ["display"],
      hungFetch,
      async () => true,
      30
    );
    assert.equal(aborted, true);
    assert.equal(hungRes.timedOut, true);
    assert.match(hungRes.errors.display || "", /timed out/i);
  });

  it("10. DailyReviewPage shows visible error + Retry when /api/reveal fails and calls ensureReviewCycle on steps reveal", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { DailyReviewPage } = await import("../src/components/review/DailyReviewPage");
    const { SearchParamsContext } = await import(
      "next/dist/shared/lib/hooks-client-context.shared-runtime"
    );

    const reviewDoc = makeDrillDoc([
      makeProblem("Q01", {
        checkpointHint: "Review hint.",
      }),
    ]);

    let failSteps = true;
    let startReviewCalls = 0;
    let stepsPostCalls = 0;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/review-items")) {
        return new Response(
          JSON.stringify({
            today: "2026-12-05",
            totalDue: 1,
            nextDueDate: "2026-12-06",
            unitTitles: { "MTH-T01-C04-U01": "Fractions" },
            items: [
              {
                drillId: reviewDoc.drillId,
                qid: "Q01",
                unitCode: "MTH-T01-C04-U01",
                subject: "MTH",
                reviewStage: 1,
                lastReviewed: "2026-12-01",
                nextReview: "2026-12-05",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/drill")) {
        return new Response(JSON.stringify(reviewDoc), { status: 200 });
      }
      if (url === "/api/reveal" && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}")) as { action?: string };
        if (body.action === "start-review") {
          startReviewCalls += 1;
          return new Response(
            JSON.stringify({ cycleStartedAt: "2026-12-05T12:00:00.000Z" }),
            { status: 200 }
          );
        }
        if (body.action === "skip") {
          return new Response(
            JSON.stringify({ eventId: "evt-rev-skip", ts: "2026-12-05T12:01:00.000Z" }),
            { status: 200 }
          );
        }
        if (body.action === "steps") {
          stepsPostCalls += 1;
          return new Response(JSON.stringify({ ok: true }), { status: 200 });
        }
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url === "/api/review-items" && method === "POST") {
        return new Response(
          JSON.stringify({
            outcome: { correct: false, moved: "down", level: 1, dueDate: "2026-12-06" },
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/reveal") && method === "GET") {
        if (url.includes("part=steps")) {
          if (failSteps) {
            return new Response(JSON.stringify({ error: "Review steps unavailable" }), {
              status: 500,
            });
          }
          return new Response(
            JSON.stringify({
              steps: [{ latex: "\\frac{1}{2}", explain: "Review step loaded." }],
              answerDisplay: "\\frac{1}{2}",
              answerPlain: "1/2",
            }),
            { status: 200 }
          );
        }
        return new Response(JSON.stringify({ display: "4/8", plainText: "4/8" }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(
        <SearchParamsContext.Provider value={new URLSearchParams()}>
          <MotionProvider>
            <DailyReviewPage />
          </MotionProvider>
        </SearchParamsContext.Provider>
      );
    });
    await flushTicks(100);

    // Skip in Daily Review (steps stay closed until learner clicks "Show steps")
    const skipBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Skip")
    )!;
    assert.ok(skipBtn, "Skip button must render in Daily Review");
    await act(async () => {
      skipBtn.click();
    });
    await flushTicks(100);

    const showStepsBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Show steps")
    )!;
    assert.ok(showStepsBtn, "Show steps must be visible after Skip in Daily Review");
    await act(async () => {
      showStepsBtn.click();
    });
    await flushTicks(80);

    assert.equal(startReviewCalls, 1, "Show steps must use the cycle already earned by Skip");
    assert.equal(stepsPostCalls, 1, "Steps action recorded once");
    assert.match(container.textContent || "", /Couldn.t load steps/);

    const retryBtn = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Retry"
    )!;
    assert.ok(retryBtn, "Retry button must render on failed Daily Review steps reveal");

    failSteps = false;
    await act(async () => {
      retryBtn.click();
    });
    await flushTicks(80);

    assert.match(container.textContent || "", /Review step loaded\./);
    assert.equal(
      stepsPostCalls,
      1,
      "Retrying GET /api/reveal after POST steps succeeded must not double-record steps action"
    );
  });

  function createTempRouteFixture() {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "learningos-assist-rev1-"));
    const dataDir = path.join(tmp, "data");
    const progressDir = path.join(tmp, "progress");
    const variantsDir = path.join(tmp, "variants");
    const unitCode = "MTH-T01-C04-U01";
    const drillId = "DRL-MTH-T01-C04-U01-98";
    fs.mkdirSync(path.join(dataDir, unitCode), { recursive: true });
    fs.mkdirSync(progressDir, { recursive: true });
    fs.mkdirSync(variantsDir, { recursive: true });

    fs.writeFileSync(
      path.join(dataDir, unitCode, `${drillId}.json`),
      JSON.stringify({
        drillId,
        unitCode,
        subject: "MATH",
        mistakeTags: [{ id: "sign-error", label: "Sign error" }],
        problems: [
          {
            id: "Q01",
            templateKey: "tpl-frac",
            archetypeKey: "tpl-frac",
            level: 1,
            prompt: "Simplify 4/8",
            answerSpec: { type: "text" },
            answerPlain: "1/2",
            answerDisplay: "\\frac{1}{2}",
            checkpointHint: "Divide top and bottom by 4.",
            display: "4/8 = ?",
            plainText: "4/8",
            hasSetup: true,
            hasHint: true,
            steps: [{ latex: "\\frac{4}{8} = \\frac{1}{2}", explain: "Divide by 4." }],
          },
          {
            id: "Q02",
            templateKey: "tpl-frac",
            archetypeKey: "tpl-frac",
            level: 1,
            prompt: "Simplify 6/8",
            answerSpec: { type: "text" },
            answerPlain: "3/4",
            answerDisplay: "\\frac{3}{4}",
            checkpointHint: "Divide top and bottom by 2.",
            display: "6/8 = ?",
            plainText: "6/8",
            hasSetup: true,
            hasHint: true,
            steps: [{ latex: "\\frac{6}{8} = \\frac{3}{4}", explain: "Divide by 2." }],
          },
        ],
      })
    );

    fs.writeFileSync(
      path.join(variantsDir, `${unitCode}.json`),
      JSON.stringify({
        unitCode,
        variants: [
          {
            variantId: "VAR-TEST-01",
            parentDrillId: drillId,
            parentProblemId: "Q01",
            archetypeKey: "tpl-frac",
            level: 1,
            prompt: "Simplify 2/4",
            answerPlain: "1/2",
            answerDisplay: "\\frac{1}{2}",
            checkpointHint: "Divide top and bottom by 2.",
            display: "2/4 = ?",
            plainText: "2/4",
            steps: [{ latex: "\\frac{2}{4} = \\frac{1}{2}", explain: "Divide by 2." }],
            answerSpec: { type: "number", value: "1/2", accepted: ["1/2"] },
          },
        ],
      })
    );

    const prev = {
      LEARNINGOS_ROOT: process.env.LEARNINGOS_ROOT,
      PROGRESS_DIR: process.env.PROGRESS_DIR,
      DRILLS_DATA_DIR: process.env.DRILLS_DATA_DIR,
      VARIANTS_DIR: process.env.VARIANTS_DIR,
    };
    process.env.LEARNINGOS_ROOT = tmp;
    process.env.PROGRESS_DIR = progressDir;
    process.env.DRILLS_DATA_DIR = dataDir;
    process.env.VARIANTS_DIR = variantsDir;

    const cleanup = () => {
      for (const [k, v] of Object.entries(prev)) {
        if (v === undefined) delete process.env[k];
        else process.env[k] = v;
      }
      fs.rmSync(tmp, { recursive: true, force: true });
    };

    return { tmp, dataDir, progressDir, variantsDir, unitCode, drillId, cleanup };
  }

  it("11. Similar Steps delivered after client timeout and Reset cannot unlock the reset variant", async () => {
    const fx = createTempRouteFixture();
    try {
      const routes = await assistRoutes(fx.drillId);
      const { executeSimilarStepsReveal } = await import("../src/hooks/useSimilarTabs");
      const cycle = await routes.reset(null);
      await routes.revealPost({ action: "skip", cycleStartedAt: cycle });
      const open = await routes.variantPost({ action: "open-next" });
      assert.equal(open.status, 200);
      const { token, session } = await open.json();
      await routes.variantPost({ action: "skip", variantToken: token });
      const delayed = delayRoute(routes.variantPostRequest);
      const result = await executeSimilarStepsReveal({
        drillId: fx.drillId,
        qid: "Q01",
        token,
        generation: session.generation,
        existing: makeProblem("Q01"),
        fetchFn: delayed.fetch,
        timeoutMs: 20,
      });
      assert.match(result.error || "", /timed out/i);
      assert.equal(routes.state().variants?.[token].stepsRevealed, false);
      const reset = await routes.variantPost({
        action: "reset", variantToken: token, generation: session.generation,
      });
      assert.equal(reset.status, 200);
      assert.equal((await delayed.deliver()).status, 409);
      const record = routes.state().variants?.[token];
      assert.equal(record?.attempts.length, 0);
      assert.equal(record?.stepsRevealed, false);
      assert.equal((await routes.variantReveal(token, "steps")).status, 403);
    } finally {
      fx.cleanup();
    }
  });

  it("12a. Original Hint and Steps commit after timeout and retry without counting or timestamping again", async () => {
    const fx = createTempRouteFixture();
    try {
      const routes = await assistRoutes(fx.drillId);
      const { sendPracticeActionDetailed } = await import("../src/lib/practiceActions");
      const cycle = await routes.reset(null);
      const action = async (part: "hint" | "steps") => {
        const delayed = delayRoute(routes.revealPostRequest);
        const send = (fetchFn: typeof fetch) =>
          sendPracticeActionDetailed(fx.drillId, "Q01", { action: part }, cycle, fetchFn, 20);
        assert.equal((await send(delayed.fetch)).timedOut, true);
        assert.equal((await delayed.deliver()).status, 200);
        const committed = routes.state();
        // The actual client retry must reuse the ID from the timed-out request.
        const firstId = (JSON.parse(delayed.body()) as { operationId?: string }).operationId;
        const retry = await send(async (input, init) => {
          const retryBody = JSON.parse(String(init?.body)) as { operationId?: string };
          assert.equal(retryBody.operationId, firstId);
          return routes.revealPostRequest(input, init);
        });
        assert.equal(retry.ok, true);
        assert.equal(routes.state().hintsRevealed, committed.hintsRevealed);
        assert.equal(routes.state().reviewStepsRevealedAt, committed.reviewStepsRevealedAt);
        assert.ok(firstId, "The request must carry an operation ID");
      };
      await action("hint");
      assert.equal(routes.state().hintsRevealed, 1);
      await routes.revealPost({ action: "skip", cycleStartedAt: cycle });
      await action("steps");
      assert.ok(routes.state().reviewStepsRevealedAt);
    } finally {
      fx.cleanup();
    }
  });

  it("12b. Similar Hint commits after timeout, deduplicates Retry and rejects a GET delivered after Reset", async () => {
    const fx = createTempRouteFixture();
    try {
      const routes = await assistRoutes(fx.drillId);
      const { fetchRevealJson } = await import("../src/lib/revealClient");
      const cycle = await routes.reset(null);
      await routes.revealPost({ action: "skip", cycleStartedAt: cycle });
      const { token, session } = await (await routes.variantPost({ action: "open-next" })).json();
      const url = routes.variantRevealUrl(token, "hint") +
        `&generation=${session.generation ?? 1}&opId=hint-retry`;
      const delayed = delayRoute(routes.revealGetRequest);
      assert.equal((await fetchRevealJson(url, { fetchFn: delayed.fetch, timeoutMs: 20 })).timedOut, true);
      assert.equal((await delayed.deliver()).status, 200);
      assert.equal((await routes.revealGetRequest(url)).status, 200);
      assert.equal(routes.state().variants?.[token].hintsRevealed, 1);
      const late = delayRoute(routes.revealGetRequest);
      assert.equal((await fetchRevealJson(url, { fetchFn: late.fetch, timeoutMs: 20 })).timedOut, true);
      assert.equal((await routes.variantPost({
        action: "reset", variantToken: token, generation: session.generation,
      })).status, 200);
      assert.equal((await late.deliver()).status, 409);
      assert.equal(routes.state().variants?.[token].hintsRevealed, 0);
    } finally {
      fx.cleanup();
    }
  });

  it("12c. Reset and Reset all delivered after timeout cannot move a newer acknowledged Reset and Skip", async () => {
    const fx = createTempRouteFixture();
    try {
      const routes = await assistRoutes(fx.drillId);
      const { sendPracticeActionDetailed } = await import("../src/lib/practiceActions");
      const oldCycle = await routes.reset(null);
      const reset = delayRoute(routes.revealPostRequest);
      const resetAll = delayRoute(routes.revealPostRequest);
      assert.equal((await sendPracticeActionDetailed(
        fx.drillId, "Q01", { action: "reset" }, oldCycle, reset.fetch, 20,
      )).timedOut, true);
      assert.equal((await sendPracticeActionDetailed(
        fx.drillId, "", { action: "reset-all", problemCycles: { Q01: oldCycle, Q02: null } },
        null, resetAll.fetch, 20,
      )).timedOut, true);
      const newCycle = await routes.reset(oldCycle);
      assert.equal((await routes.revealPost({ action: "skip", cycleStartedAt: newCycle })).status, 200);
      assert.equal((await reset.deliver()).status, 409);
      assert.equal((await resetAll.deliver()).status, 409);
      assert.equal(routes.state().cycleStartedAt, newCycle);
      assert.equal(routes.state().skipped, true);
    } finally {
      fx.cleanup();
    }
  });

  it("Similar Skip auto-reveals Steps and a later correct check records assisted evidence", async () => {
    const fx = createTempRouteFixture();
    try {
      fs.symlinkSync(path.resolve(process.cwd(), "../math_engine"), path.join(fx.tmp, "math_engine"), "dir");
      const routes = await assistRoutes(fx.drillId);
      const { useSimilarTabs } = await import("../src/hooks/useSimilarTabs");
      const cycle = await routes.reset(null);
      await routes.revealPost({ action: "skip", cycleStartedAt: cycle });
      const { token } = await (await routes.variantPost({ action: "open-next" })).json();
      const problem = makeProblem("Q01", { hasVariants: true, state: routes.state() });
      domWindow.history.replaceState(null, "", "/math/" + fx.drillId + "?tab=s1");
      globalThis.fetch = routes.fetch;
      let live: ReturnType<typeof useSimilarTabs>;
      function Harness() {
        live = useSimilarTabs({ drillId: fx.drillId, problem, questionNumber: 1 });
        return null;
      }
      root = await mountRoot(document.getElementById("root")!);
      await act(async () => root!.render(<Harness />));
      assert.equal(live!.activeSimilarToken, token);
      assert.equal((await routes.variantReveal(token, "steps")).status, 403);
      await act(async () => { await live!.handleSimilarSkip(); });
      await flushTicks();
      assert.ok(live!.activeSimilarProblem?.steps?.length);
      await act(async () => { await live!.handleSimilarCheckAnswer("1/2"); });
      const saved = routes.state().variants?.[token];
      assert.equal(saved?.attempts.at(-1)?.verdict, "correct");
      assert.equal(saved?.attempts.at(-1)?.solutionRevealed, true);
      assert.equal(saved?.stepsRevealed, true);
      assert.deepEqual(saved?.recordedOpIds, ["steps"]);
    } finally {
      fx.cleanup();
    }
  });

  for (const action of ["reset", "reset-all"] as const) {
    it(`A late ${action} is replayed and the drill adopts the saved cycle without a refresh`, async () => {
      const fx = createTempRouteFixture();
      const realTimeout = globalThis.setTimeout;
      try {
        const routes = await assistRoutes(fx.drillId);
        const { useDrill } = await import("../src/hooks/useDrill");
        const initialCycle = await routes.reset(null);
        await routes.revealPost({ action: "skip", cycleStartedAt: initialCycle });
        const delayed = delayRoute(routes.revealPostRequest);
        const resetBodies: Array<{ operationId?: string }> = [];
        let recoveryReads = 0;
        globalThis.fetch = async (input, init) => {
          if (String(input).startsWith("/api/drill")) recoveryReads++;
          if (String(input) === "/api/reveal" && init?.method === "POST") {
            const body = JSON.parse(String(init.body));
            if (body.action === action) {
              resetBodies.push(body);
              if (resetBodies.length === 1) return delayed.fetch(input, init);
            }
          }
          return routes.fetch(input, init);
        };
        globalThis.setTimeout = ((cb, ms, ...args) =>
          realTimeout(cb, ms === 8_000 ? 25 : ms, ...args)) as typeof setTimeout;
        let live: ReturnType<typeof useDrill>;
        function Harness() {
          live = useDrill({ triggerAutoSave: () => {}, saveNow: async () => true, setStatus: () => {} });
          return null;
        }
        root = await mountRoot(document.getElementById("root")!);
        await act(async () => root!.render(<Harness />));
        await act(async () => { await live!.loadDrill(fx.drillId); });
        const reset = () => action === "reset" ? live!.handleResetProblem("Q01") : live!.handleResetAll();
        await act(async () => { assert.equal(await reset(), false); });
        assert.ok(recoveryReads > 1, "The timeout should trigger a saved-state read");
        assert.equal(routes.state().cycleStartedAt, initialCycle);
        assert.equal((await delayed.deliver()).status, 200);
        const committedCycle = routes.state().cycleStartedAt;
        await act(async () => { assert.equal(await reset(), true); });
        assert.ok(resetBodies[0].operationId);
        assert.equal(resetBodies[1].operationId, resetBodies[0].operationId);
        assert.equal(routes.state().cycleStartedAt, committedCycle);
        assert.equal(live!.getLatestDrill()?.problems[0].state.cycleStartedAt, committedCycle);
        if (action === "reset-all") {
          assert.equal(live!.getLatestDrill()?.problems[1].state.cycleStartedAt, committedCycle);
        }
        await act(async () => {
          await live!.handleHintRevealed("Q01");
          await live!.handleSetupRevealed("Q01");
          await live!.handleSkipProblem("Q01");
        });
        assert.equal(routes.state().hintsRevealed, 1);
        assert.equal(routes.state().setupRevealedBeforeAnswer, true);
        assert.equal(routes.state().skipped, true);
      } finally {
        globalThis.setTimeout = realTimeout;
        fx.cleanup();
      }
    });
  }

  it("A timed-out Reset that committed keeps notes typed before it, and the next save carries them", async () => {
    const fx = createTempRouteFixture();
    const realTimeout = globalThis.setTimeout;
    try {
      const routes = await assistRoutes(fx.drillId);
      const { useDrill } = await import("../src/hooks/useDrill");
      const initialCycle = await routes.reset(null);
      await routes.revealPost({ action: "skip", cycleStartedAt: initialCycle });
      const delayed = delayRoute(routes.revealPostRequest);
      let resetCalls = 0;
      globalThis.fetch = async (input, init) => {
        if (String(input) === "/api/reveal" && init?.method === "POST" &&
            JSON.parse(String(init.body)).action === "reset" && ++resetCalls === 1) {
          return delayed.fetch(input, init);
        }
        return routes.fetch(input, init);
      };
      globalThis.setTimeout = ((cb, ms, ...args) =>
        realTimeout(cb, ms === 8_000 ? 25 : ms, ...args)) as typeof setTimeout;
      let live: ReturnType<typeof useDrill>;
      function Harness() {
        live = useDrill({ triggerAutoSave: () => {}, saveNow: async () => true, setStatus: () => {} });
        return null;
      }
      root = await mountRoot(document.getElementById("root")!);
      await act(async () => root!.render(<Harness />));
      await act(async () => { await live!.loadDrill(fx.drillId); });
      await act(async () => {
        live!.handleMistakeNoteChange("Q01", "typed mistake note");
        live!.handleRevisitNoteChange("Q01", "typed revisit note");
      });
      await act(async () => { assert.equal(await live!.handleResetProblem("Q01"), false); });
      assert.equal((await delayed.deliver()).status, 200);
      await act(async () => { assert.equal(await live!.handleResetProblem("Q01"), true); });
      const state = live!.getLatestDrill()!.problems[0].state;
      assert.notEqual(state.cycleStartedAt, initialCycle);
      assert.equal(state.mistakeNote, "typed mistake note");
      assert.equal(state.revisitNote, "typed revisit note");
      // Autosave writes the latest in-memory document, so this is what gets saved next.
      assert.equal(live!.getLatestDrill()!.problems[0].state.mistakeNote, "typed mistake note");
    } finally {
      globalThis.setTimeout = realTimeout;
      fx.cleanup();
    }
  });

  it("a late manual duration acknowledgement cannot overwrite a Reset cycle or its timer", async () => {
    const fx = createTempRouteFixture();
    const realTimeout = globalThis.setTimeout;
    try {
      const routes = await assistRoutes(fx.drillId);
      const { useDrill } = await import("../src/hooks/useDrill");
      const initialCycle = await routes.reset(null);
      const delayed = delayRoute(routes.revealPostRequest);
      let delayedOnce = false;
      globalThis.fetch = async (input, init) => {
        if (!delayedOnce && String(input) === "/api/reveal" && init?.method === "POST" &&
            JSON.parse(String(init.body)).action === "set-duration") {
          delayedOnce = true;
          return delayed.fetch(input, init);
        }
        return routes.fetch(input, init);
      };
      globalThis.setTimeout = ((cb, ms, ...args) => realTimeout(cb, ms === 8_000 ? 25 : ms, ...args)) as typeof setTimeout;
      let live: ReturnType<typeof useDrill>;
      function Harness() { live = useDrill({ triggerAutoSave: () => {}, saveNow: async () => true, setStatus: () => {} }); return null; }
      root = await mountRoot(document.getElementById("root")!);
      await act(async () => root!.render(<Harness />));
      await act(async () => { await live!.loadDrill(fx.drillId); });
      const editPromise = live!.handleEditQuestionTimer("Q01", 1_800_000);
      await flushTicks(40);
      assert.equal((await live!.handleResetProblem("Q01")), true);
      const resetCycle = live!.getLatestDrill()!.problems[0].state.cycleStartedAt;
      assert.notEqual(resetCycle, initialCycle);
      assert.equal((await delayed.deliver()).status, 409);
      assert.equal((await editPromise).ok, false);
      const state = live!.getLatestDrill()!.problems[0].state;
      assert.equal(state.cycleStartedAt, resetCycle);
      assert.notEqual(state.durationMs, 1_800_000);
    } finally {
      globalThis.setTimeout = realTimeout;
      fx.cleanup();
    }
  });

  it("Daily Review retries a timed-out Reset and uses the committed review cycle", async () => {
    const fx = createTempRouteFixture();
    const realTimeout = globalThis.setTimeout;
    try {
      const routes = await assistRoutes(fx.drillId);
      const { normalizeReviewDate, addDays, writeReviewItemsStore } = await import("../src/lib/reviewItems");
      const { MotionProvider } = await import("../src/components/motion/MotionProvider");
      const { DailyReviewPage } = await import("../src/components/review/DailyReviewPage");
      const { SearchParamsContext } = await import("next/dist/shared/lib/hooks-client-context.shared-runtime");
      const today = normalizeReviewDate();
      writeReviewItemsStore({
        [`${fx.drillId}/Q01`]: {
          drillId: fx.drillId, unitCode: fx.unitCode, qid: "Q01", subject: "MTH", level: 2,
          lastReviewed: addDays(today, -1), dueDate: today, commonTrapTag: null,
          archetypeKey: null, revisitNote: null,
        },
      });
      const delayed = delayRoute(routes.revealPostRequest);
      let resetRequests = 0;
      const confirm = domWindow.confirm;
      domWindow.confirm = () => true;
      globalThis.fetch = async (input, init) => {
        if (String(input) === "/api/reveal" && init?.method === "POST" &&
            JSON.parse(String(init.body)).action === "reset-review" && ++resetRequests === 1) {
          return delayed.fetch(input, init);
        }
        return routes.fetch(input, init);
      };
      globalThis.setTimeout = ((cb, ms, ...args) =>
        realTimeout(cb, ms === 8_000 ? 25 : ms, ...args)) as typeof setTimeout;
      const container = document.getElementById("root")!;
      root = await mountRoot(container);
      await act(async () => root!.render(
        <SearchParamsContext.Provider value={new URLSearchParams()}>
          <MotionProvider><DailyReviewPage /></MotionProvider>
        </SearchParamsContext.Provider>
      ));
      await flushTicks();
      const click = async (label: RegExp) => {
        const button = [...container.querySelectorAll("button")].find((b) => label.test(b.textContent || ""));
        assert.ok(button, `Missing button ${label}`);
        await act(async () => button.click());
        await flushTicks();
      };
      try {
        await click(/Skip/);
        assert.equal(routes.state().skipped, true);
        await click(/^Reset$/);
        assert.equal((await delayed.deliver()).status, 200);
        const committed = routes.state().cycleStartedAt;
        await click(/^Reset$/);
        assert.equal(resetRequests, 2);
        assert.equal(routes.state().cycleStartedAt, committed);
        assert.doesNotMatch(container.textContent || "", /(^|\s)Skipped(\s|$)/);
        await click(/^Hint$/);
        await click(/Show equation set-up/);
        await click(/Skip/);
        assert.equal(routes.state().hintsRevealed, 1);
        assert.equal(routes.state().setupRevealedBeforeAnswer, true);
        assert.equal(routes.state().skipped, true);
      } finally {
        domWindow.confirm = confirm;
      }
    } finally {
      globalThis.setTimeout = realTimeout;
      fx.cleanup();
    }
  });

  it("The first Similar Hint in a rolled-over cycle ignores prior-cycle operation IDs", async () => {
    const fx = createTempRouteFixture();
    try {
      const routes = await assistRoutes(fx.drillId);
      const { mutateProblemState } = await import("../src/lib/progress");
      const oldCycle = await routes.reset(null);
      await routes.revealPost({ action: "skip", cycleStartedAt: oldCycle });
      const { token, session } = await (await routes.variantPost({ action: "open-next" })).json();
      const url = routes.variantRevealUrl(token, "hint") + `&generation=${session.generation}&opId=hint`;
      assert.equal((await routes.revealGetRequest(url)).status, 200);
      const cycle = await routes.reset(oldCycle);
      await routes.revealPost({ action: "skip", cycleStartedAt: cycle });
      // A legacy session can belong to the new cycle by attempt time while its servedAt is older.
      mutateProblemState(fx.drillId, fx.unitCode, "Q01", (state) => {
        const record = state.variants![token];
        state.similarSlots = [token];
        record.attempts = [...record.attempts, { input: "test", verdict: "incorrect", kind: "variant", ts: cycle }];
        record.hintsRevealed = 2;
      });
      const response = await routes.revealGetRequest(url);
      assert.equal(response.status, 200);
      assert.equal(routes.state().variants?.[token].generation, session.generation + 1);
      assert.equal(routes.state().variants?.[token].hintsRevealed, 1);
    } finally {
      fx.cleanup();
    }
  });

  it("13. P2: DailyReviewPage keeps Equation set-up open when adopting provisional cycle, and closes only on real Reset", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { DailyReviewPage } = await import("../src/components/review/DailyReviewPage");
    const { SearchParamsContext } = await import(
      "next/dist/shared/lib/hooks-client-context.shared-runtime"
    );

    const reviewDoc = makeDrillDoc([
      makeProblem("Q01", {
        hasSetup: true,
        state: {
          userInput: "",
          score: null,
          divergedStep: null,
          mistakes: [],
          lastCheck: null,
          attempts: [],
          // Provisional cycle from /api/drill?review=1
          cycleStartedAt: "2026-12-05T11:59:00.000Z",
        },
      }),
    ]);

    let cycleCounter = 0;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/review-items") && method === "GET") {
        return new Response(
          JSON.stringify({
            today: "2026-12-05",
            totalDue: 1,
            nextDueDate: "2026-12-05",
            unitTitles: { "MTH-T01-C04-U01": "Fractions" },
            items: [
              {
                drillId: reviewDoc.drillId,
                qid: "Q01",
                unitCode: "MTH-T01-C04-U01",
                subject: "MTH",
                reviewStage: 1,
                lastReviewed: "2026-12-01",
                nextReview: "2026-12-05",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/drill")) {
        return new Response(JSON.stringify(reviewDoc), { status: 200 });
      }
      if (url === "/api/reveal" && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}")) as { action?: string };
        if (body.action === "start-review") {
          return new Response(
            JSON.stringify({ cycleStartedAt: "2026-12-05T12:00:00.000Z" }),
            { status: 200 }
          );
        }
        if (body.action === "skip") {
          return Response.json({ eventId: "skip-1", ts: "2026-12-05T12:00:01.000Z" });
        }
        if (body.action === "reset-review") {
          cycleCounter += 1;
          return new Response(
            JSON.stringify({ cycleStartedAt: `2026-12-05T12:0${cycleCounter}:00.000Z` }),
            { status: 200 }
          );
        }
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.startsWith("/api/reveal") && method === "GET") {
        return new Response(
          JSON.stringify({ display: "\\frac{4}{8} = ?", plainText: "4/8" }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(
        <SearchParamsContext.Provider
          value={
            new URLSearchParams()
          }
        >
          <MotionProvider>
            <DailyReviewPage />
          </MotionProvider>
        </SearchParamsContext.Provider>
      );
    });
    await flushTicks(100);

    const setupBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Show equation set-up")
    )!;
    assert.ok(setupBtn, "Show equation set-up button must render");
    await act(async () => {
      setupBtn.click();
    });
    await flushTicks(100);

    assert.match(
      container.textContent || "",
      /Hide equation set-up/,
      "Equation set-up disclosure must stay open on the very click that adopts the server cycle"
    );
    assert.match(container.textContent || "", /4\/8/);

    const skip = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Skip")
    );
    assert.ok(skip);
    await act(async () => skip.click());
    await flushTicks(60);
    // Reset is available after Skip.
    const resetBtn = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Reset"
    )!;
    assert.ok(resetBtn);
    await act(async () => {
      resetBtn.click();
    });
    await flushTicks(100);
    assert.doesNotMatch(
      container.textContent || "",
      /Hide equation set-up/,
      "Real Reset in Daily Review must close equation set-up"
    );
  });

  it("14. P2: DailyReviewPage shows check result immediately when /api/reveal hangs and offers Retry after the deadline", async (t) => {
    const { executeReviewItemCheck } = await import("../src/lib/reviewSession");
    const { createTelemetryTimerState } = await import("../src/lib/telemetryTimer");
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { DailyReviewPage } = await import("../src/components/review/DailyReviewPage");
    const { SearchParamsContext } = await import(
      "next/dist/shared/lib/hooks-client-context.shared-runtime"
    );

    // 1) Direct executeReviewItemCheck with hung /api/reveal must settle under deadline
    const doc = makeDrillDoc([makeProblem("Q01")]);
    const hungRevealFetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/check-answer") {
        return new Response(
          JSON.stringify({
            verdict: "correct",
            message: "Correct!",
            components: [],
            diagnostics: [],
            eventId: "evt-1",
            ts: "2026-12-05T12:00:01.000Z",
          }),
          { status: 200 }
        );
      }
      if (url === "/api/review-items") {
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.startsWith("/api/reveal")) {
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () =>
            reject(new DOMException("Aborted", "AbortError"))
          );
        });
      }
      return new Response("{}", { status: 404 });
    }) as typeof fetch;

    const timer = createTelemetryTimerState("DRL-MTH-TEST-01/Q01", true, false, 1_000);
    const outcomePromise = (
      executeReviewItemCheck as (params: Record<string, unknown>) => Promise<{
        result: { verdict: string };
        revealErrors?: Record<string, string>;
      } | null>
    )({
      drillDoc: doc,
      item: {
        drillId: doc.drillId,
        qid: "Q01",
        unitCode: doc.unitCode,
        subject: "MATH",
        level: 1,
        dueDate: "2026-12-05",
        lastReviewed: "2026-12-01",
        commonTrapTag: null,
        revisitNote: "",
      },
      inputVal: "1/2",
      hintsUsed: 0,
      timerState: timer,
      now: 5_000,
      today: "2026-12-05",
      fetchFn: hungRevealFetch,
      timeoutMs: 40,
    });

    const settled = await Promise.race([
      outcomePromise,
      new Promise<string>((r) => setTimeout(() => r("hung"), 200)),
    ]);
    assert.notEqual(settled, "hung", "executeReviewItemCheck must not hang when /api/reveal hangs");
    assert.equal((settled as { result: { verdict: string } }).result.verdict, "correct");

    // 2) In DailyReviewPage UI, hung /api/reveal after correct check must let result reach UI immediately
    const realTimeout = globalThis.setTimeout;
    t.mock.method(globalThis, "setTimeout", (callback: () => void, delay?: number) =>
      realTimeout(callback, delay === 8_000 ? 1_000 : delay));
    let failOrHangSteps = true;
    let stepsGets = 0;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/review-items") && method === "GET") {
        return new Response(
          JSON.stringify({
            today: "2026-12-05",
            totalDue: 1,
            nextDueDate: "2026-12-05",
            unitTitles: { "MTH-T01-C04-U01": "Fractions" },
            items: [
              {
                drillId: doc.drillId,
                qid: "Q01",
                unitCode: "MTH-T01-C04-U01",
                subject: "MTH",
                reviewStage: 1,
                lastReviewed: "2026-12-01",
                nextReview: "2026-12-05",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/drill")) {
        return new Response(JSON.stringify(doc), { status: 200 });
      }
      if (url === "/api/reveal" && method === "POST") {
        return new Response(
          JSON.stringify({ cycleStartedAt: "2026-12-05T12:00:00.000Z" }),
          { status: 200 }
        );
      }
      if (url === "/api/check-answer") {
        return new Response(
          JSON.stringify({
            verdict: "correct",
            message: "Correct!",
            components: [],
            diagnostics: [],
            eventId: "evt-2",
            ts: "2026-12-05T12:00:01.000Z",
          }),
          { status: 200 }
        );
      }
      if (url === "/api/review-items" && method === "POST") {
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.startsWith("/api/reveal") && method === "GET") {
        if (!url.includes("part=steps")) return Response.json({ display: "4/8" });
        stepsGets += 1;
        if (failOrHangSteps) return new Promise<Response>(() => {});
        return Response.json({ steps: [{ latex: "1/2", explain: "Retry recovered the steps." }] });
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(
        <SearchParamsContext.Provider
          value={
            new URLSearchParams()
          }
        >
          <MotionProvider>
            <DailyReviewPage />
          </MotionProvider>
        </SearchParamsContext.Provider>
      );
    });
    await flushTicks(100);

    const input = container.querySelector("input") as HTMLInputElement;
    assert.ok(input);
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(
        window.HTMLInputElement.prototype,
        "value"
      )?.set;
      setter?.call(input, "1/2");
      input.dispatchEvent(new window.Event("input", { bubbles: true }));
    });
    const checkBtn = container.querySelector('button[aria-label*="Check"]') as HTMLButtonElement;
    assert.ok(checkBtn);
    await act(async () => {
      checkBtn.click();
    });
    await flushTicks(120);

    assert.match(
      container.textContent || "",
      /Correct · next in/,
      "Recorded check result must appear immediately even while /api/reveal is hung"
    );
    assert.match(
      container.textContent || "",
      /Loading steps…|Loading equation set-up…/,
      "Manual/auto reveal loading indicator must show while bounded reveal runs"
    );
    assert.equal(stepsGets, 1);
    await flushTicks(1_000);
    assert.match(container.textContent || "", /Request timed out/);
    const retry = Array.from(container.querySelectorAll("button")).find((b) => b.textContent?.trim() === "Retry");
    assert.ok(retry, "The automatic reveal must make a hung request retryable");
    failOrHangSteps = false;
    await act(async () => retry.click());
    await flushTicks(60);
    assert.equal(stepsGets, 2);
    assert.match(container.textContent || "", /Retry recovered the steps/);
  });

  it("15. P2: fetchRevealJson bounds body reading under one deadline, errors on invalid JSON, and Retry spam sends 1 GET", async () => {
    const { fetchRevealJson } = await import("../src/lib/revealClient");
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathWorkspace } = await import("../src/components/math/MathWorkspace");
    const { useDrill } = await import("../src/hooks/useDrill");

    // 1) Hung response body (headers resolve immediately, body never settles, ignores abort)
    const hungBodyFetch = (async () => {
      return {
        ok: true,
        status: 200,
        text: () => new Promise<string>(() => {}),
        json: () => new Promise<unknown>(() => {}),
      } as unknown as Response;
    }) as typeof fetch;

    const hungRes = await Promise.race([
      fetchRevealJson("/api/reveal", { fetchFn: hungBodyFetch, timeoutMs: 40 }),
      new Promise<string>((r) => setTimeout(() => r("wedged"), 200)),
    ]);
    assert.notEqual(hungRes, "wedged", "Deadline must cover body reading even when abort is ignored");
    assert.equal((hungRes as { ok: boolean }).ok, false);
    assert.equal((hungRes as { timedOut: boolean }).timedOut, true);
    assert.equal((hungRes as { data: unknown }).data, null);

    // 2) JSON parse failure on 200 must return ok: false, data: null, error != null
    const badJsonFetch = (async () => new Response("{broken-json", { status: 200 })) as typeof fetch;
    const parseRes = await fetchRevealJson("/api/reveal", {
      fetchFn: badJsonFetch,
      timeoutMs: 200,
    });
    assert.equal(parseRes.ok, false, "Parse failure must never return ok: true");
    assert.equal(parseRes.data, null);
    assert.equal(parseRes.timedOut, false);
    assert.ok(parseRes.error, "Parse failure must produce a visible error message");

    // 3) Retry spam: 8 clicks before next render send only 1 additional GET /api/reveal
    const doc = makeDrillDoc([
      makeProblem("Q01", {
        state: {
          userInput: "1/3",
          score: 0,
          divergedStep: null,
          mistakes: [],
          lastCheck: {
            verdict: "incorrect",
            message: "Not quite.",
            components: [],
            diagnostics: [],
          },
          attempts: [{ input: "1/3", ts: "2026-12-05T10:01:00.000Z", verdict: "incorrect" }],
          cycleStartedAt: "2026-12-05T10:00:00.000Z",
        },
      }),
    ]);

    let phase: "fail" | "slow" = "fail";
    let getStepsCount = 0;
    let resolveSlowGet: ((r: Response) => void) | null = null;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/drill")) return new Response(JSON.stringify(doc), { status: 200 });
      if (url === "/api/save-state") return new Response(JSON.stringify({ ok: true }), { status: 200 });
      if (url === "/api/reveal" && method === "POST") {
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.startsWith("/api/reveal") && method === "GET" && url.includes("part=steps")) {
        getStepsCount += 1;
        if (phase === "fail") {
          return new Response(JSON.stringify({ error: "Transient error" }), { status: 500 });
        }
        return new Promise<Response>((resolve) => {
          resolveSlowGet = resolve;
        });
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;

    function SpamHarness() {
      const [, setStatus] = React.useState<{ text: string; type: "pass" | "warn" | "fail" } | null>(null);
      const drill = useDrill({ triggerAutoSave: () => {}, saveNow: async () => true, setStatus });
      React.useEffect(() => {
        void drill.loadDrill(doc.drillId);
        // eslint-disable-next-line react-hooks/exhaustive-deps
      }, []);
      if (!drill.currentDrill) return null;
      const prob = drill.currentDrill.problems[0];
      return (
        <MotionProvider>
          <MathWorkspace
            problem={prob}
            drillId={drill.currentDrill.drillId}
            index={0}
            totalQuestions={1}
            mistakeTags={[]}
            onInputChange={() => {}}
            onCheckAnswer={() => {}}
            onMarkDivergedStep={() => {}}
            onSetScore={() => {}}
            onToggleMistakeTag={() => {}}
            onMistakeNoteChange={() => {}}
            onResetProblem={() => void drill.handleResetProblem(prob.id)}
            onSolutionRevealed={() => void drill.handleSolutionRevealed(prob.id)}
            loadingSteps={drill.isStepsLoading(prob.id)}
            stepsError={drill.getRevealError(prob.id, "steps")}
            onRetrySteps={() => void drill.retryReveal(prob.id, "steps")}
          />
        </MotionProvider>
      );
    }

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(<SpamHarness />);
    });
    await flushTicks(80);

    const showSteps = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Show steps")
    )!;
    await act(async () => {
      showSteps.click();
    });
    await flushTicks(60);
    assert.equal(getStepsCount, 1);

    const retryBtn = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Retry"
    )!;
    assert.ok(retryBtn);
    phase = "slow";
    getStepsCount = 0;

    // 8 synchronous Retry clicks before React re-renders
    await act(async () => {
      for (let i = 0; i < 8; i += 1) {
        retryBtn.click();
      }
    });
    await flushTicks(60);
    assert.equal(getStepsCount, 1, "Eight Retry clicks in one render batch must send only 1 GET");
    assert.ok(resolveSlowGet);
    (resolveSlowGet as (response: Response) => void)(new Response(JSON.stringify({ steps: [{ latex: "1/2", explain: "Done" }] }), { status: 200 }));
    await flushTicks(60);
  });

  it("16. P2: Client writes recheck live cycle after await, DailyReview preserves edits, Reset-all shares queue, PRG ref uses live values", async () => {
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { CodeDashboard } = await import("../src/components/code/CodeDashboard");
    const { DailyReviewPage } = await import("../src/components/review/DailyReviewPage");
    const { SearchParamsContext } = await import(
      "next/dist/shared/lib/hooks-client-context.shared-runtime"
    );

    // 1) PRG CodeDashboard reference guard uses live cycle/problem refs, not stale render closure
    let resolveRefGet: ((r: Response) => void) | null = null;
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("part=solution")) {
        return new Promise<Response>((resolve) => {
          resolveRefGet = resolve;
        });
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;

    const passProblem = (cycle: string): Problem => ({
      id: "Q01",
      templateKey: "prg-tpl",
      level: 1,
      levelLabel: "Level 1",
      category: "Functions",
      checkpointHint: "",
      prompt: "Write add(a, b).",
      answerSpec: { type: "text" },
      mainFile: "solution.py",
      workspaceFile: "drills/workspace/DRL-PRG-1/solution.py",
      state: {
        userInput: "",
        score: 1,
        divergedStep: null,
        mistakes: [],
        cycleStartedAt: cycle,
        reviews: [
          {
            at: "2026-12-05T10:00:00.000Z",
            attempt: 1,
            codeHash: "abc",
            code: "def add(a,b): return a+b",
            tests: { passed: 1, total: 1, failed: [] },
            lint: [],
            typecheck: [],
            findings: [],
            verdict: "pass",
            explain: null,
          },
        ],
      },
    });

    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(
        <MotionProvider>
          <CodeDashboard
            problem={passProblem("2026-12-05T10:00:00.000Z")}
            drillId="DRL-PRG-1"
            index={0}
            mistakeTags={[]}
            onInputChange={() => {}}
            onCheckAnswer={() => {}}
            onMarkDivergedStep={() => {}}
            onSetScore={() => {}}
            onToggleMistakeTag={() => {}}
            onMistakeNoteChange={() => {}}
            onResetProblem={() => {}}
          />
        </MotionProvider>
      );
    });
    const refBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Reference")
    )!;
    assert.ok(refBtn);
    await act(async () => {
      refBtn.click();
    });
    await flushTicks(30);

    // Reset cycle while Reference GET is in flight (new cycle has NO review pass, and even if pass existed, stale Q01 ref must not populate)
    await act(async () => {
      root!.render(
        <MotionProvider>
          <CodeDashboard
            problem={{
              ...passProblem("2026-12-05T10:05:00.000Z"),
              state: {
                ...passProblem("2026-12-05T10:05:00.000Z").state,
                reviews: [
                  {
                    at: "2026-12-05T10:05:01.000Z",
                    attempt: 1,
                    codeHash: "def",
                    code: "def add(a,b): return a+b",
                    tests: { passed: 1, total: 1, failed: [] },
                    lint: [],
                    typecheck: [],
                    findings: [],
                    verdict: "pass",
                    explain: null,
                  },
                ],
              },
            }}
            drillId="DRL-PRG-1"
            index={0}
            mistakeTags={[]}
            onInputChange={() => {}}
            onCheckAnswer={() => {}}
            onMarkDivergedStep={() => {}}
            onSetScore={() => {}}
            onToggleMistakeTag={() => {}}
            onMistakeNoteChange={() => {}}
            onResetProblem={() => {}}
          />
        </MotionProvider>
      );
    });

    // Resolve stale Reference GET from old cycle -> must NOT populate new cycle
    resolveRefGet!(new Response(JSON.stringify({ solutionCode: "STALE_OLD_CYCLE_SOLUTION" }), { status: 200 }));
    await flushTicks(60);
    const refBtn2 = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Reference")
    )!;
    const previousRequest = resolveRefGet;
    await act(async () => refBtn2.click());
    await flushTicks(30);
    assert.doesNotMatch(container.textContent || "", /STALE_OLD_CYCLE_SOLUTION/);
    assert.notEqual(resolveRefGet, previousRequest, "Opening Reference in the new cycle must fetch a fresh payload");
    resolveRefGet!(Response.json({ solutionCode: "FRESH_REFERENCE_FOR_TEST" }));
    await flushTicks(40);
    assert.match(container.textContent || "", /FRESH_REFERENCE_FOR_TEST/);

    // 2) DailyReviewPage preserves concurrent userInput typed while Setup POST is in flight
    const revDoc = makeDrillDoc([makeProblem("Q01")]);
    let resolveSetupPost: ((r: Response) => void) | null = null;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || "GET").toUpperCase();
      if (url.startsWith("/api/review-items") && method === "GET") {
        return new Response(
          JSON.stringify({
            today: "2026-12-05",
            totalDue: 1,
            nextDueDate: "2026-12-05",
            unitTitles: { "MTH-T01-C04-U01": "Fractions" },
            items: [
              {
                drillId: revDoc.drillId,
                qid: "Q01",
                unitCode: "MTH-T01-C04-U01",
                subject: "MTH",
                reviewStage: 1,
                lastReviewed: "2026-12-01",
                nextReview: "2026-12-05",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/drill")) return new Response(JSON.stringify(revDoc), { status: 200 });
      if (url === "/api/reveal" && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}")) as { action?: string };
        if (body.action === "start-review") {
          return new Response(
            JSON.stringify({ cycleStartedAt: "2026-12-05T12:00:00.000Z" }),
            { status: 200 }
          );
        }
        if (body.action === "setup") {
          return new Promise<Response>((resolve) => {
            resolveSetupPost = resolve;
          });
        }
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }
      if (url.startsWith("/api/reveal") && method === "GET") {
        return new Response(JSON.stringify({ display: "4/8", plainText: "4/8" }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;

    await act(async () => {
      root!.render(
        <SearchParamsContext.Provider
          value={
            new URLSearchParams()
          }
        >
          <MotionProvider>
            <DailyReviewPage />
          </MotionProvider>
        </SearchParamsContext.Provider>
      );
    });
    await flushTicks(100);

    const setupBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Show equation set-up")
    )!;
    await act(async () => {
      setupBtn.click();
    });
    await flushTicks(40);

    // Learner types answer draft while Setup POST is still in flight
    const input = container.querySelector("input") as HTMLInputElement;
    assert.ok(input);
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(
        window.HTMLInputElement.prototype,
        "value"
      )?.set;
      setter?.call(input, "1/2-draft");
      input.dispatchEvent(new window.Event("input", { bubbles: true }));
    });
    await flushTicks(20);
    assert.equal(input.value, "1/2-draft");

    resolveSetupPost!(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    await flushTicks(80);
    assert.equal(
      (container.querySelector("input") as HTMLInputElement).value,
      "1/2-draft",
      "DailyReviewPage must patch only setup fields and never clobber concurrent userInput"
    );

    // 3) practiceActions reset-all shares ordering with per-problem queue
    const practiceActions = await import("../src/lib/practiceActions");
    const callOrder: string[] = [];
    let releaseFirstAction: ((r: Response) => void) | null = null;
    const queueFetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body || "{}")) as { action?: string };
      callOrder.push(`start:${body.action}`);
      if (body.action === "hint") {
        return new Promise<Response>((resolve) => {
          releaseFirstAction = resolve;
        });
      }
      return new Response(
        JSON.stringify({ ok: true, cycleStartedAt: "2026-12-05T13:00:00.000Z" }),
        { status: 200 }
      );
    }) as typeof fetch;

    const pHint = practiceActions.sendPracticeActionDetailed(
      "DRL-QUEUE-1",
      "Q01",
      { action: "hint" },
      null,
      queueFetch,
      500
    );
    const pResetAll = practiceActions.sendPracticeActionDetailed(
      "DRL-QUEUE-1",
      "",
      { action: "reset-all" },
      null,
      queueFetch,
      500
    );
    await new Promise((r) => setTimeout(r, 20));
    assert.deepEqual(
      callOrder,
      ["start:hint"],
      "reset-all must wait for pending per-problem action on the same drill"
    );
    releaseFirstAction!(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    await Promise.all([pHint, pResetAll]);
    assert.deepEqual(callOrder, ["start:hint", "start:reset-all"]);

    // And per-problem waitForPracticeAction / action waits for pending reset-all on the same drill
    const order2: string[] = [];
    let releaseResetAll: ((r: Response) => void) | null = null;
    const queueFetch2 = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body || "{}")) as { action?: string };
      order2.push(`start:${body.action}`);
      if (body.action === "reset-all") {
        return new Promise<Response>((resolve) => {
          releaseResetAll = resolve;
        });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    }) as typeof fetch;
    const pRA2 = practiceActions.sendPracticeActionDetailed(
      "DRL-QUEUE-2",
      "",
      { action: "reset-all" },
      null,
      queueFetch2,
      500
    );
    const pHint2 = practiceActions.sendPracticeActionDetailed(
      "DRL-QUEUE-2",
      "Q01",
      { action: "hint" },
      null,
      queueFetch2,
      500
    );
    await new Promise((r) => setTimeout(r, 20));
    assert.deepEqual(
      order2,
      ["start:reset-all"],
      "Per-problem action must wait for pending reset-all on the same drill"
    );
    releaseResetAll!(
      new Response(JSON.stringify({ cycleStartedAt: "2026-12-05T13:01:00.000Z" }), { status: 200 })
    );
    await Promise.all([pRA2, pHint2]);
    assert.deepEqual(order2, ["start:reset-all", "start:hint"]);
  });

  it("16b. A late original Setup or Steps acknowledgement cannot mark help in a new cycle", async () => {
    const { useDrill } = await import("../src/hooks/useDrill");
    let live: ReturnType<typeof useDrill>;
    let settlePost: ((response: Response) => void) | undefined;
    let gets = 0;
    globalThis.fetch = async (_url, init) => {
      if (init?.method === "POST") {
        return new Promise<Response>((resolve) => { settlePost = resolve; });
      }
      gets += 1;
      return Response.json({ display: "test setup", steps: [{ explain: "test steps" }] });
    };

    function Harness() {
      live = useDrill({ triggerAutoSave: () => {}, saveNow: async () => true, setStatus: () => {} });
      return null;
    }
    root = await mountRoot(document.getElementById("root")!);
    await act(async () => root!.render(<Harness />));

    const before = makeProblem("Q01");
    const after = { ...before.state, cycleStartedAt: "2026-12-05T11:00:00.000Z", userInput: "new draft" };
    for (const part of ["display", "steps"] as const) {
      const old = part === "display" ? before : {
        ...before,
        state: {
          ...before.state,
          attempts: [{ input: "test", ts: "2026-12-05T10:01:00.000Z", verdict: "incorrect" as const }],
        },
      };
      await act(async () => live.setCurrentDrill(makeDrillDoc([old])));
      let pending: Promise<void>;
      settlePost = undefined;
      await act(async () => {
        pending = part === "display" ? live.handleSetupRevealed("Q01") : live.handleSolutionRevealed("Q01");
      });
      assert.ok(settlePost, "Original help must have issued a write before Reset");
      await act(async () => live.setCurrentDrill(makeDrillDoc([{ ...before, state: after }])));
      await act(async () => {
        settlePost!(Response.json({ ok: true }));
        await pending!;
      });
      assert.deepEqual(live!.getLatestDrill()?.problems[0].state, after);
      assert.equal(gets, 0);
    }
  });

  it("17. P3: logRevealFailure / fetchRevealJson logs fixed reason codes only, never server or exception text", async () => {
    const { fetchRevealJson } = await import("../src/lib/revealClient");
    const logged: Array<Record<string, unknown>> = [];
    const origWarn = console.warn;
    console.warn = ((tag: unknown, payload: unknown) => {
      if (tag === "[assist-reveal]" && payload && typeof payload === "object") {
        logged.push(payload as Record<string, unknown>);
      }
    }) as typeof console.warn;

    try {
      await fetchRevealJson("/api/reveal", {
        fetchFn: (async () =>
          new Response(JSON.stringify({ error: "SECRET_4XX_MARKER" }), { status: 403 })) as typeof fetch,
        logContext: { action: "reveal", part: "steps", drillId: "D1", qid: "Q1" },
      });
      await fetchRevealJson("/api/reveal", {
        fetchFn: (async () =>
          new Response(JSON.stringify({ error: "SECRET_5XX_MARKER" }), { status: 500 })) as typeof fetch,
        logContext: { action: "reveal", part: "steps", drillId: "D1", qid: "Q1" },
      });
      await fetchRevealJson("/api/reveal", {
        fetchFn: (async () => {
          throw new Error("SECRET_EXCEPTION_MARKER");
        }) as typeof fetch,
        logContext: { action: "reveal", part: "steps", drillId: "D1", qid: "Q1" },
      });
      await fetchRevealJson("/api/reveal", {
        fetchFn: (async () => new Response("not-json", { status: 200 })) as typeof fetch,
        logContext: { action: "reveal", part: "steps", drillId: "D1", qid: "Q1" },
      });
      await fetchRevealJson("/api/reveal", {
        timeoutMs: 20,
        fetchFn: (() => new Promise<Response>(() => {})) as typeof fetch,
        logContext: { action: "reveal", part: "steps", drillId: "D1", qid: "Q1" },
      });

      assert.deepEqual(
        logged.map((e) => e.reason),
        ["http_4xx", "http_5xx", "network", "parse", "timeout"]
      );
      const serialized = JSON.stringify(logged);
      assert.doesNotMatch(serialized, /SECRET_4XX_MARKER|SECRET_5XX_MARKER|SECRET_EXCEPTION_MARKER/);
    } finally {
      console.warn = origWarn;
    }
  });

  it("18. P3: Lock copy matches substantive-check rule, Show steps tooltip removed, no Retry when locked, AssistErrorNotice uses warningTone", async () => {
    const { renderToStaticMarkup } = await import("react-dom/server");
    const { MotionProvider } = await import("../src/components/motion/MotionProvider");
    const { MathItemView } = await import("../src/components/math/MathItemView");
    const { ProblemAssistSection } = await import(
      "../src/components/workspace/ProblemAssistSection"
    );
    const uiNotice = await import("../src/components/ui/AssistErrorNotice");
    const { warningTone, statusTone } = await import("../src/lib/statusTone");

    // 1) Shared AssistErrorNotice uses warningTone, not statusTone.wrong
    const noticeHtml = renderToStaticMarkup(
      <uiNotice.AssistErrorNotice message="Request timed out." onRetry={() => {}} />
    );
    for (const cls of warningTone.softCard.split(" ")) {
      assert.ok(noticeHtml.includes(cls), `AssistErrorNotice must include warningTone class ${cls}`);
    }
    assert.ok(!noticeHtml.includes(statusTone.wrong.softCard), "Must not use wrong-answer softCard");
    assert.ok(!noticeHtml.includes(statusTone.wrong.text), "Must not use wrong-answer icon colour");

    // 2) Outdated Show steps tooltip removed
    const assistHtml = renderToStaticMarkup(
      <ProblemAssistSection
        problem={makeProblem("Q01")}
        hasAttempt={false}
        showHint={false}
        onToggleHint={() => {}}
        showSolution={false}
        onToggleSolution={() => {}}
        onReset={() => {}}
      />
    );
    assert.doesNotMatch(
      assistHtml,
      /title="Opening before checking counts as assisted"[^>]*>[\s\S]*Show steps/,
      "Outdated Show steps tooltip must be removed"
    );

    // 3) Locked notice after invalid input / before attempt has accurate copy and NO Retry button
    const ref = React.createRef<import("../src/components/math/MathItemView").MathItemViewHandle>();
    const invalidAttemptProb = makeProblem("Q01", {
      state: {
        userInput: "??",
        score: null,
        divergedStep: null,
        mistakes: [],
        lastCheck: { verdict: "invalid input", message: "Check syntax", components: [], diagnostics: [] },
        attempts: [{ input: "??", ts: "2026-12-05T10:01:00.000Z", verdict: "invalid input" }],
        cycleStartedAt: "2026-12-05T10:00:00.000Z",
      },
    });
    const container = document.getElementById("root")!;
    root = await mountRoot(container);
    await act(async () => {
      root!.render(
        <MotionProvider>
          <MathItemView
            ref={ref}
            problem={invalidAttemptProb}
            header={<span>Question 1</span>}
            mistakeTags={[]}
            onInputChange={() => {}}
            onCheckAnswer={() => {}}
            onReset={() => {}}
            onRetrySteps={() => {}}
          />
        </MotionProvider>
      );
    });
    await act(async () => {
      ref.current?.openSteps();
    });
    const txt = container.textContent || "";
    assert.match(txt, /after you check an answer or skip/i);
    assert.match(txt, /invalid input/i, "Lock copy must state invalid input does not count");
    const retryButtons = Array.from(container.querySelectorAll("button")).filter(
      (b) => b.textContent?.trim() === "Retry"
    );
    assert.equal(retryButtons.length, 0, "Locked notice must never offer Retry");
  });
});
