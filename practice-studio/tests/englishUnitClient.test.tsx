import assert from "node:assert/strict";
import { test } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";

test("English unit clears only the changed answer result and resubmits current answers", async () => {
  const { window } = new JSDOM("<div id='root'></div>", { url: "http://localhost/", pretendToBeVisual: true });
  const globals = ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "MutationObserver"] as const;
  Object.assign(globalThis, { window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of globals) Object.defineProperty(globalThis, key, { configurable: true, value: window[key] });
  Object.defineProperty(globalThis, "getComputedStyle", { configurable: true, value: window.getComputedStyle.bind(window) });

  const { createRoot } = await import("react-dom/client");
  const { EnglishUnitClient } = await import("../src/components/english/EnglishUnitClient");
  const publicUnit = {
    code: "ENG-T01-C01-U04",
    title: "Write a profile",
    stimulus: { id: "ENG-U04-PROFILE-01", title: "A profile", text: "Hi! I'm Maya Chen. I'm from Thailand. I'm an artist. I live in Chiang Mai. I paint pictures of flowers. Nice to meet you!" },
    items: [
      { id: "R01", version: 1, skill: "reading-detail", stimulusId: "ENG-U04-PROFILE-01", prompt: "What is the name in this profile?", options: ["Lina Park", "Maya Chen", "Ken Ito"] },
      { id: "R02", version: 1, skill: "reading-detail", stimulusId: "ENG-U04-PROFILE-01", prompt: "Which city is in the profile?", options: ["New Delhi", "Buenos Aires", "Chiang Mai"] },
      { id: "R03", version: 1, skill: "reading-detail", stimulusId: "ENG-U04-PROFILE-01", prompt: "What is the job in the profile?", options: ["artist", "doctor", "chef"] },
      { id: "R04", version: 1, skill: "reading-detail", stimulusId: "ENG-U04-PROFILE-01", prompt: "Which sentence is in the profile?", options: ["I take photos of the city.", "I paint pictures of flowers.", "I cook food for my friends."] },
      { id: "E01", version: 1, skill: "reading-evidence", stimulusId: "ENG-U04-PROFILE-01", prompt: "Copy the sentence that tells you where this person is from.", options: [] },
    ],
  };
  const keys = [1, 2, 0, 1, "I'm from Thailand."] as const;
  const submissions: unknown[][] = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (_input, init) => {
    if (!init?.method) return new Response(JSON.stringify(publicUnit), { status: 200 });
    const { answers } = JSON.parse(String(init.body)) as { answers: unknown[] };
    submissions.push(answers);
    const results = answers.map((answer, index) => ({ id: publicUnit.items[index].id, correct: answer === keys[index], feedback: answer === keys[index] ? "" : "Read the profile again." }));
    return new Response(JSON.stringify({ results, score: `${results.filter((result) => result.correct).length} of 5 correct` }), { status: 200 });
  };

  try {
    const rootElement = window.document.getElementById("root")!;
    const root = createRoot(rootElement);
    await act(async () => { root.render(<EnglishUnitClient unitCode="ENG-T01-C01-U04" />); });
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    const radios = () => [...rootElement.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
    const choose = async (optionLabel: string) => {
      const input = radios().find((radio) => radio.getAttribute("aria-label") === optionLabel);
      assert.ok(input, `Missing option ${optionLabel}`);
      await act(async () => { input.click(); });
    };
    await choose("Maya Chen");
    await choose("Chiang Mai");
    await choose("artist");
    await choose("I paint pictures of flowers.");
    const evidence = rootElement.querySelector<HTMLInputElement>('input[aria-label="Copy the sentence that tells you where this person is from."]');
    assert.ok(evidence);
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
      setter?.call(evidence, "I'm from Thailand.");
      evidence.dispatchEvent(new window.Event("input", { bubbles: true }));
      evidence.dispatchEvent(new window.Event("change", { bubbles: true }));
    });
    const submit = () => rootElement.querySelector<HTMLButtonElement>('button[type="submit"]')!;
    await act(async () => { submit().click(); });
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    assert.equal(rootElement.querySelector('[aria-live="polite"]')?.textContent, "5 of 5 correct");
    assert.equal(rootElement.querySelectorAll('[role="status"]').length, 5);

    await choose("Buenos Aires");
    assert.equal(rootElement.querySelector('[aria-live="polite"]'), null, "Score should be hidden after changing an answer");
    const statusesAfterChange = [...rootElement.querySelectorAll<HTMLElement>('[role="status"]')];
    assert.equal(statusesAfterChange.length, 4, "Only the changed item's feedback should clear");
    assert.ok(!statusesAfterChange.some((status) => status.textContent?.includes("Not correct.")));
    assert.equal(submissions.length, 1);

    await act(async () => { submit().click(); });
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    assert.equal(submissions.length, 2);
    assert.equal(submissions[1][1], 1, "Resubmit should send the current selection for item 2");
    assert.equal(rootElement.querySelector('[aria-live="polite"]')?.textContent, "4 of 5 correct");
    assert.equal(rootElement.querySelectorAll('[role="status"]').length, 5);
    assert.match(rootElement.querySelectorAll('[role="status"]')[1].textContent ?? "", /Not correct\./);
    await act(async () => { root.unmount(); });
  } finally {
    globalThis.fetch = originalFetch;
    window.close();
  }
});
