import assert from "node:assert/strict";
import { beforeEach, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { buildEnglishCatalog } from "../src/lib/english/curriculum";
import { buildEnglishSearchEntries, buildEnglishTree, englishRowIdForPath, ENGLISH_PINNED } from "../src/lib/english/studioTree";
import { isEnglishHref } from "../src/lib/english/lastOpened";
import { parsePracticeParams } from "../src/lib/english/practiceTarget";

const TITLES = new Map([
  ["ENG-T01", "English A1 — Beginner"],
  ["ENG-T01-C01", "I am …"], ["ENG-T01-C02", "Great people"],
  ["ENG-T01-C01-U01", "Say where you're from"], ["ENG-T01-C01-U02", "Ask for and give personal information"],
  ["ENG-T01-C01-U03", "Check into a hotel"], ["ENG-T01-C01-U04", "Write a profile"],
  ["ENG-T01-C02-U01", "Talk about your family"],
  ["ENG-T09-C01-U01", "A unit whose topic has no title"],
]);
const catalog = () => buildEnglishCatalog(TITLES, ["ENG-T01-C01-U04"]);
const row = (unitCode: string, channels: string[] = ["reading", "writing"], combined = channels.includes("reading") && channels.includes("writing")) =>
  ({ unitCode, archetypes: [], selectableChannels: channels, combinedReadingWriting: combined, activeSessions: {} });
const WITH_QUESTIONS = [row("ENG-T01-C01-U01"), row("ENG-T01-C01-U04", ["writing"])];

it("builds the catalog from existing titles only: no ids, nothing invented", () => {
  const c = catalog();
  assert.deepEqual(c.topics.map((t) => t.code), ["ENG-T01"]);
  assert.deepEqual(c.topics[0].chapters.map((ch) => ch.units.length), [4, 1]);
  assert.deepEqual(c.pages, ["ENG-T01-C01-U04"]);
  assert.equal(JSON.stringify(c).includes("ENG-T09"), false, "a unit without topic and chapter titles is not listed");
  assert.deepEqual(Object.keys(c).sort(), ["pages", "topics"]);
});

type UnitGroup = Extract<ReturnType<typeof buildEnglishTree>["groups"][number]["chapters"][number]["entries"][number], { kind: "unit-group" }>;
const unitGroups = (tree: ReturnType<typeof buildEnglishTree>) =>
  Object.fromEntries(tree.groups[0].chapters[0].entries.map((e) => [(e as UnitGroup).unitCode, e as UnitGroup]));

it("builds the ENG tree Topic > Chapter > Unit > skill: Reading, Writing, Listening, Mixed", () => {
  const tree = buildEnglishTree(catalog(), WITH_QUESTIONS);
  assert.equal(tree.groups[0].topicTitle, "English A1 — Beginner");
  const byUnit = unitGroups(tree);
  const u1 = byUnit["ENG-T01-C01-U01"];
  assert.equal(u1.inlineInChapter, false);
  assert.deepEqual(u1.items.map((i) => i.setLabel), ["Reading", "Writing", "Listening", "Mixed"]);
  assert.equal(tree.hrefById.get("eng-skill:ENG-T01-C01-U01:reading"), "/english/practice?unit=ENG-T01-C01-U01&channel=reading");
  assert.equal(tree.hrefById.get("eng-skill:ENG-T01-C01-U01:mixed"), "/english/practice?unit=ENG-T01-C01-U01&channel=mixed");
  assert.equal(byUnit["ENG-T01-C01-U02"].empty, true, "a unit with no questions is greyed");
  assert.equal(tree.hrefById.has("eng-skill:ENG-T01-C01-U02:reading"), false);
});

it("Listening is always greyed and opens nothing", () => {
  const tree = buildEnglishTree(catalog(), WITH_QUESTIONS);
  const listening = unitGroups(tree)["ENG-T01-C01-U01"].items[2];
  assert.equal(listening.setLabel, "Listening");
  assert.equal(listening.disabled, true);
  assert.equal(tree.hrefById.has("eng-skill:ENG-T01-C01-U01:listening"), false);
});

it("a skill with no items is greyed, and Mixed needs both Reading and Writing", () => {
  const tree = buildEnglishTree(catalog(), WITH_QUESTIONS);
  const u4 = unitGroups(tree)["ENG-T01-C01-U04"].items; // writing only
  assert.deepEqual(u4.map((i) => !!i.disabled), [true, false, true, true]);
  assert.equal(tree.hrefById.has("eng-skill:ENG-T01-C01-U04:reading"), false);
  assert.equal(tree.hrefById.has("eng-skill:ENG-T01-C01-U04:mixed"), false);
  assert.equal(tree.hrefById.get("eng-skill:ENG-T01-C01-U04:writing"), "/english/practice?unit=ENG-T01-C01-U04&channel=writing");
  // both skills selectable but the engine says they cannot be combined: Mixed stays greyed
  const noCombo = buildEnglishTree(catalog(), [row("ENG-T01-C01-U01", ["reading", "writing"], false)]);
  assert.equal(unitGroups(noCombo)["ENG-T01-C01-U01"].items[3].disabled, true);
  // reading only: Mixed greyed
  const readingOnly = buildEnglishTree(catalog(), [row("ENG-T01-C01-U01", ["reading"], true)]);
  assert.deepEqual(unitGroups(readingOnly)["ENG-T01-C01-U01"].items.map((i) => !!i.disabled), [false, true, true, true]);
});

it("a unit's Stage B writing drill is a leaf under its Writing skill, built from the catalog, and keeps Mixed as it was", () => {
  const tree = buildEnglishTree(catalog(), WITH_QUESTIONS); // U04: writing items only, and a drill page
  const u4 = unitGroups(tree)["ENG-T01-C01-U04"].items;
  const writing = u4[1];
  assert.equal(writing.setLabel, "Writing");
  assert.deepEqual(writing.children?.map((c) => c.setLabel), ["Practice", "Write a profile"], "the drill title comes from the catalog");
  assert.equal(tree.hrefById.get("eng-drill:ENG-T01-C01-U04"), "/english/ENG-T01-C01-U04");
  assert.equal(tree.hrefById.get("eng-skill:ENG-T01-C01-U04:writing"), "/english/practice?unit=ENG-T01-C01-U04&channel=writing");
  assert.equal(u4[3].disabled, true, "Mixed still needs both Reading and Writing bank items");
  // a unit without the drill keeps a plain Writing leaf
  assert.equal(unitGroups(tree)["ENG-T01-C01-U01"].items[1].children, undefined);
  // the drill alone makes Writing available, even when the bank has no writing items
  const bankless = buildEnglishTree(catalog(), [row("ENG-T01-C01-U04", [])]);
  const w = unitGroups(bankless)["ENG-T01-C01-U04"].items;
  assert.deepEqual(w[1].children?.map((c) => c.setLabel), ["Write a profile"]);
  assert.deepEqual(w.map((i) => !!i.disabled), [true, false, true, true]);
  const noRow = buildEnglishTree(catalog(), []);
  assert.deepEqual(unitGroups(noRow)["ENG-T01-C01-U04"].items[1].children?.map((c) => c.setLabel), ["Write a profile"], "listed with no bank row at all");
  assert.equal(englishRowIdForPath("/english/ENG-T01-C01-U04", null), "eng-drill:ENG-T01-C01-U04");
  assert.equal(isEnglishHref("/english/ENG-T01-C01-U04"), true);
});

it("keeps the tree usable without the catalog and never shows a unit as empty by guessing", () => {
  const tree = buildEnglishTree(null, WITH_QUESTIONS);
  const units = tree.groups[0].chapters[0].entries.map((e) => (e as { unitCode: string }).unitCode);
  assert.deepEqual(units, ["ENG-T01-C01-U01", "ENG-T01-C01-U04"]);
  assert.equal(tree.groups[0].topicTitle, "ENG-T01");
});

it("zero-leak: the tree and catalog carry only codes, titles and links", () => {
  const text = JSON.stringify([catalog(), buildEnglishTree(catalog(), WITH_QUESTIONS).groups]);
  for (const name of ["answerIndex", "answerText", "answerPairs", "acceptedAnswers", "exampleAnswer", "explanation", "trapTag", "accepted", "42b3818f"]) {
    assert.equal(text.includes(name), false, name);
  }
});

it("no committed file carries the demo word (it lives only in a gitignored local file)", async () => {
  const { existsSync, readFileSync } = await import("node:fs");
  const { execFileSync } = await import("node:child_process");
  const local = "progress/_english/demo_word.txt";
  const probes: string[] = [];
  const root = execFileSync("git", ["rev-parse", "--show-toplevel"], { encoding: "utf8" }).trim();
  const file = process.env.PROGRESS_DIR ? `${process.env.PROGRESS_DIR}/_english/demo_word.txt` : `${root}/${local}`;
  if (existsSync(file)) {
    const word = readFileSync(file, "utf8").trim();
    if (word.length >= 3) probes.push(word);
    if (!process.env.PROGRESS_DIR) execFileSync("git", ["check-ignore", "-q", local], { cwd: root });
  }
  for (const word of probes) {
    let hits = "";
    try { hits = execFileSync("git", ["grep", "-il", "--", word], { cwd: root, encoding: "utf8" }); } catch { /* exit 1 = no match */ }
    assert.equal(hits.trim(), "", "tracked files must not contain the demo word");
  }
});

it("DEMO: without the flag there are no demo children and the route says so", async () => {
  const { applyDemoTree } = await import("../src/lib/english/demoTree");
  const tree = buildEnglishTree(catalog(), WITH_QUESTIONS);
  assert.equal(applyDemoTree(tree, null), tree);
  assert.equal(applyDemoTree(tree, { enabled: false }), tree);
  const saved = process.env.ENGLISH_TREE_DEMO;
  delete process.env.ENGLISH_TREE_DEMO;
  const { GET } = await import("../src/app/api/english/demo-tree/route");
  assert.deepEqual(await GET().json(), { enabled: false });
  if (saved !== undefined) process.env.ENGLISH_TREE_DEMO = saved;
  const on = applyDemoTree(tree, { enabled: true, word: "Sample" });
  const reading = (on.groups[0].chapters[0].entries[0] as UnitGroup).items[0];
  assert.deepEqual(reading.children?.map((c) => c.setLabel), ["Set 1", "Set 2", "Set 3"]);
  assert.equal(on.groups[1].topicTitle, "Word drills");
  assert.equal(JSON.stringify(applyDemoTree(tree, { enabled: true })).includes("Word drills"), false, "no word: no Word drills group");
});

/** A tree whose skill rows hold Set leaves (the depth-5 path). Built by hand, so it does not depend on demo data. */
function branchFixture() {
  const tree = buildEnglishTree(catalog(), [row("ENG-T01-C01-U01")]);
  const unit = tree.groups[0].chapters[0].entries.find((e) => e.kind === "unit-group" && e.unitCode === "ENG-T01-C01-U01") as UnitGroup;
  const reading = unit.items[0];
  unit.items[0] = {
    ...reading, branchCode: reading.item.id,
    children: [1, 2].map((n) => ({ item: { ...reading.item, id: `fixture-set:${n}`, title: `Set ${n}` }, setLabel: `Set ${n}`, setNumber: n })),
  };
  return { tree, reading };
}

it("a skill that holds leaves is a depth-4 branch and its leaves sit at depth 5, shown only when it is open", async () => {
  const { buildVisibleTreeRows, resolveTreeKeyAction } = await import("../src/lib/drillGrouping");
  const { tree, reading } = branchFixture();
  const base = { topicGroups: tree.groups, currentId: "", expandedTopics: new Set(["ENG-T01"]), expandedChapters: new Set(["ENG-T01-C01"]) };
  const closed = buildVisibleTreeRows({ ...base, expandedUnits: new Set(["ENG-T01-C01-U01"]) });
  const skill = closed.find((r) => r.nodeId === `skill:${reading.item.id}`)!;
  assert.ok(skill, "the skill is a row");
  assert.equal(skill.level, 4);
  assert.equal(skill.expandable, true);
  assert.equal(skill.expanded, false);
  assert.equal(closed.some((r) => r.nodeId.includes("fixture-set")), false, "closed: no leaves");
  const open = buildVisibleTreeRows({ ...base, expandedUnits: new Set(["ENG-T01-C01-U01", reading.item.id]) });
  const leaves = open.filter((r) => r.nodeId.includes("fixture-set"));
  assert.deepEqual(leaves.map((r) => r.level), [5, 5]);
  assert.equal(open.filter((r) => r.nodeId === "empty-skill:eng-skill:ENG-T01-C01-U01:listening").length + open.filter((r) => /listening/.test(r.nodeId)).length, 0, "a greyed skill is not a keyboard stop");
  // keyboard: Right opens the closed skill, Left closes the open one, Left on a leaf goes back to its skill
  assert.deepEqual(resolveTreeKeyAction(closed, skill.nodeId, "ArrowRight"), { type: "expand", nodeKind: "unit", code: reading.item.id });
  assert.deepEqual(resolveTreeKeyAction(open, skill.nodeId, "ArrowLeft"), { type: "collapse", nodeKind: "unit", code: reading.item.id });
  assert.deepEqual(resolveTreeKeyAction(open, leaves[0].nodeId, "ArrowLeft"), { type: "focus", nodeId: skill.nodeId });
});

it("the shared tree renders a skill branch with depth-5 leaves, and a click on a leaf or the branch is routed", async () => {
  const { CurriculumTreeGroups } = await import("../src/components/shell/CurriculumTree");
  const { createRoot } = await import("react-dom/client");
  const { tree, reading } = branchFixture();
  const calls = { pick: [] as string[], toggle: [] as string[] };
  const el = dom.window.document.createElement("div");
  dom.window.document.body.appendChild(el);
  await act(async () => createRoot(el).render(
    <div role="tree">
      <CurriculumTreeGroups groups={tree.groups} isSidebar selectedId="" activeNodeId={null} isSearching={false}
        expandedTopics={new Set(["ENG-T01"])} expandedChapters={new Set(["ENG-T01-C01"])} expandedUnits={new Set(["ENG-T01-C01-U01", reading.item.id])}
        onToggleBranch={(kind, code) => calls.toggle.push(`${kind}:${code}`)} onPickLeaf={(id) => calls.pick.push(id)}
        registerNodeRef={() => {}} getRowDetails={() => ({})} />
    </div>,
  ));
  const all = Array.from(el.querySelectorAll<HTMLElement>('[role="treeitem"]'));
  const set1 = all.find((n) => n.textContent?.includes("Set 1"))!;
  assert.equal(set1.getAttribute("aria-level"), "5");
  const skill = all.find((n) => n.getAttribute("aria-level") === "4" && n.textContent?.includes("Reading"))!;
  assert.equal(skill.getAttribute("aria-expanded"), "true");
  assert.equal(el.textContent?.includes("Not started"), false, "skill rows carry no invented progress words");
  await act(async () => set1.click());
  await act(async () => skill.click());
  assert.deepEqual(calls.pick, ["fixture-set:1"]);
  assert.deepEqual(calls.toggle, [`unit:${reading.item.id}`]);
});

it("maps a URL to the tree row it belongs to, and only reopens known English pages", () => {
  assert.equal(englishRowIdForPath("/english", null), "eng:practice");
  assert.equal(englishRowIdForPath("/english/practice", null), "eng:practice");
  assert.equal(englishRowIdForPath("/english/practice", "ENG-T01-C01-U01", "reading"), "eng-skill:ENG-T01-C01-U01:reading");
  assert.equal(englishRowIdForPath("/english/practice", "ENG-T01-C01-U01", "mixed"), "eng-skill:ENG-T01-C01-U01:mixed");
  assert.equal(englishRowIdForPath("/english/practice", "ENG-T01-C01-U01", "listening"), "eng:practice", "listening is not a channel");
  assert.equal(englishRowIdForPath("/english/practice", "nonsense", "reading"), "eng:practice");
  assert.equal(englishRowIdForPath("/english/words", null), "eng:words");
  assert.deepEqual(ENGLISH_PINNED.map((r) => r.href), ["/english/practice", "/english/words", "/english/sentences"]);
  assert.equal(isEnglishHref("/english/practice?unit=ENG-T01-C01-U01&channel=mixed"), true);
  assert.equal(isEnglishHref("/english/practice?unit=ENG-T01-C01-U01"), true);
  assert.equal(isEnglishHref("/english/words"), true);
  for (const bad of ["https://evil.test/", "//evil.test", "/math/x", "/english/practice?unit=x", "/english/practice?unit=ENG-T01-C01-U01&channel=evil", "/english/practice?channel=reading", "/english/../x", null]) assert.equal(isEnglishHref(bad), false, String(bad));
});

it("the URL allowlist: a bad unit drops both values, a bad channel is dropped alone", () => {
  const got = (u: unknown, c: unknown) => { const r = parsePracticeParams(u as never, c as never); return [r.unit, r.channel]; };
  assert.deepEqual(got("ENG-T01-C01-U01", "writing"), ["ENG-T01-C01-U01", "writing"]);
  assert.deepEqual(got("ENG-T01-C01-U01", "listening"), ["ENG-T01-C01-U01", undefined]);
  assert.deepEqual(got("ENG-T01-C01-U01", "<script>"), ["ENG-T01-C01-U01", undefined]);
  assert.deepEqual(got("../x", "reading"), [undefined, undefined]);
  assert.deepEqual(got(undefined, "reading"), [undefined, undefined]);
  assert.deepEqual(got(["ENG-T01-C01-U01"], "reading"), [undefined, undefined]);
});

// ---- Rendered shell ----
let dom: JSDOM;
beforeEach(() => {
  dom = new JSDOM("<!doctype html><div id='root'></div>", { url: "http://localhost/english/practice", pretendToBeVisual: true });
  Object.assign(globalThis, { window: dom.window, self: dom.window, IS_REACT_ACT_ENVIRONMENT: true });
  for (const key of ["document", "navigator", "HTMLElement", "Element", "Node", "Event", "KeyboardEvent", "MouseEvent", "MutationObserver", "NodeFilter", "CustomEvent", "HTMLInputElement", "HTMLTextAreaElement", "SVGElement"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: dom.window[key] });
  }
  for (const key of ["getComputedStyle", "requestAnimationFrame", "cancelAnimationFrame"] as const) {
    Object.defineProperty(globalThis, key, { configurable: true, value: dom.window[key].bind(dom.window) });
  }
});

