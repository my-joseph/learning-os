import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { NextRequest } from "next/server";
import { POST as revealPOST } from "../src/app/api/reveal/route";
import { POST as saveStatePOST } from "../src/app/api/save-state/route";

const request = (body: unknown) => new NextRequest("http://127.0.0.1:3000/api/reveal", {
  method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
});

const root = fs.mkdtempSync(path.join(os.tmpdir(), "learningos-manual-duration-"));
const mathId = "DRL-MTH-TIMER-01";
const prgId = "DRL-PRG-TIMER-01";
const writeDrill = (drillId: string, unitCode: string) => {
  const dir = path.join(root, "drills", "data", unitCode);
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, `${drillId}.json`), JSON.stringify({
    schemaVersion: "2.0", drillId, unitCode, unitTitle: "Timer", subject: unitCode.startsWith("PRG") ? "PRG" : "MATH",
    problems: [{ id: "Q01", prompt: "Timer", answerPlain: "1", answerDisplay: "1", checkpointHint: "", steps: [] }],
  }));
};
const seed = (drillId: string, unitCode: string, cycleStartedAt: string | null = null) => {
  const dir = path.join(root, "progress");
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, `${drillId}.json`), JSON.stringify({
    drillId, unitCode, syncedToNotionAt: "stamp", notionPageId: "page", syncedFingerprint: "fp",
    sessionSummary: { keep: true }, problems: { Q01: {
      userInput: "", score: 1, attempts: [{ verdict: "correct" }], hintsRevealed: 2,
      cycleStartedAt, durationMs: 600_000, skipped: false,
    } },
  }));
};
const edit = (drillId: string, cycleStartedAt: string | null, durationMs: number, operationId = crypto.randomUUID()) =>
  revealPOST(request({ drillId, qid: "Q01", action: "set-duration", cycleStartedAt, durationMs, version: 1, operationId }));

async function main() {
  process.env.LEARNINGOS_ROOT = root;
  delete process.env.PROGRESS_DIR;
  delete process.env.DRILLS_DATA_DIR;
  writeDrill(mathId, "MTH-TIMER");
  writeDrill(prgId, "PRG-TIMER");

for (const [drillId, unitCode] of [[mathId, "MTH-TIMER"], [prgId, "PRG-TIMER"]] as const) {
  seed(drillId, unitCode, null);
  for (const ms of [0, 600_000, 1_800_000, 86_400_000]) {
    const response = await edit(drillId, null, ms);
    assert.equal(response.status, 200);
    assert.equal((await response.json()).durationMs, ms);
  }
}

seed(mathId, "MTH-TIMER", "2026-12-16T00:00:00.000Z");
const committed = await edit(mathId, "2026-12-16T00:00:00.000Z", 1_800_000, "replay-op");
assert.equal(committed.status, 200);
const replay = await edit(mathId, "2026-12-16T00:00:00.000Z", 0, "replay-op");
assert.equal(replay.status, 200);
assert.equal((await replay.json()).replayed, true);
assert.equal((JSON.parse(fs.readFileSync(path.join(root, "progress", `${mathId}.json`), "utf8")).problems.Q01.durationEditReceipts.length), 1);

assert.equal((await edit(mathId, "wrong-cycle", 1)).status, 409);
assert.equal((await revealPOST(request({ drillId: mathId, qid: "Q01", action: "set-duration", durationMs: 1, version: 1, operationId: "missing-cycle" }))).status, 409);
assert.equal((await edit(mathId, "2026-12-16T00:00:00.000Z", -1)).status, 400);
assert.equal((await edit(mathId, "2026-12-16T00:00:00.000Z", 86_400_001)).status, 400);

const forged = await saveStatePOST(new NextRequest("http://127.0.0.1:3000/api/save-state", {
  method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({
    drillId: mathId, unitCode: "MTH-TIMER", problems: [{ id: "Q01", state: { cycleStartedAt: "2026-12-16T00:00:00.000Z", durationMs: 1, durationEditReceipts: [] } }],
  }),
}));
assert.equal(forged.status, 200);
const saved = JSON.parse(fs.readFileSync(path.join(root, "progress", `${mathId}.json`), "utf8"));
assert.equal(saved.problems.Q01.durationMs, 1_800_000);
assert.equal(saved.problems.Q01.durationEditReceipts.length, 1);
fs.rmSync(root, { recursive: true, force: true });
  console.log("manual duration route tests passed");
}

main().catch((error) => { console.error(error); process.exit(1); });
