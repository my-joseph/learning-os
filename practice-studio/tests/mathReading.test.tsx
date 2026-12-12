import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { afterEach, beforeEach, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act, useState } from "react";
import type { Root } from "react-dom/client";
import type { MathLiveInputProps } from "../src/components/math/MathLiveInput";
import type { AnswerSpec, Problem } from "../src/types/drill";
import { MAX_ENGLISH_READING_LENGTH, MAX_MATH_READING_INPUT_LENGTH } from "../src/lib/mathReading";
import { redactProblem, redactProblemForReview, redactVariantForTry } from "../src/lib/redact";
import { MATH_INPUT_MODE_STORAGE_KEY } from "../src/lib/mathInput";

const LABEL = "Read your answer in English (optional)";
const requireModule = createRequire(import.meta.url);
const dynamicPath = requireModule.resolve("next/dynamic");
requireModule(dynamicPath);
// The real MathLive custom element needs a browser. Exercise the public handle
// here with a live value that can differ from the last controlled React value.
let liveMath = "";
const dynamicModule = requireModule.cache[dynamicPath]!;
const originalDynamic = dynamicModule.exports;
dynamicModule.exports = () => function MathLiveStub({ fieldRef }: MathLiveInputProps) {
  if (fieldRef) {
    fieldRef.current = {
      getPlainText: () => liveMath,
      focus: () => undefined,
      select: () => undefined,
      insertLatex: () => undefined,
    };
  }
  return <div data-mathlive-stub />;
};

let dom: JSDOM;
let root: Root | undefined;
const originalFetch = globalThis.fetch;
const calls: { body: unknown; signal: AbortSignal | null | undefined }[] = [];
let respond: () => Promise<Response>;

beforeEach(() => {
  dom = new JSDOM("<!doctype html><div id='root'></div>", {
    url: "http://localhost", pretendToBeVisual: true,
  });
  const { window } = dom;
  Object.assign(globalThis, { window, self: window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "HTMLInputElement"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: window[key] });
  }
  for (const key of ["getComputedStyle", "requestAnimationFrame", "cancelAnimationFrame"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: window[key].bind(window) });
  }
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    value: () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }),
  });
  calls.length = 0;
  liveMath = "3+5";
  respond = async () => Response.json({ status: "match" });
  globalThis.fetch = async (url, init) => {
    assert.equal(url, "/api/math-reading");
    assert.equal(init?.method, "POST");
    assert.equal(init?.redirect, "error");
    calls.push({ body: JSON.parse(String(init?.body)), signal: init?.signal });
    return respond();
  };
});

afterEach(async () => {
  await act(async () => root?.unmount());
  root = undefined;
  globalThis.fetch = originalFetch;
  dom.window.close();
});