async function mountShell(pathname = "/english/practice") {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (url: string) => {
    const u = String(url);
    const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
    if (u.startsWith("/api/english/practice")) return json({ today: "2026-12-09", units: WITH_QUESTIONS });
    if (u.startsWith("/api/english/curriculum")) return json(catalog());
    if (u.startsWith("/api/drills")) return json({ drills: [] });
    return json({});
  }) as unknown as typeof fetch;
  const pushed: string[] = [];
  const { createRoot } = await import("react-dom/client");
  const { AppRouterContext } = await import("next/dist/shared/lib/app-router-context.shared-runtime");
  const { PathnameContext, SearchParamsContext } = await import("next/dist/shared/lib/hooks-client-context.shared-runtime");
  const { MotionProvider } = await import("../src/components/motion/MotionProvider");
  const { EnglishShell } = await import("../src/components/english/EnglishShell");
  const router = { push: (h: string) => { pushed.push(h); }, replace: () => {}, back: () => {}, forward: () => {}, refresh: () => {}, prefetch: () => {} };
  const el = dom.window.document.createElement("div");
  dom.window.document.body.appendChild(el);
  const root = createRoot(el);
  await act(async () => root.render(
    <AppRouterContext.Provider value={router as never}>
      <PathnameContext.Provider value={pathname}>
        <SearchParamsContext.Provider value={new URLSearchParams() as never}>
          <MotionProvider><EnglishShell><p>centre content</p></EnglishShell></MotionProvider>
        </SearchParamsContext.Provider>
      </PathnameContext.Provider>
    </AppRouterContext.Provider>,
  ));
  await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
  return { el, pushed, unmount: async () => { await act(async () => root.unmount()); globalThis.fetch = originalFetch; el.remove(); } };
}
const aside = (el: HTMLElement) => Array.from(el.querySelectorAll("aside")).find((a) => a.getAttribute("aria-label") === "Side panel");

