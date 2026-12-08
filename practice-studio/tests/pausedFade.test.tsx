import assert from "node:assert/strict";
import { test } from "node:test";
import { JSDOM } from "jsdom";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { CodeDashboard } from "../src/components/code/CodeDashboard";
import { MathWorkspace } from "../src/components/math/MathWorkspace";
import { MathItemView } from "../src/components/math/MathItemView";
import { MathQuestionBody } from "../src/components/math/MathQuestionBody";
import { parseLineChoicePrompt } from "../src/lib/lineChoicePrompt";
import { PAUSED_FADE_CLASS, pausedFadeClass, shouldFadeQuestion } from "../src/lib/pausedFade";
import type { Problem } from "../src/types/drill";

// A paused question clock fades the question text only. The timer row, Pause/Resume and the answer input
// stay at full strength, and the fade has no transition under reduced motion.

const noop = () => {};

const mathProb: Problem = {
  id: "Q01",
  templateKey: "linear",
  level: 1,
  levelLabel: "Level 1",
  category: "Algebra",
  prompt: "Solve $2x = 8$.",
  checkpointHint: "",
  answerSpec: { type: "number", value: "4" },
  state: { userInput: "", score: null, divergedStep: null, mistakes: [], durationMs: 30_000 },
};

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
  state: { userInput: "", score: null, divergedStep: null, mistakes: [], durationMs: 0 },
};

const lockedState = {
  score: 1,
  lastCheck: { verdict: "correct", message: "ok", ts: "2026-12-08T10:00:00Z", components: [], diagnostics: [] },
} as unknown as Problem["state"];

const common = {
  index: 0,
  totalQuestions: 5,
  drillTitle: "Drill",
  mistakeTags: [],
  onInputChange: noop,
  onCheckAnswer: noop,
  onMarkDivergedStep: noop,
  onSetScore: noop,
  onToggleMistakeTag: noop,
  onMistakeNoteChange: noop,
  onResetProblem: noop,
  questionTimerMs: 42_000,
  totalTimerMs: 95_000,
  onToggleTimerPause: noop,
};

const math = (paused: boolean, problem: Problem = mathProb) =>
  renderToStaticMarkup(<MathWorkspace {...common} problem={problem} isTimerPaused={paused} />);
const code = (paused: boolean, problem: Problem = codeProb) =>
  renderToStaticMarkup(
    <CodeDashboard {...common} problem={problem} drillId="DRL-PRG-T01-C01-U01-01" isTimerPaused={paused} />
  );

const faded = (html: string) => new JSDOM(html).window.document.querySelectorAll("[data-paused-fade]");

test("helper uses design tokens and drops the transition for reduced motion", () => {
  assert.match(pausedFadeClass(true), new RegExp(PAUSED_FADE_CLASS));
  assert.doesNotMatch(pausedFadeClass(false), new RegExp(PAUSED_FADE_CLASS));
  for (const state of [true, false]) {
    assert.match(pausedFadeClass(state), /transition-opacity/);
    assert.match(pausedFadeClass(state), /motion-reduce:transition-none/);
  }
  assert.equal(PAUSED_FADE_CLASS, "opacity-subtle");
});

test("Math question: paused applies the faded class, running does not", () => {
  const running = math(false);
  assert.equal(faded(running).length, 0);

  const paused = math(true);
  assert.ok(faded(paused).length >= 1);
  const doc = new JSDOM(paused).window.document;
  assert.match(doc.querySelector("[data-paused-fade]")!.className, /opacity-subtle/);
  assert.match(doc.querySelector("[data-paused-fade]")!.textContent ?? "", /Solve/);
});

test("Math question: timer row, Resume and the answer input stay full strength", () => {
  const doc = new JSDOM(math(true)).window.document;
  const resume = doc.querySelector('[aria-label="Resume timer"]');
  assert.ok(resume);
  assert.equal(resume.closest("[data-paused-fade]"), null);
  const answerArea = doc.querySelector('[aria-label="Answer input mode"]');
  assert.ok(answerArea, "answer area renders");
  assert.equal(answerArea.closest("[data-paused-fade]"), null);
  assert.equal(doc.querySelector('[aria-label="Pause timer"], [aria-label="Resume timer"]')!.hasAttribute("disabled"), false);
});

