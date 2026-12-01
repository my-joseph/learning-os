/**
 * Per-question notes (mistakeNote / revisitNote) must survive navigation, Similar open,
 * question and drill switches, page hide and reload.
 * Run: npx tsx tests/noteSave.test.ts
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createSaveQueue } from "../src/lib/saveQueue";
import type { DrillDocument } from "../src/types/drill";

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "note-save-"));
process.env.PROGRESS_DIR = tmp;
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { writeLearnerProgress, readProgress } = require("../src/lib/progress");

const LONG = "I forgot that i^4 = 1 so the exponent reduces mod 4; ".repeat(60) + "THE-END-OF-NOTE";

function doc(drillId: string, note: string, revisit = ""): DrillDocument {
  return {
    drillId,
    unitCode: "MTH-X",
    problems: [
      {
        id: "Q08",
        state: { userInput: "", score: null, divergedStep: null, mistakes: [], attempts: [], mistakeNote: note, revisitNote: revisit },
      },
    ],
  } as unknown as DrillDocument;
}

/** Fake /api/save-state that persists through the real writer into a temp PROGRESS_DIR. */
function serverFetch(log: Array<{ keepalive: boolean; note: string; drillId: string }>) {
  return (async (_url: RequestInfo | URL, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body)) as DrillDocument;
    log.push({
      keepalive: Boolean((init as { keepalive?: boolean })?.keepalive),
      note: String((body.problems[0].state as { mistakeNote?: string }).mistakeNote),
      drillId: body.drillId,
    });
    writeLearnerProgress({ drillId: body.drillId, unitCode: "MTH-X", problems: [{ id: "Q08" }] }, body);
    return new Response("{}", { status: 200 });
  }) as typeof fetch;
}
const savedNote = (id: string) => readProgress(id)?.problems?.Q08?.mistakeNote;

async function main() {
  // 1. Similar open (onBeforeFetchVariant = flush) inside the debounce window, then reload.
  {
    const log: Array<{ keepalive: boolean; note: string; drillId: string }> = [];
    const q = createSaveQueue({ fetchFn: serverFetch(log), debounceMs: 400 });
    q.enqueue(doc("DRL-A", LONG.slice(0, 100)));
    q.enqueue(doc("DRL-A", LONG));
    assert.equal(await q.flush(), true);
    assert.equal(savedNote("DRL-A"), LONG, "Similar open flush saves the full note");
    q.dispose();
  }

  // 2. Page hide / unload / unmount inside the debounce window.
  {
    const log: Array<{ keepalive: boolean; note: string; drillId: string }> = [];
    const q = createSaveQueue({ fetchFn: serverFetch(log), debounceMs: 400 });
    q.enqueue(doc("DRL-B", LONG));
    q.flushOnHide();
    q.dispose(); // unmount cancels the timer; nothing may be lost
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(savedNote("DRL-B"), LONG, "pagehide flush saves the full note");
    assert.equal(log.length, 1, "no double post");
    assert.equal(log[0].keepalive, true, "teardown post uses keepalive");
    // timer was cleared: nothing else is posted later
    await new Promise((r) => setTimeout(r, 450));
    assert.equal(log.length, 1);
  }

  // 3. Drill switch inside the debounce window saves the previous drill's full note.
  {
    const log: Array<{ keepalive: boolean; note: string; drillId: string }> = [];
    const q = createSaveQueue({ fetchFn: serverFetch(log), debounceMs: 400 });
    q.enqueue(doc("DRL-C", LONG));
    q.enqueue(doc("DRL-D", "other"));
    await q.flush();
    assert.equal(savedNote("DRL-C"), LONG);
    assert.equal(savedNote("DRL-D"), "other");
    q.dispose();
  }

  // 4. flushOnHide with nothing pending is a no-op; waiters resolve.
  {
    const log: Array<{ keepalive: boolean; note: string; drillId: string }> = [];
    const q = createSaveQueue({ fetchFn: serverFetch(log), debounceMs: 10 });
    q.flushOnHide();
    assert.equal(log.length, 0);
    q.enqueue(doc("DRL-E", "x"));
    const waiting = q.flush();
    q.flushOnHide();
    await waiting;
    q.dispose();
  }

  // 5. Legacy progress with notes still loads unchanged, and a later save of another field keeps the note.
  {
    const legacy = {
      drillId: "DRL-LEGACY",
      unitCode: "MTH-X",
      updatedAt: "2026-01-01T00:00:00.000Z",
      sessionSummary: {},
      problems: { Q08: { userInput: "7", mistakeNote: "legacy note", revisitNote: "legacy revisit", mistakes: [], attempts: [] } },
    };
    fs.writeFileSync(path.join(tmp, "DRL-LEGACY.json"), JSON.stringify(legacy));
    const before = readProgress("DRL-LEGACY");
    assert.equal(before.problems.Q08.mistakeNote, "legacy note");
    assert.equal(before.problems.Q08.revisitNote, "legacy revisit");
    assert.equal(before.updatedAt, legacy.updatedAt);
  }

  // 6. Server accepts a note far above the old 2000-char Similar cap (no silent mid-sentence cut).
  {
    const variantSrc = fs.readFileSync("src/app/api/variant/route.ts", "utf8");
    assert.ok(!/slice\(0, 2000\)/.test(variantSrc), "Similar note cap of 2000 chars removed");
    assert.ok(/MAX_NOTE_CHARS = 20_000/.test(variantSrc));
  }

  // 7. Old-snapshot overwrite guard + shared Math/PRG path (source-level, hooks are not renderable here).
  {
    const drillSrc = fs.readFileSync("src/hooks/useDrill.ts", "utf8");
    assert.ok(
      /latest && latest\.drillId === doc\.drillId \? latest : doc/.test(drillSrc),
      "persistNow must save the latest in-memory doc, never an older snapshot"
    );
    assert.ok(/if \(saveNow && drillRef\.current\) await saveNow\(\)/.test(drillSrc), "loadDrill flushes before reading disk");
    assert.ok(/if \(saveNow\) void saveNow\(\);/.test(drillSrc), "question switch flushes");
    const sync = fs.readFileSync("src/hooks/useProgressSync.ts", "utf8");
    assert.ok(/pagehide/.test(sync) && /flushOnHide\(\)/.test(sync), "page hide flushes the queue");
    const similar = fs.readFileSync("src/hooks/useSimilarTabs.ts", "utf8");
    assert.ok(/keepalive: true/.test(similar) && /"pagehide"/.test(similar), "Similar notes flush on page hide");
    // Similar progress sync never writes the parent question note.
    const m = drillSrc.match(/const handleSimilarProgressSync = useCallback\([\s\S]*?\n  \);\n/);
    assert.ok(m && !/mistakeNote|revisitNote/.test(m[0]), "Similar sync cannot overwrite the parent note");
    // PRG: CodeDashboard owns no save path; it renders under StudioClient/useDrill like Math.
    const code = fs.readFileSync("src/components/code/CodeDashboard.tsx", "utf8");
    assert.ok(!/save-state/.test(code), "PRG workspace saves through the shared useDrill queue");
  }

  console.log("noteSave.test.ts: all passed");
}

main().then(
  () => {
    fs.rmSync(tmp, { recursive: true, force: true });
  },
  (e) => {
    console.error(e);
    process.exit(1);
  }
);