it("shows the 3 panes: pinned rows, the shared tree with greyed units, the page, and the review panel on the right", async () => {
  const { el, pushed, unmount } = await mountShell();
  const pinned = Array.from(el.querySelectorAll("[data-sidebar-pinned]")).map((a) => a.textContent);
  assert.deepEqual(pinned, ["Practice", "My words", "Sentence Builder"]);
  assert.match(el.textContent ?? "", /centre content/);
  assert.match(aside(el)?.textContent ?? "", /Due today/, "right panel holds the review panel");
  assert.match(aside(el)?.textContent ?? "", /What I get wrong/);
  const tree = el.querySelector('[role="tree"]')!;
  assert.ok(tree.querySelector('[data-empty-unit="ENG-T01-C01-U02"]'), "unit without questions is greyed");
  const wrapper = tree.querySelector<HTMLElement>('[data-empty-unit="ENG-T01-C01-U02"]')!;
  const empty = Array.from(tree.querySelectorAll<HTMLElement>('[role="treeitem"]')).find((n) => n.textContent?.includes("Ask for and give"))!;
  assert.equal(empty.getAttribute("aria-disabled"), "true");
  assert.equal(empty.getAttribute("tabindex"), "-1", "does not take Tab focus");
  assert.equal((empty as HTMLButtonElement).disabled, true);
  assert.match(empty.textContent ?? "", /No questions yet/);
  await act(async () => { wrapper.click(); empty.click(); });
  assert.deepEqual(pushed, [], "a greyed unit opens nothing");
  const items = () => Array.from(tree.querySelectorAll<HTMLElement>('[role="treeitem"]'));
  const unit = items().find((n) => n.textContent?.includes("Say where you're from"))!;
  await act(async () => unit.click());
  const skills = items().filter((n) => /(Reading|Writing|Listening|Mixed)/.test(n.textContent ?? ""));
  for (const label of ["Reading", "Writing", "Listening", "Mixed"]) assert.ok(skills.some((n) => n.textContent?.includes(label)), label);
  const listening = tree.querySelector<HTMLElement>('[data-empty-skill="eng-skill:ENG-T01-C01-U01:listening"]');
  assert.ok(listening, "Listening is greyed");
  const listeningRow = skills.find((n) => n.textContent?.startsWith("Listening"))!;
  assert.equal(listeningRow.getAttribute("aria-disabled"), "true");
  await act(async () => listeningRow.click());
  assert.deepEqual(pushed, [], "Listening opens nothing");
  await act(async () => skills.find((n) => n.textContent?.endsWith("Mixed"))!.click());
  assert.deepEqual(pushed, ["/english/practice?unit=ENG-T01-C01-U01&channel=mixed"]);
  // Unit 4: open Writing, then the drill leaf opens the existing page in the centre
  const writing = items().filter((n) => n.getAttribute("aria-level") === "4" && /Writing/.test(n.textContent ?? "") && n.getAttribute("aria-expanded") !== null).pop()!;
  await act(async () => writing.click());
  const drill = items().find((n) => n.getAttribute("aria-level") === "5" && /Write a profile/.test(n.textContent ?? ""))!;
  assert.ok(drill, "the drill leaf renders under Writing");
  await act(async () => drill.click());
  assert.equal(pushed[pushed.length - 1], "/english/ENG-T01-C01-U04");
  await unmount();
});

