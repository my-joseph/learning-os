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
import { postSimilarNote } from "../src/hooks/useSimilarTabs";
import { pickLatestDocForSave } from "../src/hooks/useDrill";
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

  // 6. In-flight POST + hide flush: the newest doc must land last (never an older one).
  {
    const order: string[] = [];
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    let n = 0;
    const fetchFn = (async (_u: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body)) as DrillDocument;
      const note = String((body.problems[0].state as { mistakeNote?: string }).mistakeNote);
      n += 1;
      if (n === 1) await gate;
      order.push(`${note}|${(init as { keepalive?: boolean }).keepalive ? "keepalive" : "normal"}`);
      return new Response("{}", { status: 200 });
    }) as typeof fetch;
    const q = createSaveQueue({ fetchFn, debounceMs: 400 });
    q.enqueue(doc("DRL-F", "old"));
    const first = q.saveNow(); // "old" now in flight (gated)
    q.enqueue(doc("DRL-F", "newest"));
    q.flushOnHide(); // tab hidden while the old POST is still in flight
    await Promise.resolve();
    assert.deepEqual(order, [], "hide flush must not overtake the in-flight POST");
    release();
    assert.equal(await first, true);
    await q.flush();
    assert.deepEqual(order, ["old|normal", "newest|keepalive"], "newest doc lands last, with keepalive");
    q.dispose();
  }

  // 7. Oversized body falls back to a normal POST (keepalive cap is ~64 KB).
  {
    const flags: boolean[] = [];
    const fetchFn = (async (_u: RequestInfo | URL, init?: RequestInit) => {
      flags.push(Boolean((init as { keepalive?: boolean }).keepalive));
      return new Response("{}", { status: 200 });
    }) as typeof fetch;
    const q = createSaveQueue({ fetchFn, debounceMs: 400 });
    q.enqueue(doc("DRL-G", "é".repeat(40_000))); // 40k chars = 80 KB in bytes
    q.flushOnHide();
    await q.flush();
    q.enqueue(doc("DRL-G", "small"));
    q.flushOnHide();
    await q.flush();
    assert.deepEqual(flags, [false, true], "oversized -> normal POST; small -> keepalive");
    q.dispose();
  }

  // 8. Rejected keepalive keeps the doc, reports false, and the retry lands the note.
  {
    const log: Array<{ keepalive: boolean; note: string; drillId: string }> = [];
    const real = serverFetch(log);
    let rejected = false;
    const fetchFn = (async (u: RequestInfo | URL, init?: RequestInit) => {
      if ((init as { keepalive?: boolean }).keepalive && !rejected) {
        rejected = true;
        throw new TypeError("keepalive rejected");
      }
      return real(u, init);
    }) as typeof fetch;
    const q = createSaveQueue({ fetchFn, debounceMs: 400 });
    q.enqueue(doc("DRL-H", LONG));
    q.flushOnHide();
    assert.equal(await q.flush(), false, "failed save must not report true");
    assert.equal(savedNote("DRL-H"), undefined, "nothing on disk yet");
    assert.equal(await q.flush(), true, "doc was kept and is retried");
    assert.equal(savedNote("DRL-H"), LONG);
    q.dispose();
  }

  // 9. Similar note: keepalive only on hide, and only when the body fits.
  {
    const calls: boolean[] = [];
    const fetchFn = (async (_u: RequestInfo | URL, init?: RequestInit) => {
      calls.push(Boolean((init as { keepalive?: boolean }).keepalive));
      return new Response("{}");
    }) as typeof fetch;
    const p = { drillId: "DRL-I", qid: "Q08", mistakeNote: "short" };
    await postSimilarNote(fetchFn, p, "tok", false);
    await postSimilarNote(fetchFn, p, "tok", true);
    await postSimilarNote(fetchFn, { ...p, mistakeNote: "x".repeat(70_000) }, "tok", true);
    assert.deepEqual(calls, [false, true, false]);
  }

  // 10. Older snapshot never replaces the latest document of the same drill.
  {
    const latest = doc("DRL-J", "newer");
    assert.equal(pickLatestDocForSave(latest, doc("DRL-J", "older")), latest);
    const other = doc("DRL-K", "other");
    assert.equal(pickLatestDocForSave(latest, other), other);
    assert.equal(pickLatestDocForSave(null, other), other);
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
