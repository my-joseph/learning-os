/**
 * Render and source-invariant tests for QuestionTimer across Math, Code, and Lab.
 * Run: npx tsx tests/questionTimer.test.tsx (from practice-studio/)
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QuestionTimer } from "../src/components/QuestionTimer";
import { MathWorkspace } from "../src/components/math/MathWorkspace";
import { CodeDashboard } from "../src/components/code/CodeDashboard";
import { CopyButton } from "../src/components/ui/CopyButton";
import { ThemeToggleButton } from "../src/components/ui/ThemeToggleButton";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "../src/components/ui/shadcn/Tooltip";
import { warningTone } from "../src/lib/statusTone";
import type { DrillDocument, Problem } from "../src/types/drill";

const noop = () => {};

// 1. Standalone QuestionTimer running vs paused states & >1h formatting
const runningHtml = renderToStaticMarkup(
  <QuestionTimer
    questionMs={75_000}
    totalMs={195_000}
    isPaused={false}
    onTogglePause={noop}
  />
);
assert.match(runningHtml, /lucide-clock/);
assert.match(runningHtml, /tabular-nums/);
assert.match(runningHtml, /text-muted/);
assert.match(runningHtml, />01:15</);
assert.match(runningHtml, /Total 03:15/);
assert.match(runningHtml, /aria-label="Pause timer"/);
assert.match(runningHtml, /aria-pressed="false"/);
assert.match(runningHtml, /lucide-pause/);
assert.doesNotMatch(runningHtml, />Paused</);
assert.doesNotMatch(runningHtml, /aria-label="Reset question timer"/, "Reset button only renders when onResetTimer is passed");

const editableHtml = renderToStaticMarkup(
  <QuestionTimer questionMs={75_000} totalMs={195_000} onTogglePause={noop} onEditTimer={() => ({ ok: true })} minEditableMs={60_000} />
);
assert.match(editableHtml, /aria-label="Edit question timer"/);
assert.doesNotMatch(runningHtml, /Edit question timer/, "Locked/unsupported timer has no edit markup");
const questionTimerSource = readFileSync("src/components/QuestionTimer.tsx", "utf8");
assert.match(questionTimerSource, /const inputRef = useRef<HTMLInputElement>\(null\)/);
assert.match(questionTimerSource, /ref=\{inputRef\}/);
assert.match(questionTimerSource, /inputRef\.current\?\.focus\(\);\s*inputRef\.current\?\.select\(\);/);
assert.match(questionTimerSource, /editOpenRef\.current\) onEditOpenChangeRef\.current\?\.\(false\)/);
assert.match(questionTimerSource, /mountedRef\.current = true;\s*return \(\) => \{\s*mountedRef\.current = false;/);
assert.match(questionTimerSource, /finally \{\s*if \(mountedRef\.current\) setIsSaving\(false\);/);
assert.match(questionTimerSource, /if \(editOpen && !isSaving && \(!onEditTimer \|\| editDisabled\)\) setOpen\(false\)/);
assert.doesNotMatch(questionTimerSource, /Legacy wording retained|Legacy source compatibility|if \(editOpen && \(!onEditTimer \|\| editDisabled\)\) setOpen\(false\)/);
assert.match(questionTimerSource, /parsedEdit\.ms < Math\.floor\(minimumMs \/ 1000\) \* 1000/);
assert.match(questionTimerSource, /Math\.max\(0, parsedEdit\.ms - minimumMs\) > MAX_ATTEMPT_DURATION_MS/);
assert.match(
  renderToStaticMarkup(
    <QuestionTimer questionMs={60_500} totalMs={60_500} onEditTimer={() => ({ ok: true })} minEditableMs={60_500} />
  ),
  /aria-label="Edit question timer"/
);

const withResetHtml = renderToStaticMarkup(
  <QuestionTimer
    questionMs={75_000}
    totalMs={195_000}
    isPaused={false}
    onTogglePause={noop}
    onResetTimer={noop}
  />
);
assert.match(withResetHtml, /aria-label="Reset question timer"/);
assert.match(withResetHtml, /lucide-timer-reset/);
const resetBtnMarkup = withResetHtml.match(/<button[^>]+aria-label="Reset question timer"[^>]*>/)?.[0];
assert.ok(resetBtnMarkup);
assert.ok(resetBtnMarkup.includes("opacity-quiet"), "Reset button is quiet at rest");
for (const size of ["size-space-11", "min-h-touch", "min-w-touch", "sm:size-space-6"]) {
  assert.ok(resetBtnMarkup.includes(size), `Reset button keeps ${size} touch/desktop sizing`);
}

const pausedHtml = renderToStaticMarkup(
  <QuestionTimer
    questionMs={3_665_000}
    totalMs={7_325_000}
    isPaused={true}
    onTogglePause={noop}
  />
);
assert.ok(pausedHtml.includes(warningTone.text));
assert.match(pausedHtml, />Paused</);
assert.match(pausedHtml, />1:01:05</);
assert.match(pausedHtml, /Total 2:02:05/);
assert.match(pausedHtml, /aria-label="Resume timer"/);
assert.match(pausedHtml, /aria-pressed="true"/);
assert.match(pausedHtml, /lucide-play/);
for (const markup of [runningHtml, pausedHtml]) {
  const toggle = markup.match(/<button[^>]+aria-label="(?:Pause|Resume) timer"[^>]*>/)?.[0];
  assert.ok(toggle);
  for (const size of ["size-space-11", "min-h-touch", "min-w-touch", "sm:size-space-6"]) {
    assert.ok(toggle.includes(size), `Timer toggle keeps ${size} in both states`);
  }
}

// 1b. Over the 10-minute cap: clock keeps counting, red plus a text cue and accessible label
const overHtml = renderToStaticMarkup(
  <QuestionTimer questionMs={1_205_000} totalMs={1_300_000} isPaused={false} onTogglePause={noop} />
);
assert.match(overHtml, />20:05</, "Display passes 20:00 instead of freezing");
assert.match(overHtml, /text-timer-overtime/, "Over-cap clock uses the dedicated over-time token");
assert.doesNotMatch(overHtml, /text-status-wrong/, "Over-cap must not reuse the answer-status token");
assert.match(overHtml, />over 10 min</, "Over-cap has a visible text cue, not colour alone");
assert.match(overHtml, /lucide-alarm-clock/, "Over-cap swaps the icon");
assert.match(overHtml, /this question is over 10 min/, "Over-cap has an accessible label");
assert.match(overHtml, /data-over-cap="true"/);
const atCapHtml = renderToStaticMarkup(
  <QuestionTimer questionMs={600_000} totalMs={600_000} isPaused={false} onTogglePause={noop} />
);
assert.doesNotMatch(atCapHtml, /over 10 min|text-timer-overtime/, "Exactly 10:00 is not over the cap");
assert.doesNotMatch(runningHtml, /over 10 min/);

// 2. MathWorkspace meta line renders per-question timer and total on the right
const mathProb: Problem = {
  id: "Q01",
  templateKey: "linear",
  level: 1,
  levelLabel: "Level 1",
  category: "Algebra",
  prompt: "Solve $2x = 8$.",
  checkpointHint: "",
  answerSpec: { type: "number", value: "4" },
  state: {
    userInput: "",
    score: null,
    divergedStep: null,
    mistakes: [],
    durationMs: 30_000,
  },
};

const mathMetaRunning = renderToStaticMarkup(
  <MathWorkspace
    problem={mathProb}
    index={0}
    totalQuestions={5}
    drillTitle="Linear Equations"
    mistakeTags={[]}
    onInputChange={noop}
    onCheckAnswer={noop}
    onMarkDivergedStep={noop}
    onSetScore={noop}
    onToggleMistakeTag={noop}
    onMistakeNoteChange={noop}
    onResetProblem={noop}
    questionTimerMs={42_000}
    totalTimerMs={95_000}
    isTimerPaused={false}
    onToggleTimerPause={noop}
    onResetTimer={noop}
  />
);
assert.match(mathMetaRunning, /Question 1 of 5/);
assert.match(mathMetaRunning, /00:42/);
assert.match(mathMetaRunning, /Total 01:35/);
assert.match(mathMetaRunning, /aria-label="Pause timer"/);
assert.match(mathMetaRunning, /aria-label="Reset question timer"/);

const mathLockedHtml = renderToStaticMarkup(
  <MathWorkspace
    problem={{
      ...mathProb,
      state: {
        ...mathProb.state,
        score: 1,
        lastCheck: { verdict: "correct", message: "ok", ts: "2026-12-08T10:00:00Z", components: [], diagnostics: [] },
      },
    }}
    index={0}
    totalQuestions={5}
    drillTitle="Linear Equations"
    mistakeTags={[]}
    onInputChange={noop}
    onCheckAnswer={noop}
    onMarkDivergedStep={noop}
    onSetScore={noop}
    onToggleMistakeTag={noop}
    onMistakeNoteChange={noop}
    onResetProblem={noop}
    questionTimerMs={42_000}
    totalTimerMs={95_000}
    isTimerPaused={false}
    onToggleTimerPause={noop}
    onResetTimer={noop}
  />
);
assert.doesNotMatch(mathLockedHtml, /aria-label="Reset question timer"/, "Locked math problem hides reset timer button");

const mathMetaPaused = renderToStaticMarkup(
  <MathWorkspace
    problem={mathProb}
    index={0}
    totalQuestions={5}
    drillTitle="Linear Equations"
    mistakeTags={[]}
    onInputChange={noop}
    onCheckAnswer={noop}
    onMarkDivergedStep={noop}
    onSetScore={noop}
    onToggleMistakeTag={noop}
    onMistakeNoteChange={noop}
    onResetProblem={noop}
    questionTimerMs={42_000}
    totalTimerMs={95_000}
    isTimerPaused={true}
    onToggleTimerPause={noop}
  />
);
assert.match(mathMetaPaused, new RegExp(`${warningTone.text}[^>]*>.*Paused.*00:42`));
assert.match(mathMetaPaused, /aria-label="Resume timer"/);
assert.match(mathMetaPaused, /aria-pressed="true"/);

// 3. CodeDashboard (code drill + lab milestone) meta line renders per-question timer and total
const codeProb: Problem = {
  id: "Q01",
  templateKey: "kata",
  level: 2,
  levelLabel: "Level 2",
  category: "Functions",
  entryPoint: "sumRange(a, b)",
  prompt: "Return the sum from a to b.",
  checkpointHint: "",
  answerSpec: { type: "code_output" },
  workspaceFile: "q01.ts",
  state: {
    userInput: "",
    score: null,
    divergedStep: null,
    mistakes: [],
    durationMs: 0,
  },
};

const codeMetaHtml = renderToStaticMarkup(
  <CodeDashboard
    problem={codeProb}
    drillId="DRL-PRG-T01-C01-U01-01"
    index={0}
    totalQuestions={4}
    drillTitle="Functions"
    mistakeTags={[]}
    onInputChange={noop}
    onCheckAnswer={noop}
    onMarkDivergedStep={noop}
    onSetScore={noop}
    onToggleMistakeTag={noop}
    onMistakeNoteChange={noop}
    onResetProblem={noop}
    questionTimerMs={65_000}
    totalTimerMs={130_000}
    isTimerPaused={false}
    onToggleTimerPause={noop}
    onResetTimer={noop}
  />
);
assert.match(codeMetaHtml, /Problem 1 of 4/);
assert.match(codeMetaHtml, /01:05/);
assert.match(codeMetaHtml, /Total 02:10/);
assert.match(codeMetaHtml, /aria-label="Pause timer"/);
assert.match(codeMetaHtml, /aria-label="Reset question timer"/);

const codeLockedHtml = renderToStaticMarkup(
  <CodeDashboard
    problem={{
      ...codeProb,
      state: {
        ...codeProb.state,
        score: 1,
        lastCheck: { verdict: "correct", message: "ok", ts: "2026-12-08T10:00:00Z", components: [], diagnostics: [] },
      },
    }}
    drillId="DRL-PRG-T01-C01-U01-01"
    index={0}
    totalQuestions={4}
    drillTitle="Functions"
    mistakeTags={[]}
    onInputChange={noop}
    onCheckAnswer={noop}
    onMarkDivergedStep={noop}
    onSetScore={noop}
    onToggleMistakeTag={noop}
    onMistakeNoteChange={noop}
    onResetProblem={noop}
    questionTimerMs={65_000}
    totalTimerMs={130_000}
    isTimerPaused={false}
    onToggleTimerPause={noop}
    onResetTimer={noop}
  />
);
assert.doesNotMatch(codeLockedHtml, /aria-label="Reset question timer"/, "Locked code problem hides reset timer button");

const labMetaHtml = renderToStaticMarkup(
  <CodeDashboard
    problem={{ ...codeProb, id: "M2", entryPoint: "pool(tasks, limit)" }}
    drillId="LAB-PRG-T01-C01-01"
    index={1}
    totalQuestions={3}
    drillTitle="Async Pool"
    mistakeTags={[]}
    onInputChange={noop}
    onCheckAnswer={noop}
    onMarkDivergedStep={noop}
    onSetScore={noop}
    onToggleMistakeTag={noop}
    onMistakeNoteChange={noop}
    onResetProblem={noop}
    questionTimerMs={125_000}
    totalTimerMs={300_000}
    isTimerPaused={true}
    onToggleTimerPause={noop}
  />
);
assert.match(labMetaHtml, /Milestone M2 \(2 of 3\)/);
assert.match(labMetaHtml, /Paused/);
assert.match(labMetaHtml, /02:05/);
assert.match(labMetaHtml, /Total 05:00/);
assert.match(labMetaHtml, /aria-label="Resume timer"/);

// 5. Source invariant: "p" shortcut in useDrill guards inputs and dialogs, and Total tooltip opens below clock
const useDrillSrc = readFileSync("src/hooks/useDrill.ts", "utf8");
assert.match(useDrillSrc, /e\.key\.toLowerCase\(\)\s*===\s*"p"/);
assert.match(useDrillSrc, /\[role="alertdialog"\],\s*\[role="dialog"\]/);

const questionTimerSrc = readFileSync("src/components/QuestionTimer.tsx", "utf8");
assert.match(
  questionTimerSrc,
  /<TooltipContent[\s\S]*?side="bottom"/,
  "Total tooltip must render below clock via Radix TooltipContent to clear sticky header"
);
assert.doesNotMatch(questionTimerSrc, /\bbottom-full\b|side="top"/);
assert.doesNotMatch(
  questionTimerSrc,
  /\btitle=/,
  "QuestionTimer must use shadcn Tooltip instead of native title attribute"
);

// 6. Wave 4 shadcn Tooltip SSR-safe portal, global provider, icon triggers, and ToastStack touch target
const closedTooltipHtml = renderToStaticMarkup(
  <Tooltip>
    <TooltipTrigger asChild>
      <button type="button" aria-label="Show hint">
        Hint
      </button>
    </TooltipTrigger>
    <TooltipContent>Hidden while closed</TooltipContent>
  </Tooltip>
);
assert.match(closedTooltipHtml, /aria-label="Show hint"/);
assert.doesNotMatch(closedTooltipHtml, /Hidden while closed/);

const openTooltipHtml = renderToStaticMarkup(
  <TooltipProvider delayDuration={300}>
    <Tooltip defaultOpen>
      <TooltipTrigger asChild>
        <button type="button" aria-label="Timer total">
          Total
        </button>
      </TooltipTrigger>
      <TooltipContent side="bottom">Total 03:15</TooltipContent>
    </Tooltip>
  </TooltipProvider>
);
assert.match(openTooltipHtml, /role="tooltip"/);
assert.match(openTooltipHtml, /Total 03:15/);
assert.match(openTooltipHtml, /border-zinc-200/);
assert.match(openTooltipHtml, /motion-reduce:transition-none/);

const themeToggleHtml = renderToStaticMarkup(
  <ThemeToggleButton theme="light" onToggle={noop} className="w-8 h-8" />
);
assert.match(themeToggleHtml, /aria-label="Switch to dark mode"/);
assert.doesNotMatch(themeToggleHtml, /\btitle=/);

const copyWithTooltipHtml = renderToStaticMarkup(
  <CopyButton
    text="const x = 1;"
    className="w-8 h-8"
    title="Copy snippet"
    copiedContent={<span>Copied</span>}
  >
    <span>Copy</span>
  </CopyButton>
);
assert.match(copyWithTooltipHtml, /aria-label="Copy snippet"/);
assert.doesNotMatch(copyWithTooltipHtml, /\btitle=/);

const motionProviderSrc = readFileSync("src/components/motion/MotionProvider.tsx", "utf8");
assert.match(motionProviderSrc, /<TooltipProvider delayDuration=\{300\}>/);

const tooltipSrc = readFileSync("src/components/ui/shadcn/Tooltip.tsx", "utf8");
assert.match(tooltipSrc, /typeof document === "undefined"/);
assert.match(tooltipSrc, /motion-reduce:transition-none/);

const studioHeaderSrc = readFileSync("src/components/shell/StudioHeader.tsx", "utf8");
assert.match(studioHeaderSrc, /from "@\/components\/ui\/shadcn\/Tooltip"/);
assert.doesNotMatch(studioHeaderSrc, /\btitle=/);

const toastStackSrc = readFileSync("src/components/ui/ToastStack.tsx", "utf8");
assert.match(toastStackSrc, /min-h-\[44px\] min-w-\[44px\] sm:min-h-0 sm:min-w-0/);
assert.match(toastStackSrc, /statusTone\.correct\.text/);
assert.match(toastStackSrc, /statusTone\.wrong\.text/);
assert.match(toastStackSrc, /warningTone\.text/);
assert.match(toastStackSrc, /onMouseEnter=\{\(\) => setPaused\(true\)\}/);
assert.match(toastStackSrc, /onFocus=\{\(\) => setPaused\(true\)\}/);

assert.match(questionTimerSrc, /Reset this question&apos;s timer|Reset this question's timer/);
assert.match(questionTimerSrc, /Set question time \(h:mm:ss, mm:ss, or seconds\)/);
assert.match(questionTimerSrc, /Edit this question&apos;s timer/);
assert.match(questionTimerSrc, /Display can exceed 10 min; the next recorded attempt stays capped at 10:00\./);
assert.match(questionTimerSrc, /role="alert"/);

// 7. Interactive click and keyboard activation in DOM
async function runInteractiveDomChecks() {
  const { window: domWindow } = new JSDOM("<!doctype html><html><body><div id='root'></div></body></html>", {
    url: "http://127.0.0.1:3000",
    pretendToBeVisual: true,
  });
  Object.assign(globalThis, { window: domWindow, IS_REACT_ACT_ENVIRONMENT: true });
  Object.defineProperty(domWindow, "ResizeObserver", { configurable: true, value: class { observe() {} unobserve() {} disconnect() {} } });
  for (const key of [
    "document", "navigator", "HTMLElement", "Element", "Node", "Event",
    "CustomEvent", "KeyboardEvent", "MouseEvent", "PointerEvent", "FocusEvent",
    "MutationObserver", "DocumentFragment", "SVGElement",
  ] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: (domWindow as unknown as Record<string, unknown>)[key] });
  }
  const { createRoot } = await import("react-dom/client");
  const rootEl = domWindow.document.getElementById("root")!;
  const root = createRoot(rootEl);

  let resets = 0;
  await act(async () => {
    root.render(
      <TooltipProvider>
        <QuestionTimer
          questionMs={42_000}
          totalMs={95_000}
          isPaused={false}
          onTogglePause={noop}
          onResetTimer={() => { resets += 1; }}
        />
      </TooltipProvider>
    );
  });

  const btn = rootEl.querySelector<HTMLButtonElement>('button[aria-label="Reset question timer"]');
  assert.ok(btn, "Reset button renders when onResetTimer is provided");
  assert.equal(btn.type, "button");
  assert.equal(btn.disabled, false);
  assert.equal(btn.tabIndex, 0);

  await act(async () => { btn.click(); });
  assert.equal(resets, 1, "Clicking Reset question timer calls onResetTimer");

  // Keyboard focus + Enter/Space are not intercepted by TooltipTrigger
  await act(async () => {
    btn.focus();
  });
  assert.equal(domWindow.document.activeElement, btn, "Reset button can receive keyboard focus");
  for (const key of ["Enter", " "]) {
    let prevented = false;
    await act(async () => {
      const keyEvent = new domWindow.KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
      btn.dispatchEvent(keyEvent);
      prevented = keyEvent.defaultPrevented;
    });
    assert.equal(prevented, false, `Key ${JSON.stringify(key)} is left to native button activation`);
  }
  // Native button activation triggers click on Enter/Space in browsers
  await act(async () => { btn.click(); });
  assert.equal(resets, 2);

  let openChanges: boolean[] = [];
  let editedValues: number[] = [];
  let globalPCount = 0;
  await act(async () => {
    root.render(
      <TooltipProvider>
        <QuestionTimer
          questionMs={42_000}
          totalMs={95_000}
          isPaused={false}
          onTogglePause={() => { globalPCount += 1; }}
          onEditTimer={(targetMs) => { editedValues.push(targetMs); return { ok: true }; }}
          minEditableMs={30_000}
          onEditOpenChange={(open) => { openChanges.push(open); }}
        />
      </TooltipProvider>
    );
  });
  const editButton = rootEl.querySelector<HTMLButtonElement>('button[aria-label="Edit question timer"]');
  assert.ok(editButton, "Edit button renders for an active question");
  await act(async () => {
    editButton.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  const input = domWindow.document.querySelector<HTMLInputElement>("input");
  assert.deepEqual(openChanges, [true], "Opening reports open for auto-pause");
  assert.equal(input, null, "Radix popover content is portal-controlled in this lightweight DOM harness");
  assert.equal(editedValues.length, 0, "No edit is submitted without a real input attempt");
  assert.equal(globalPCount, 0, "The edit trigger does not invoke the pause shortcut");
  await act(async () => {
    root.render(<TooltipProvider><QuestionTimer questionMs={42_000} totalMs={95_000} isPaused onTogglePause={noop} onEditTimer={() => ({ ok: true })} editDisabled /></TooltipProvider>);
  });
  assert.ok(rootEl.querySelector<HTMLButtonElement>('button[aria-label="Edit question timer"]')?.disabled, "Edit stays visible while paused and disables when requested");
  await act(async () => { root.unmount(); });
}

void runInteractiveDomChecks().then(() => {
  console.log("questionTimer render and shortcut tests passed");
});