it("the header + is icon-only, labelled and opens the New word dialog", async () => {
  const { el, unmount } = await mountShell();
  const plus = el.querySelector<HTMLButtonElement>('header button[aria-label="New word"]')!;
  assert.ok(plus, "+ button is in the header");
  assert.equal(plus.textContent?.trim(), "", "icon only: no visible text");
  assert.match(plus.className, /size-touch/);
  assert.match(plus.className, /lg:size-control-sm/);
  assert.match(plus.className, /bg-accent-primary/, "primary look");
  assert.equal(dom.window.document.querySelector('[role="dialog"]'), null);
  await act(async () => plus.click());
  const dialog = dom.window.document.querySelector('[role="dialog"]');
  assert.ok(dialog, "dialog opens");
  assert.match(dialog!.textContent ?? "", /New word/);
  await unmount();
});

it("the right-panel toggle persists across a reload", async () => {
  dom.window.localStorage.clear();
  let shell = await mountShell();
  let toggle = shell.el.querySelector<HTMLButtonElement>('header button[aria-label="Side panel"]')!;
  assert.equal(toggle.getAttribute("aria-pressed"), "true");
  assert.equal(aside(shell.el)?.getAttribute("aria-hidden"), null);
  await act(async () => toggle.click());
  assert.equal(toggle.getAttribute("aria-pressed"), "false");
  assert.equal(aside(shell.el)?.getAttribute("aria-hidden"), "true");
  assert.equal(dom.window.localStorage.getItem("practice-studio:right-panel-open"), "false");
  await shell.unmount();

  shell = await mountShell();
  toggle = shell.el.querySelector<HTMLButtonElement>('header button[aria-label="Side panel"]')!;
  assert.equal(toggle.getAttribute("aria-pressed"), "false", "still closed after remount");
  await act(async () => toggle.click());
  assert.equal(dom.window.localStorage.getItem("practice-studio:right-panel-open"), "true");
  await shell.unmount();
});