async function setup({
  mode = "plain", answerType = "number", locked = false, enabled = true, capability = true,
}: {
  mode?: "plain" | "math"; answerType?: AnswerSpec["type"]; locked?: boolean; enabled?: boolean; capability?: boolean;
} = {}) {
  const [{ createRoot }, { MathItemView }, { TooltipProvider }] = await Promise.all([
    import("react-dom/client"),
    import("../src/components/math/MathItemView"),
    import("../src/components/ui/shadcn/Tooltip"),
  ]);
  // Module import above captures the stub in MathAnswerArea's dynamic call.
  dynamicModule.exports = originalDynamic;
  window.localStorage.setItem(MATH_INPUT_MODE_STORAGE_KEY, mode);
  const host = document.querySelector<HTMLDivElement>("#root")!;
  const checks: Array<string | undefined> = [];
  const bubblingKeys: string[] = [];
  let updateMath: (value: string) => void;
  const Harness = ({ scope }: { scope: string }) => {
    const [value, setValue] = useState("3+5");
    const [correct, setCorrect] = useState(locked);
    updateMath = setValue;
    const problem: Problem = {
      id: scope.split(":")[0],
      templateKey: "synthetic", level: 1, levelLabel: "Direct", category: "Synthetic",
      prompt: "Synthetic question", checkpointHint: "",
      readingPractice: capability ? "v1" : undefined,
      answerSpec: { type: answerType, value: "never send this" },
      state: {
        userInput: value, score: null, divergedStep: null, mistakes: [], attempts: [],
        lastCheck: correct ? { verdict: "correct", message: "Correct.", components: [], diagnostics: [] } : null,
      },
    };
    return (
      <TooltipProvider>
        <form onSubmit={(event) => { event.preventDefault(); checks.push("submit"); }}
          onKeyDown={(event) => bubblingKeys.push(event.key)}>
          <MathItemView
            problem={problem}
            header={<h1>Synthetic question</h1>}
            mathReadingScope={enabled ? scope : undefined}
            ariaLabel="Math answer"
            mistakeTags={[]}
            onInputChange={setValue}
            onCheckAnswer={(input) => { checks.push(input); }}
            onReset={() => { setCorrect(false); }}
          />
        </form>
      </TooltipProvider>
    );
  };
  root = createRoot(host);
  const show = async (scope: string) => {
    await act(async () => root?.render(<Harness scope={scope} />));
  };
  await show("q1:cycle1");
  const input = (label: string) => {
    const node = label === LABEL
      ? Array.from(host.querySelectorAll("label")).find((el) => el.textContent === label)?.control
      : host.querySelector(`input[aria-label="${label}"]`);
    assert.ok(node instanceof dom.window.HTMLInputElement, `Missing input: ${label}`);
    return node;
  };
  const type = async (label: string, value: string) => {
    const node = input(label);
    await act(async () => {
      Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, "value")!.set!.call(node, value);
      node.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    });
  };
  const button = (label: string) => {
    const node = Array.from(host.querySelectorAll("button")).find(
      (el) => (el.getAttribute("aria-label") ?? el.textContent) === label
    );
    assert.ok(node, `Missing button: ${label}`);
    return node;
  };
  return {
    host, checks, bubblingKeys, input, type, button, show,
    setMath: async (value: string) => act(async () => updateMath(value)),
    click: async (label: string) => act(async () => button(label).click()),
    feedback: () => host.querySelector('p[role="status"][id]')?.textContent,
  };
}

it("checks the current plain input with Enter without submitting the enclosing form or main answer", async () => {
  const view = await setup();
  assert.equal(view.button("Check wording").disabled, true);
  await view.type("Math answer", "9+4");
  await view.type(LABEL, "nine plus four");
  const reading = view.input(LABEL);
  const key = new dom.window.KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true });
  await act(async () => reading.dispatchEvent(key));

  assert.equal(key.defaultPrevented, true);
  assert.deepEqual(view.bubblingKeys, []);
  assert.deepEqual(view.checks, []);
  assert.deepEqual(calls.map(({ body }) => body), [{ mathInput: "9+4", reading: "nine plus four" }]);
  assert.equal(view.feedback(), "Your wording matches the expression.");
  assert.equal(reading.getAttribute("aria-describedby"), view.host.querySelector('p[role="status"][id]')?.id);
});

it("leaves the normal Math check available when wording is untouched", async () => {
  const view = await setup();
  await view.click("Check answer");
  assert.deepEqual(view.checks, ["3+5"]);
  assert.deepEqual(calls, []);
});

it("uses the MathLive handle at click time and is usable with a locked Math answer", async () => {
  const view = await setup({ mode: "math", locked: true });
  assert.ok(view.host.querySelector("[data-mathlive-stub]"));
  liveMath = "(9)/(4)";
  await view.type(LABEL, "nine over four");
  await view.click("Check wording");

  assert.equal(view.button("Check answer").disabled, true);
  assert.equal(view.button("Check wording").type, "button");
  assert.deepEqual(calls.map(({ body }) => body), [{ mathInput: "(9)/(4)", reading: "nine over four" }]);
  assert.deepEqual(view.checks, []);
});

it("clears feedback and rejects late replies after either input or the question or cycle changes", async () => {
  const view = await setup();
  const changes = [
    () => view.type(LABEL, "three plus five, edited"),
    () => view.type("Math answer", "7+8"),
    () => view.show("q2:cycle1"),
    () => view.show("q2:cycle2"),
    () => view.show("q2:cycle2:generation2"),
  ];
  for (let index = 0; index < changes.length; index += 1) {
    let finish!: (result: Response) => void;
    respond = () => new Promise<Response>((resolve) => { finish = resolve; });
    await view.type(LABEL, "three plus five");
    await view.click("Check wording");
    assert.equal(view.feedback(), "Checking wording…");
    await changes[index]();
    assert.equal(calls.at(-1)?.signal?.aborted, true);
    await act(async () => finish(Response.json({ status: "match" })));
    assert.equal(view.feedback(), "");
    if (index >= 2) assert.equal(view.input(LABEL).value, "");
  }
});

