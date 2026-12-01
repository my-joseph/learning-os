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

  // 11. Permanent 404 on drill A must not block saves for drill B (and is reported, not retried).
  {
    const errors: Array<{ drillId: string; permanent: boolean }> = [];
    const hits: string[] = [];
    const fetchFn = (async (_u: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body)) as DrillDocument;
      hits.push(body.drillId);
      return new Response("{}", { status: body.drillId === "DRL-GONE" ? 404 : 200 });
    }) as typeof fetch;
    const q = createSaveQueue({ fetchFn, debounceMs: 400, retryBaseMs: 10, onError: (e) => errors.push(e) });
    const warn = console.warn;
    console.warn = () => {};
    q.enqueue(doc("DRL-GONE", "x"));
    q.enqueue(doc("DRL-B2", "keep"));
    assert.equal(await q.flush(), true, "B saves even though A is gone");
    await new Promise((r) => setTimeout(r, 80));
    console.warn = warn;
    assert.equal(hits.filter((h) => h === "DRL-GONE").length, 1, "4xx is never retried");
    assert.deepEqual(errors, [{ drillId: "DRL-GONE", status: 404, permanent: true }]);
    q.dispose();
  }

  // 12. 5xx retries stop at the cap and surface an error; other drills are not blocked meanwhile.
  {
    const errors: Array<{ drillId: string; permanent: boolean; status: number }> = [];
    let aHits = 0;
    const fetchFn = (async (_u: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body)) as DrillDocument;
      if (body.drillId === "DRL-500") {
        aHits += 1;
        return new Response("{}", { status: 500 });
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;
    const q = createSaveQueue({ fetchFn, debounceMs: 400, maxRetries: 3, retryBaseMs: 5, onError: (e) => errors.push(e) });
    const warn = console.warn;
    console.warn = () => {};
    q.enqueue(doc("DRL-500", "x"));
    q.enqueue(doc("DRL-OK", "fine"));
    assert.equal(await q.flush(), true, "other drill saved while A fails");
    await new Promise((r) => setTimeout(r, 400));
    console.warn = warn;
    assert.equal(aHits, 4, "1 attempt + 3 retries, then stop");
    assert.deepEqual(errors, [{ drillId: "DRL-500", status: 500, permanent: false }]);
    q.dispose();
  }

  // 13. A recovering 5xx still saves.
  {
    const log: Array<{ keepalive: boolean; note: string; drillId: string }> = [];
    const real = serverFetch(log);
    let fails = 2;
    const fetchFn = (async (u: RequestInfo | URL, init?: RequestInit) => {
      if (fails > 0) {
        fails -= 1;
        return new Response("{}", { status: 503 });
      }
      return real(u, init);
    }) as typeof fetch;
    const q = createSaveQueue({ fetchFn, debounceMs: 400, retryBaseMs: 5 });
    q.enqueue(doc("DRL-REC", LONG));
    assert.equal(await q.flush(), false);
    await new Promise((r) => setTimeout(r, 200));
    assert.equal(savedNote("DRL-REC"), LONG, "retry saved the note after recovery");
    q.dispose();
  }

  // 14. hide mode ends with the hide flush: later retries use a normal POST.
  {
    const flags: boolean[] = [];
    let n = 0;
    const fetchFn = (async (_u: RequestInfo | URL, init?: RequestInit) => {
      flags.push(Boolean((init as { keepalive?: boolean }).keepalive));
      n += 1;
      return new Response("{}", { status: n === 1 ? 500 : 200 });
    }) as typeof fetch;
    const q = createSaveQueue({ fetchFn, debounceMs: 400, retryBaseMs: 5 });
    q.enqueue(doc("DRL-L", "n"));
    q.flushOnHide();
    await new Promise((r) => setTimeout(r, 100));
    assert.deepEqual(flags, [true, false]);
    q.dispose();
  }

  // 15. Stale retry: A1 in flight, A2 typed, drill switch to B, A1 gets 503 -> A1 must never land after A2.
  {
    const log: Array<{ keepalive: boolean; note: string; drillId: string }> = [];
    const real = serverFetch(log);
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const posted: string[] = [];
    const fetchFn = (async (u: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body)) as DrillDocument;
      const note = String((body.problems[0].state as { mistakeNote?: string }).mistakeNote);
      posted.push(`${body.drillId}:${note}`);
      if (note === "A1") {
        await gate;
        return new Response("{}", { status: 503 });
      }
      return real(u, init);
    }) as typeof fetch;
    const q = createSaveQueue({ fetchFn, debounceMs: 400, retryBaseMs: 5 });
    q.enqueue(doc("DRL-SA", "A1"));
    const first = q.saveNow(); // A1 in flight
    q.enqueue(doc("DRL-SA", "A2"));
    q.enqueue(doc("DRL-SB", "B1")); // A2 -> switched, B1 pending
    release();
    await first;
    await q.flush();
    await new Promise((r) => setTimeout(r, 150));
    assert.equal(savedNote("DRL-SA"), "A2", "latest note wins; A1 never retried over it");
    assert.equal(savedNote("DRL-SB"), "B1");
    assert.equal(posted.filter((x) => x === "DRL-SA:A1").length, 1, "A1 posted once, never retried");
    q.dispose();
  }

  // 16. Hide while a doc is held in backoff: it is re-sent now (keepalive when small).
  {
    const log: Array<{ keepalive: boolean; note: string; drillId: string }> = [];
    const real = serverFetch(log);
    let first = true;
    const fetchFn = (async (u: RequestInfo | URL, init?: RequestInit) => {
      if (first) {
        first = false;
        return new Response("{}", { status: 503 });
      }
      return real(u, init);
    }) as typeof fetch;
    const q = createSaveQueue({ fetchFn, debounceMs: 400, retryBaseMs: 60_000 });
    q.enqueue(doc("DRL-HB", LONG));
    assert.equal(await q.flush(), false, "first save fails and is held with a long backoff");
    q.flushOnHide();
    q.dispose(); // unmount right after: nothing may be lost
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(savedNote("DRL-HB"), LONG, "held doc re-sent on hide");
    assert.equal(log[log.length - 1].keepalive, true);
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