async function mountPlain(node: (ctx: { replaced: string[] }) => React.ReactElement, fetcher: (u: string) => unknown) {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (url: string) => new Response(JSON.stringify(fetcher(String(url))), { status: 200 })) as unknown as typeof fetch;
  const replaced: string[] = [];
  const { createRoot } = await import("react-dom/client");
  const { AppRouterContext } = await import("next/dist/shared/lib/app-router-context.shared-runtime");
  const router = { push: () => {}, replace: (h: string) => { replaced.push(h); }, back: () => {}, forward: () => {}, refresh: () => {}, prefetch: () => {} };
  const el = dom.window.document.createElement("div");
  dom.window.document.body.appendChild(el);
  const root = createRoot(el);
  await act(async () => root.render(<AppRouterContext.Provider value={router as never}>{node({ replaced })}</AppRouterContext.Provider>));
  await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
  return { el, replaced, unmount: async () => { await act(async () => root.unmount()); globalThis.fetch = originalFetch; el.remove(); } };
}
const unitRow = (unitCode: string) => ({ unitCode, archetypes: [{ archetypeKey: "k", name: `Name ${unitCode}` }], selectableChannels: ["reading", "writing"], combinedReadingWriting: true, activeSessions: {} });

it("/english reopens the last English page, and shows Practice when there is none", async () => {
  const { EnglishHome } = await import("../src/components/english/EnglishHome");
  const api = (u: string) => (u.startsWith("/api/english/practice") ? { units: [unitRow("ENG-T01-C01-U01")] } : {});
  dom.window.localStorage.clear();
  let view = await mountPlain(() => <EnglishHome />, api);
  assert.deepEqual(view.replaced, ["/english/practice?unit=ENG-T01-C01-U01&channel=reading"], "no saved page: Practice opens the first unit and skill that has items");
  await view.unmount();

  dom.window.localStorage.setItem("practice-studio:english-last", "/english/words");
  view = await mountPlain(() => <EnglishHome />, api);
  assert.deepEqual(view.replaced, ["/english/words"]);
  await view.unmount();

  dom.window.localStorage.setItem("practice-studio:english-last", "https://evil.test/");
  view = await mountPlain(() => <EnglishHome />, api);
  assert.deepEqual(view.replaced, ["/english/practice?unit=ENG-T01-C01-U01&channel=reading"], "an unknown saved value is ignored: Practice opens instead");
  await view.unmount();
});

