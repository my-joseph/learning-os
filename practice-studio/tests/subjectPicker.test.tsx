import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { Code2 } from "lucide-react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  buildSubjectOptions,
  nextSubjectIndex,
  resolveDrillSubjectHrefs,
  SUBJECTS,
  type SubjectDefinition,
} from "../src/lib/subjects";

// Radix picks its layout-effect hook when first imported, so a DOM must exist before the picker is loaded.
function installDom(html = "<button id='outside'>outside</button><div id='root'></div>") {
  const { window } = new JSDOM(html, { url: "http://localhost/", pretendToBeVisual: true });
  const globals = ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "MutationObserver", "KeyboardEvent", "MouseEvent", "SVGElement", "DocumentFragment", "CustomEvent", "FocusEvent", "PointerEvent", "HTMLButtonElement", "HTMLAnchorElement"] as const;
  Object.assign(globalThis, { window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of globals) Object.defineProperty(globalThis, key, { configurable: true, value: (window as any)[key] ?? class {} });
  Object.defineProperty(globalThis, "getComputedStyle", { configurable: true, value: window.getComputedStyle.bind(window) });
  Object.defineProperty(globalThis, "ResizeObserver", { configurable: true, value: class { observe() {} unobserve() {} disconnect() {} } });
  // next/link prefetch expects a browser `self` with requestIdleCallback.
  Object.defineProperty(globalThis, "self", { configurable: true, value: Object.assign(window, { requestIdleCallback: (cb: () => void) => setTimeout(cb, 0), cancelIdleCallback: (id: number) => clearTimeout(id) }) });
  return window;
}
async function loadPicker() {
  installDom();
  return (await import("../src/components/workspace/SubjectPicker")).SubjectPicker;
}

const ctx = { mathHref: "/math/DRL-MTH-T01-C04-01", codeHref: "/code/DRL-PRG-T01-C01-U02-01" };

describe("subject config", () => {
  it("lists Math, Programming and English with a one-line description and a unique id", () => {
    assert.deepEqual(SUBJECTS.map((s) => s.id), ["math", "code", "english"]);
    assert.equal(new Set(SUBJECTS.map((s) => s.id)).size, SUBJECTS.length);
    for (const s of SUBJECTS) {
      assert.ok(s.label && s.description && !s.description.includes("\n"), `${s.id} has a label and one-line description`);
    }
    const options = buildSubjectOptions(SUBJECTS, ctx, "english");
    assert.deepEqual(options.map((o) => o.href), [ctx.mathHref, ctx.codeHref, "/english"]);
    assert.deepEqual(options.map((o) => o.current), [false, false, true]);
  });

  it("adding a subject is ONE config entry: the picker needs no other change", async () => {
    const added: SubjectDefinition = {
      id: "synthetic-subject",
      label: "Synthetic Subject",
      description: "A made-up subject for the test",
      icon: Code2,
      resolveHref: () => "/synthetic",
    };
    const extended = [...SUBJECTS, added];
    const options = buildSubjectOptions(extended, ctx, "synthetic-subject");
    assert.equal(options.length, SUBJECTS.length + 1);
    assert.equal(options[options.length - 1].href, "/synthetic");
    assert.equal(options.filter((o) => o.current).length, 1);
    const SubjectPicker = await loadPicker();
    const html = renderToStaticMarkup(<SubjectPicker current="synthetic-subject" subjects={extended} {...ctx} />);
    assert.match(html, /Synthetic Subject/);
  });

  it("keeps the last drill per subject: last drill if it still exists, else the first; labs for Programming", () => {
    const drills = [
      { drillId: "DRL-MTH-T01-C04-01", subject: "MATH" as const },
      { drillId: "DRL-MTH-T01-C04-02", subject: "MATH" as const },
      { drillId: "DRL-PRG-T01-C01-U02-01", subject: "PRG" as const },
    ];
    assert.deepEqual(resolveDrillSubjectHrefs(drills, [], "DRL-MTH-T01-C04-02", null), {
      mathHref: "/math/DRL-MTH-T01-C04-02",
      codeHref: "/code/DRL-PRG-T01-C01-U02-01",
    });
    assert.equal(resolveDrillSubjectHrefs(drills, [], "DRL-MTH-GONE", null).mathHref, "/math/DRL-MTH-T01-C04-01");
    assert.equal(resolveDrillSubjectHrefs(drills, [{ id: "LAB-PRG-T01-C01-01" }], null, "LAB-PRG-T01-C01-01").codeHref, "/code/lab/LAB-PRG-T01-C01-01");
    assert.deepEqual(resolveDrillSubjectHrefs([], [], null, null), { mathHref: null, codeHref: null });
  });

  it("arrow keys wrap, Home and End jump, other keys are ignored", () => {
    assert.equal(nextSubjectIndex("ArrowDown", 0, 3), 1);
    assert.equal(nextSubjectIndex("ArrowDown", 2, 3), 0);
    assert.equal(nextSubjectIndex("ArrowUp", 0, 3), 2);
    assert.equal(nextSubjectIndex("Home", 2, 3), 0);
    assert.equal(nextSubjectIndex("End", 0, 3), 2);
    assert.equal(nextSubjectIndex("a", 0, 3), null);
    assert.equal(nextSubjectIndex("ArrowDown", 0, 0), null);
  });
});

