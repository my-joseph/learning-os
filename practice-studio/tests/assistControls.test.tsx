import assert from "node:assert/strict";
import { after, afterEach, beforeEach, describe, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import type { Root } from "react-dom/client";
import type { DrillDocument, Problem } from "../src/types/drill";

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
    assert.equal(failRes.errors.steps, "Reveal unavailable");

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
        <SearchParamsContext.Provider value={new URLSearchParams() as unknown as import("next/dist/shared/lib/hooks-client-context.shared-runtime").SearchParamsContext extends React.Context<infer T> ? T : never}>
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

    assert.ok(startReviewCalls >= 1, "Daily Review must ensure review cycle");
    assert.equal(stepsPostCalls, 1, "Steps action recorded once");
    assert.match(container.textContent || "", /Review steps unavailable/);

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
});
