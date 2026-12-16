import assert from "node:assert/strict";
import { describe, it, before, after } from "node:test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { NextRequest } from "next/server";
import { POST as revealPOST } from "../src/app/api/reveal/route";
import { POST as saveStatePOST } from "../src/app/api/save-state/route";

const root = fs.mkdtempSync(path.join(os.tmpdir(), "learningos-manual-duration-"));
const mathId = "DRL-MTH-TIMER-01";
const request = (body: unknown) => new NextRequest("http://127.0.0.1:3000/api/reveal", {
  method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
});
const progressFile = (id: string) => path.join(root, "progress", `${id}.json`);
function writeDrill(drillId: string, unitCode: string) {
  const dir = path.join(root, "drills", "data", unitCode);
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, `${drillId}.json`), JSON.stringify({
    schemaVersion: "2.0", drillId, unitCode, unitTitle: "Timer", subject: "MATH",
    problems: [
      { id: "Q01", prompt: "Timer", answerPlain: "1", answerDisplay: "1", checkpointHint: "", steps: [] },
      { id: "Q02", prompt: "Untouched", answerPlain: "1", answerDisplay: "1", checkpointHint: "", steps: [] },
    ],
  }));
}
function seed(drillId: string, unitCode: string, cycleStartedAt: string | null = null, extra: Record<string, unknown> = {}) {
  fs.mkdirSync(path.join(root, "progress"), { recursive: true });
  fs.writeFileSync(progressFile(drillId), JSON.stringify({ drillId, unitCode, syncedToNotionAt: "stamp", notionPageId: "page", syncedFingerprint: "fp", sessionSummary: { keep: true }, problems: { Q01: {
    userInput: "answer", score: 1, attempts: [{ verdict: "correct" }], hintsRevealed: 2, cycleStartedAt, durationMs: 600_000, skipped: false, ...extra,
  } } }));
}
const edit = (drillId: string, cycleStartedAt: string | null, durationMs: number, operationId = crypto.randomUUID(), extra = {}) =>
  revealPOST(request({ drillId, qid: "Q01", action: "set-duration", cycleStartedAt, durationMs, version: 1, operationId, ...extra }));

describe("manual duration route", () => {
  before(() => {
    process.env.LEARNINGOS_ROOT = root;
    delete process.env.PROGRESS_DIR;
    delete process.env.DRILLS_DATA_DIR;
    writeDrill(mathId, "MTH-TIMER");
  });
  after(() => fs.rmSync(root, { recursive: true, force: true }));

  it("supports bounded edits and idempotent receipts", async () => {
    seed(mathId, "MTH-TIMER");
    for (const ms of [0, 600_000, 1_800_000, 86_400_000]) {
      const response = await edit(mathId, null, ms);
      assert.equal(response.status, 200);
      assert.equal((await response.json()).durationMs, ms);
    }
    seed(mathId, "MTH-TIMER", "2026-12-16T00:00:00.000Z");
    assert.equal((await edit(mathId, "2026-12-16T00:00:00.000Z", 1_800_000, "replay-op")).status, 200);
    const replay = await edit(mathId, "2026-12-16T00:00:00.000Z", 0, "replay-op");
    assert.equal(replay.status, 200);
    assert.equal((await replay.json()).replayed, true);
    assert.equal(JSON.parse(fs.readFileSync(progressFile(mathId), "utf8")).problems.Q01.durationEditReceipts.length, 1);
  });

  it("rejects excluded and malformed requests", async () => {
    seed(mathId, "MTH-TIMER", "2026-12-16T00:00:00.000Z");
    for (const body of [{ variantToken: "v" }, { version: 2 }, { operationId: "../bad" }, { durationMs: 1.5 }]) {
      assert.equal((await edit(mathId, "2026-12-16T00:00:00.000Z", 1, crypto.randomUUID(), body)).status, 400);
    }
    const english = "ENG-TIMER";
    writeDrill(english, english); seed(english, english, "2026-12-16T00:00:00.000Z");
    assert.equal((await edit(english, "2026-12-16T00:00:00.000Z", 1)).status, 400);
    const daily = "DRL-MTH-DAILY-01";
    writeDrill(daily, "MTH-TIMER"); seed(daily, "MTH-TIMER", "2026-12-16T00:00:00.000Z", { reviewBaseLevel: 1 });
    assert.equal((await edit(daily, "2026-12-16T00:00:00.000Z", 1)).status, 400);
  });

  it("returns 409 for an untouched problem without creating state", async () => {
    seed(mathId, "MTH-TIMER", "2026-12-16T00:00:00.000Z");
    const before = fs.readFileSync(progressFile(mathId), "utf8");
    const response = await revealPOST(request({ drillId: mathId, qid: "Q02", action: "set-duration", cycleStartedAt: null, durationMs: 1, version: 1, operationId: "untouched" }));
    assert.equal(response.status, 409);
    assert.equal(fs.readFileSync(progressFile(mathId), "utf8"), before);
  });

  it("serializes concurrent edits and leaves no temporary files", async () => {
    seed(mathId, "MTH-TIMER", "2026-12-16T00:00:00.000Z");
    const responses = await Promise.all(Array.from({ length: 5 }, (_, i) => edit(mathId, "2026-12-16T00:00:00.000Z", (i + 1) * 1000, `concurrent-${i}`)));
    assert.deepEqual(responses.map((r) => r.status), [200, 200, 200, 200, 200]);
    assert.equal(JSON.parse(fs.readFileSync(progressFile(mathId), "utf8")).problems.Q01.durationEditReceipts.length, 5);
    assert.deepEqual(fs.readdirSync(path.join(root, "progress")).filter((name) => name.endsWith(".tmp") || name.endsWith(".lock")), []);
  });

  it("preserves answer telemetry and the automatic cap", async () => {
    seed(mathId, "MTH-TIMER", "2026-12-16T00:00:00.000Z");
    assert.equal((await edit(mathId, "2026-12-16T00:00:00.000Z", 900_000)).status, 200);
    const state = JSON.parse(fs.readFileSync(progressFile(mathId), "utf8")).problems.Q01;
    assert.equal(state.durationMs, 900_000); assert.equal(state.attempts.length, 1); assert.equal(state.score, 1);
  });

  it("protects Daily Review timer fields from save-state", async () => {
    const daily = "DRL-MTH-DAILY-02";
    writeDrill(daily, "MTH-TIMER");
    seed(daily, "MTH-TIMER", "2026-12-16T00:00:00.000Z", { reviewBaseLevel: 1, durationEditReceipts: [{ operationId: "server" }] });
    const response = await saveStatePOST(new NextRequest("http://127.0.0.1:3000/api/save-state", {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ drillId: daily, unitCode: "MTH-TIMER", problems: [{ id: "Q01", state: { cycleStartedAt: "2026-12-16T00:00:00.000Z", durationMs: 1, durationEditReceipts: [] } }] }),
    }));
    assert.equal(response.status, 200);
    const state = JSON.parse(fs.readFileSync(progressFile(daily), "utf8")).problems.Q01;
    assert.equal(state.durationMs, 600_000); assert.deepEqual(state.durationEditReceipts, [{ operationId: "server" }]);
  });
});