describe("closed picker", () => {
  it("shows the current subject as a bold title with a chevron and an accessible name", async () => {
    const SubjectPicker = await loadPicker();
    for (const [current, label] of [["math", "Math"], ["code", "Programming"], ["english", "English"]] as const) {
      const html = renderToStaticMarkup(<SubjectPicker current={current} {...ctx} />);
      assert.match(html, new RegExp(`aria-label="Subject: ${label}\\. Change subject"`));
      assert.match(html, /aria-haspopup="menu"/);
      assert.match(html, /aria-expanded="false"/);
      assert.match(html, /font-semibold/);
      assert.match(html, new RegExp(`>${label}<`));
      assert.match(html, /lucide-chevron-down/);
    }
  });

  it("compact variant is an icon button with the same name", async () => {
    const SubjectPicker = await loadPicker();
    const html = renderToStaticMarkup(<SubjectPicker current="english" variant="compact" {...ctx} />);
    assert.match(html, /aria-label="Subject: English\. Change subject"/);
    assert.match(html, /lucide-graduation-cap/);
    assert.doesNotMatch(html, />English</);
  });

  it("uses tokens only: no raw palette colours", async () => {
    const SubjectPicker = await loadPicker();
    const html = renderToStaticMarkup(<SubjectPicker current="math" {...ctx} />);
    assert.doesNotMatch(html, /\b(?:amber|yellow|emerald|rose|red|zinc)-\d/);
  });
});

async function mount(current: string) {
  const window = installDom();
  const { SubjectPicker } = await import("../src/components/workspace/SubjectPicker");
  const selected: string[] = [];
  const { createRoot } = await import("react-dom/client");
  const root = createRoot(window.document.getElementById("root")!);
  await act(async () => { root.render(<SubjectPicker current={current} {...ctx} onSelectSubject={(id) => selected.push(id)} />); });
  const doc = window.document;
  const trigger = () => doc.querySelector<HTMLButtonElement>("button[aria-haspopup='menu']")!;
  const items = () => Array.from(doc.querySelectorAll<HTMLElement>("[role='menuitem']"));
  const key = async (el: Element, k: string) => {
    await act(async () => { el.dispatchEvent(new window.KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true })); });
  };
  const settle = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 30)); }); };
  return { window, doc, trigger, items, key, settle, selected, root };
}

describe("open picker (keyboard and a11y)", () => {
  it("opens, marks the current subject with a check plus aria-current, and moves with the arrow keys", async () => {
    const t = await mount("code");
    const trigger = t.trigger();
    trigger.focus();
    await act(async () => { trigger.click(); });
    await t.settle();
    assert.equal(trigger.getAttribute("aria-expanded"), "true");
    const rows = t.items();
    assert.equal(rows.length, 3);
    assert.deepEqual(rows.map((r) => r.querySelector(".font-semibold")?.textContent), ["Math", "Programming", "English"]);
    assert.deepEqual(rows.map((r) => r.querySelector(".text-muted")?.textContent), ["Drills, review and mastery", "Coding drills and project labs", "Lessons and My words"]);
    assert.deepEqual(rows.map((r) => r.getAttribute("aria-current")), [null, "page", null]);
    assert.deepEqual(rows.map((r) => Boolean(r.querySelector(".lucide-check"))), [false, true, false], "check mark only on the current subject");
    assert.equal(t.doc.activeElement, rows[1], "focus starts on the current subject");
    await t.key(rows[1], "ArrowDown");
    assert.equal(t.doc.activeElement, rows[2]);
    await t.key(rows[2], "ArrowDown");
    assert.equal(t.doc.activeElement, rows[0], "wraps to the first row");
    await t.key(rows[0], "ArrowUp");
    assert.equal(t.doc.activeElement, rows[2], "wraps to the last row");
    await t.key(rows[2], "Home");
    assert.equal(t.doc.activeElement, rows[0]);
    assert.equal(rows[2].getAttribute("href"), "/english");
    assert.equal(rows[0].getAttribute("href"), ctx.mathHref);
  });

  it("Escape closes the list and returns focus to the trigger", async () => {
    const t = await mount("math");
    const trigger = t.trigger();
    trigger.focus();
    await act(async () => { trigger.click(); });
    await t.settle();
    assert.equal(t.items().length, 3);
    await t.key(t.items()[0], "Escape");
    await t.settle();
    assert.equal(t.items().length, 0, "list closed");
    assert.equal(trigger.getAttribute("aria-expanded"), "false");
    assert.equal(t.doc.activeElement, trigger, "focus returns to the trigger");
  });

  it("choosing a subject reports it and closes the list", async () => {
    const t = await mount("math");
    await act(async () => { t.trigger().click(); });
    await t.settle();
    const english = t.items()[2];
    await act(async () => { english.addEventListener("click", (e) => e.preventDefault()); english.click(); });
    await t.settle();
    assert.deepEqual(t.selected, ["english"]);
    assert.equal(t.items().length, 0);
  });
});