it("the centre shows the questions of the picked drill: no unit list and no skill choice in the page", async () => {
  const { PracticeSessionClient } = await import("../src/components/english/PracticeSessionClient");
  const api = (u: string) => (u.startsWith("/api/english/practice") ? { units: [unitRow("ENG-T01-C01-U01"), unitRow("ENG-T01-C01-U04")] } : {});
  const view = await mountPlain(() => <PracticeSessionClient unit="ENG-T01-C01-U04" channel="reading" />, api);
  assert.equal(view.el.querySelectorAll('input[type="radio"][name="unit"], input[name="channel"]').length, 0);
  assert.equal(Array.from(view.el.querySelectorAll("button")).some((b) => b.textContent === "Start"), false);
  assert.deepEqual(view.replaced, [], "a complete URL is not rewritten");
  await view.unmount();
});

it("no in-page English link targets the bare /english home (it redirects back to the last page)", async () => {
  const { readFileSync, readdirSync } = await import("node:fs");
  const dir = "src/components/english/";
  const bare = /(?:href|to)=(?:"\/english"|\{"\/english"\}|\{'\/english'\})/;
  const offenders = readdirSync(dir)
    .filter((f) => f.endsWith(".tsx") && f !== "EnglishHome.tsx")
    .filter((f) => bare.test(readFileSync(dir + f, "utf8")));
  assert.deepEqual(offenders, []);
});

