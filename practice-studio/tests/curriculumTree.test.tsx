import assert from "node:assert/strict";
import { afterEach, beforeEach, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import {
  buildPickerSections,
  buildVisibleTreeRows,
  collectAllTreeCodes,
  normalizeDrillPickerItems,
  resolveTreeKeyAction,
  type PickerItem,
  type PickerTopicGroup,
} from "../src/lib/drillGrouping";
import type { DrillListItem } from "../src/types/drill";

const drill = (drillId: string, unitCode: string, unitTitle: string, o: Partial<DrillListItem> = {}): DrillListItem => ({
  drillId, subject: unitCode.startsWith("PRG-") ? "PRG" : "MATH", unitCode, unitTitle, createdAt: "2026-11-17", questionCount: 5,
  difficultyMode: "Mixed", practiceStatus: "Ready", score: 0, maxScore: 5, answeredCount: 0, localFilePath: "", ...o,
});
const mth = [
  drill("DRL-MTH-T02-C01-U01-03", "MTH-T02-C01-U01", "Complex Numbers", { topicCode: "MTH-T02", topicTitle: "Algebra", chapterCode: "MTH-T02-C01", chapterTitle: "Equations" }),
  drill("DRL-MTH-T02-C01-U01-04", "MTH-T02-C01-U01", "Complex Numbers", { topicCode: "MTH-T02", topicTitle: "Algebra", chapterCode: "MTH-T02-C01", chapterTitle: "Equations" }),
];
const prg = [drill("DRL-PRG-T01-C01-U02-01", "PRG-T01-C01-U02", "Closures", { topicCode: "PRG-T01", topicTitle: "JavaScript", chapterCode: "PRG-T01-C01", chapterTitle: "Functions" })];

const groupsOf = (drills: DrillListItem[], currentId: string) =>
  buildPickerSections({ items: normalizeDrillPickerItems(drills), currentId, recentIds: [], search: "", filter: "ALL" }).topicGroups;

/** ENG-shaped data: two units with questions and one without (greyed). Same structure as MTH and PRG. */
function engGroups(): PickerTopicGroup[] {
  const item = (id: string, unit: string): PickerItem => ({
    kind: "drill", subject: "ENG" as never, id, title: "Practice", setLabel: null, unitCode: unit, chapterCode: "ENG-T01-C01",
    chapterTitle: "Introductions", topicCode: "ENG-T01", topicTitle: "Starting out", practiceStatus: "Ready", score: 0, maxScore: 0,
  } as PickerItem);
  const unit = (code: string, title: string, items: PickerItem[]) => ({
    kind: "unit-group" as const, key: code, unitCode: code, unitTitle: title, inlineInChapter: false, containsCurrent: false,
    items: items.map((i) => ({ item: i, setLabel: "Practice", setNumber: null })), ...(items.length ? {} : { empty: true }),
  });
  return [{
    topicCode: "ENG-T01", topicTitle: "Starting out", itemCount: 2, containsCurrent: false,
    chapters: [{
      chapterCode: "ENG-T01-C01", chapterTitle: "Introductions", itemCount: 2, containsCurrent: false,
      entries: [
        unit("ENG-T01-C01-U01", "From and nationality", [item("eng-u01", "ENG-T01-C01-U01")]),
        unit("ENG-T01-C01-U02", "Jobs", []),
        unit("ENG-T01-C01-U03", "Family", [item("eng-u03", "ENG-T01-C01-U03")]),
      ],
    }],
  }];
}

let dom: JSDOM;
beforeEach(() => {
  dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost/", pretendToBeVisual: true });
  Object.assign(globalThis, { window: dom.window, self: dom.window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "KeyboardEvent", "MouseEvent"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: dom.window[key] });
  }
});