it("bounds requests and renders only fixed copy for unsupported, mismatch and server failures", async () => {
  const view = await setup({ answerType: "expression" });
  await view.type(LABEL, "synthetic wording");
  assert.equal(view.input(LABEL).maxLength, MAX_ENGLISH_READING_LENGTH);
  await view.setMath("1".repeat(MAX_MATH_READING_INPUT_LENGTH + 1));
  await view.click("Check wording");
  assert.deepEqual(calls, []);
  assert.match(view.feedback() ?? "", /too long/);

  await view.setMath("3+5");
  for (const [response, expected] of [
    [Response.json({ status: "unsupported" }), /does not support that expression or wording/],
    [Response.json({ status: "mismatch" }), /does not match/],
    [Response.json({ status: "private text" }), /^Could not check wording/],
    [Response.json({ error: "private text" }, { status: 500 }), /^Could not check wording/],
  ] as const) {
    respond = async () => response;
    await view.click("Check wording");
    assert.match(view.feedback() ?? "", expected);
  }
});

it("requires opt-in and a supported typed scalar", async () => {
  for (const props of [
    { enabled: false }, { capability: false }, { answerType: "text" },
    { answerType: "choice" }, { answerType: "solution_set" },
    { answerType: "line_number" }, { answerType: "vector" },
  ] as const) {
    const view = await setup(props);
    assert.doesNotMatch(view.host.textContent ?? "", /Read your answer in English/);
    await act(async () => root?.unmount());
    root = undefined;
  }
});

it("clears the local wording draft and cancels checks when Reset starts even if the Math input stays the same", async () => {
  const view = await setup({ locked: true });
  let finish!: (result: Response) => void;
  respond = () => new Promise<Response>((resolve) => { finish = resolve; });
  await view.type(LABEL, "three plus five");
  await view.click("Check wording");
  await view.click("Reset");
  assert.equal(calls[0].signal?.aborted, true);
  await act(async () => finish(Response.json({ status: "match" })));
  assert.equal(view.input(LABEL).value, "");
  assert.equal(view.feedback(), "");
});

it("accepts a single digit and its reading", async () => {
  const view = await setup();
  await view.type("Math answer", "5");
  await view.type(LABEL, "Five");
  await view.click("Check wording");
  assert.deepEqual(calls.at(-1)?.body, { mathInput: "5", reading: "Five" });
  assert.equal(view.feedback(), "Your wording matches the expression.");
});

it("accepts a one-letter answer and reading for an opted-in complex item", async () => {
  const view = await setup({ answerType: "complex" });
  await view.type("Math answer", "i");
  await view.type(LABEL, "i");
  await view.click("Check wording");
  assert.deepEqual(calls.at(-1)?.body, { mathInput: "i", reading: "i" });
  assert.equal(view.feedback(), "Your wording matches the expression.");
});

it("preserves the public capability for original, Daily Review and Similar payloads", () => {
  const problem: Problem = {
    id: "Q1", templateKey: "synthetic", level: 1, levelLabel: "Direct", category: "Synthetic",
    prompt: "Synthetic question", checkpointHint: "", readingPractice: "v1",
    answerSpec: { type: "expression", value: "answer secret" },
    state: { userInput: "", score: null, lastCheck: null, attempts: [], mistakes: [], divergedStep: null },
  };
  const variant = redactVariantForTry({ ...problem }, "opaque");
  for (const data of [redactProblem(problem), redactProblemForReview(problem, "MATH"), variant]) {
    assert.equal(data.readingPractice, "v1");
    assert.equal(data.answerSpec.value, undefined);
  }
  assert.equal(redactVariantForTry({ ...problem, readingPractice: "v2" }, "opaque").readingPractice, undefined);
});