it("the header + announces a saved word so an open My words page reloads its plan", async () => {
  const { readFileSync } = await import("node:fs");
  const dialog = readFileSync("src/components/english/NewWordDialog.tsx", "utf8");
  const words = readFileSync("src/components/english/WordSessionClient.tsx", "utf8");
  assert.match(dialog, /dispatchEvent\(new Event\(WORD_ADDED_EVENT\)\)/);
  assert.match(words, /addEventListener\(WORD_ADDED_EVENT/);
  assert.match(words, /removeEventListener\(WORD_ADDED_EVENT/);
  assert.equal((words.match(/<NewWordButton variant="outline"/g) ?? []).length, 0, "no second New word button in the page header");
});

it("search entries cover the pinned rows, Topic, Chapter, Unit and the skills; greyed ones open nothing", () => {
  const entries = buildEnglishSearchEntries(buildEnglishTree(catalog(), WITH_QUESTIONS));
  const byId = new Map(entries.map((e) => [e.id, e]));
  assert.equal(byId.get("eng:words")?.href, "/english/words");
  assert.equal(byId.get("ENG-T01")?.title, "English A1 — Beginner");
  assert.equal(byId.get("ENG-T01")?.href, "/english/practice?unit=ENG-T01-C01-U01&channel=reading", "a Topic opens its first available page");
  assert.equal(byId.get("ENG-T01-C01")?.title, "I am …");
  assert.equal(byId.get("ENG-T01-C01-U01")?.href, "/english/practice?unit=ENG-T01-C01-U01&channel=reading");
  assert.equal(byId.get("eng-skill:ENG-T01-C01-U01:mixed")?.href, "/english/practice?unit=ENG-T01-C01-U01&channel=mixed");
  assert.equal(byId.get("eng-skill:ENG-T01-C01-U01:listening")?.disabled, true);
  assert.equal(byId.get("eng-skill:ENG-T01-C01-U01:listening")?.href, "");
  assert.equal(byId.get("ENG-T01-C01-U02")?.disabled, true, "a unit with no questions is greyed");
  assert.equal(byId.get("eng-drill:ENG-T01-C01-U04")?.href, "/english/ENG-T01-C01-U04");
  assert.equal(byId.get("eng-drill:ENG-T01-C01-U04")?.title, "Write a profile · Writing · Write a profile");
  assert.ok(entries.every((e) => e.workspace === "english"));
});

it("the sidebar Search opens the shared palette with English results; a result navigates and a greyed one does not", async () => {
  (globalThis as { ResizeObserver?: unknown }).ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
  dom.window.HTMLElement.prototype.scrollIntoView = () => {};
  const { el, pushed, unmount } = await mountShell();
  const trigger = Array.from(el.querySelectorAll<HTMLElement>("aside button")).find((b) => /Search/.test(b.textContent ?? ""))!;
  assert.ok(trigger, "the shared Search trigger is in the sidebar");
  await act(async () => trigger.click());
  const doc = dom.window.document;
  assert.ok(doc.querySelector('[role="dialog"]'), "palette opens");
  const options = () => Array.from(doc.querySelectorAll<HTMLElement>('[role="option"]'));
  const named = (text: string) => options().find((o) => (o.textContent ?? "").includes(text))!;
  assert.ok(named("Sentence Builder") && named("Say where you're from · Reading"), "English entries are listed");
  const listening = named("Say where you're from · Listening");
  assert.equal(listening.getAttribute("aria-disabled"), "true");
  await act(async () => listening.click());
  assert.deepEqual(pushed, [], "a greyed result opens nothing");
  await act(async () => named("Say where you're from · Mixed").click());
  assert.deepEqual(pushed, ["/english/practice?unit=ENG-T01-C01-U01&channel=mixed"]);
  await unmount();
});

it("on a phone the side-panel toggle follows the review drawer, not the desktop column", async () => {
  Object.defineProperty(dom.window, "matchMedia", { configurable: true, value: () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }) });
  const { el, unmount } = await mountShell();
  try {
    const toggle = () => Array.from(el.querySelectorAll("button")).find((b) => b.getAttribute("aria-label") === "Side panel")!;
    assert.ok(toggle(), "toggle exists on a phone");
    assert.equal(toggle().getAttribute("aria-pressed"), "false", "drawer closed");
    await act(async () => { toggle().click(); });
    assert.equal(toggle().getAttribute("aria-pressed"), "true", "drawer open");
    assert.match(dom.window.document.body.textContent ?? "", /Due today & What I get wrong/);
    await act(async () => { toggle().click(); });
    assert.equal(toggle().getAttribute("aria-pressed"), "false", "drawer closed again");
  } finally { await unmount(); }
});