async function mount(groups: PickerTopicGroup[], opts: { isSidebar?: boolean; selectedId?: string } = {}) {
  const { createRoot } = await import("react-dom/client");
  const { CurriculumTreeGroups } = await import("../src/components/shell/CurriculumTree");
  const calls = { pick: [] as string[], toggle: [] as string[] };
  const all = collectAllTreeCodes(groups);
  const el = dom.window.document.createElement("div");
  dom.window.document.body.appendChild(el);
  await act(async () => createRoot(el).render(
    <div role="tree">
      <CurriculumTreeGroups
        groups={groups} isSidebar={opts.isSidebar ?? true} selectedId={opts.selectedId ?? ""} activeNodeId={null} isSearching={false}
        expandedTopics={new Set(all.topicCodes)} expandedChapters={new Set(all.chapterCodes)} expandedUnits={new Set(all.unitCodes)}
        onToggleBranch={(kind, code) => calls.toggle.push(`${kind}:${code}`)}
        onPickLeaf={(id) => calls.pick.push(id)}
        registerNodeRef={() => {}}
        getRowDetails={() => ({})}
      />
    </div>,
  ));
  return { el, calls };
}
const items = (el: HTMLElement) => Array.from(el.querySelectorAll<HTMLElement>('[role="treeitem"]'));
const byText = (el: HTMLElement, text: string) => items(el).find((n) => n.textContent?.includes(text));

it("renders MTH and PRG data through the shared tree with levels, selection and picks", async () => {
  for (const [data, current, leafId] of [[mth, "DRL-MTH-T02-C01-U01-04", "DRL-MTH-T02-C01-U01-03"], [prg, "DRL-PRG-T01-C01-U02-01", "DRL-PRG-T01-C01-U02-01"]] as const) {
    const { el, calls } = await mount(groupsOf([...data], current), { selectedId: current });
    assert.deepEqual(items(el).slice(0, 3).map((n) => n.getAttribute("aria-level")), ["1", "2", "3"]);
    const selected = items(el).filter((n) => n.getAttribute("aria-selected") === "true");
    assert.equal(selected.length, 1);
    assert.equal(selected[0].getAttribute("aria-current"), "true");
    assert.equal(el.querySelectorAll("[data-empty-unit]").length, 0, "MTH and PRG list no empty units today");
    const leaf = el.querySelector<HTMLElement>(`[data-sidebar-leaf="${leafId}"] button, [data-sidebar-leaf="${leafId}"]`)!;
    assert.ok(leaf, "leaf row present");
    await act(async () => (leaf.querySelector("button") ?? leaf).click());
    assert.deepEqual(calls.pick, [leafId]);
    await act(async () => items(el)[0].click());
    assert.match(calls.toggle[0], /^topic:/);
  }
});

it("greys an ENG unit with no questions: not clickable, not focusable, skipped by arrow keys", async () => {
  for (const isSidebar of [true, false]) {
    const groups = engGroups();
    const { el, calls } = await mount(groups, { isSidebar });
    const empty = el.querySelector<HTMLElement>('[data-empty-unit="ENG-T01-C01-U02"]');
    assert.ok(empty, "empty unit is shown");
    const row = byText(el, "Jobs")!;
    assert.equal(row.getAttribute("aria-disabled"), "true");
    assert.equal(row.matches("button:not([disabled]), [tabindex]:not([tabindex='-1'])"), false, "cannot take Tab focus");
    if (isSidebar) assert.equal((row as HTMLButtonElement).disabled, true);
    assert.match(row.textContent ?? "", /No questions yet/);
    assert.equal(row.querySelector("[role=button], a"), null);
    await act(async () => row.click());
    await act(async () => empty.click());
    assert.deepEqual(calls.pick, []);
    assert.deepEqual(calls.toggle, []);
    // Units that do have questions still work.
    const family = byText(el, "Family")!;
    await act(async () => family.click());
    assert.deepEqual(calls.toggle, ["unit:ENG-T01-C01-U03"]);
  }
});

it("keeps empty units out of the keyboard model and the expand-all codes", () => {
  const groups = engGroups();
  const all = collectAllTreeCodes(groups);
  assert.deepEqual(all.unitCodes, ["ENG-T01-C01-U01", "ENG-T01-C01-U03"]);
  const rows = buildVisibleTreeRows({
    topicGroups: groups, currentId: "", expandedTopics: new Set(all.topicCodes), expandedChapters: new Set(all.chapterCodes), expandedUnits: new Set(),
  });
  const units = rows.filter((r) => r.kind === "unit").map((r) => (r as { unitCode: string }).unitCode);
  assert.deepEqual(units, ["ENG-T01-C01-U01", "ENG-T01-C01-U03"]);
  const first = rows.find((r) => r.kind === "unit")!;
  const action = resolveTreeKeyAction(rows, first.nodeId, "ArrowDown");
  assert.deepEqual(action, { type: "focus", nodeId: "unit:ENG-T01-C01-U03" });
});