test("Math question locked after a correct answer does not fade", () => {
  const locked = { ...mathProb, state: { ...mathProb.state, ...lockedState } };
  assert.equal(faded(math(true, locked)).length, 0);
});

test("Code question: paused fades the brief, running does not, controls stay full strength", () => {
  assert.equal(faded(code(false)).length, 0);
  const paused = code(true);
  assert.ok(faded(paused).length >= 1);
  const doc = new JSDOM(paused).window.document;
  assert.match(doc.querySelector("[data-paused-fade]")!.textContent ?? "", /Return the sum/);
  assert.equal(doc.querySelector('[aria-label="Resume timer"]')!.closest("[data-paused-fade]"), null);
});

test("Code question locked after a correct answer does not fade", () => {
  const locked = { ...codeProb, state: { ...codeProb.state, ...lockedState } };
  assert.equal(faded(code(true, locked)).length, 0);
});

const linePrompt = [
  "A student solved the equation:",
  "Line 1: $x + 2 = 5$",
  "Line 2: $x = 4$",
  "Which line is the first one that is wrong?",
].join("\n");
const lineChoice = parseLineChoicePrompt(linePrompt, [
  { id: "1", label: "Line 1" },
  { id: "2", label: "Line 2" },
])!;

const lineBody = (paused: boolean) =>
  renderToStaticMarkup(
    <MathQuestionBody
      prompt={linePrompt}
      lineChoiceData={lineChoice}
      selectedValue=""
      onSelectChoice={noop}
      choiceLocked={false}
      checkingOptionId={null}
      choiceResultStatus={null}
      paused={paused}
    />
  );

test("Line-choice question: only the intro and outro fade; the selectable lines stay full strength", () => {
  assert.equal(faded(lineBody(false)).length, 0);
  const doc = new JSDOM(lineBody(true)).window.document;
  const fadedTexts = Array.from(doc.querySelectorAll("[data-paused-fade]")).map((n) => n.textContent ?? "");
  assert.equal(fadedTexts.length, 2);
  assert.ok(fadedTexts.some((t) => /A student solved/.test(t)));
  assert.ok(fadedTexts.some((t) => /first one that is wrong/.test(t)));
  const group = doc.querySelector('[role="radiogroup"]');
  assert.ok(group);
  assert.equal(group.closest("[data-paused-fade]"), null);
  const buttons = Array.from(group.querySelectorAll("button"));
  assert.equal(buttons.length, 2);
  for (const b of buttons) {
    assert.equal(b.closest("[data-paused-fade]"), null);
    assert.equal(b.hasAttribute("disabled"), false);
  }
  assert.doesNotMatch(group.outerHTML, /opacity-subtle(?!\s|")/, "no fade class on the lines");
});

test("Similar wiring: an open paused Similar question fades, a done one does not", () => {
  assert.equal(shouldFadeQuestion(true, false), true);
  assert.equal(shouldFadeQuestion(true, true), false, "solved or skipped Similar question");
  assert.equal(shouldFadeQuestion(false, false), false);
  assert.equal(shouldFadeQuestion(false, true), false);

  const view = (questionPaused: boolean) =>
    renderToStaticMarkup(
      <MathItemView
        problem={mathProb}
        header={<div aria-label="similar header">Similar 1/3</div>}
        mistakeTags={[]}
        isVariant={true}
        questionPaused={questionPaused}
        onInputChange={noop}
        onCheckAnswer={noop}
        onReset={noop}
      />
    );
  assert.equal(faded(view(false)).length, 0);
  const doc = new JSDOM(view(true)).window.document;
  assert.ok(faded(view(true)).length >= 1);
  assert.match(doc.querySelector("[data-paused-fade]")!.textContent ?? "", /Solve/);
  assert.equal(doc.querySelector('[aria-label="similar header"]')!.closest("[data-paused-fade]"), null);
});
