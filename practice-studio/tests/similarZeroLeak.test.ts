import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
import { NextRequest } from "next/server";

const root = fs.mkdtempSync(path.join(os.tmpdir(), "similar-zero-leak-"));
Object.assign(process.env, {
  LEARNINGOS_ROOT: root,
  PROGRESS_DIR: path.join(root, "store"),
  DRILLS_DATA_DIR: path.join(root, "data"),
  VARIANTS_DIR: path.join(root, "banks"),
});
fs.mkdirSync(path.join(root, "banks"), { recursive: true });

const unitCode = "MTH-T99-C99-U99";
const qid = "Q01";
let seq = 0;

/** Write a one-problem drill and a bank of `bankSize` items; returns a fresh drill id per test. */
function fixture(bankSize: number) {
  const drillId = `DRL-${unitCode}-${String(++seq).padStart(2, "0")}`;
  const doc = {
    drillId, unitCode, subject: "MTH", chapterCode: "MTH-T99-C99", topicCode: "MTH-T99",
    config: { questionCount: 1 },
    problems: [{ id: qid, archetypeKey: "fixture", level: 2, prompt: "Synthetic parent" }],
  };
  fs.mkdirSync(path.join(root, "data", unitCode), { recursive: true });
  fs.writeFileSync(path.join(root, "data", unitCode, `${drillId}.json`), JSON.stringify(doc));
  const variants = Array.from({ length: bankSize }, (_, i) => ({
    variantId: i === 0 ? "Reserved" : `Spare${i}`, parentDrillId: drillId, parentProblemId: qid,
    archetypeKey: "fixture", level: 2, prompt: `Synthetic variation ${i}`,
    answerSpec: { type: "number", value: String(i + 1) },
  }));
  fs.writeFileSync(path.join(root, "banks", `${unitCode}.json`), JSON.stringify({ unitCode, variants }));
  return drillId;
}

async function modules() {
  const variant = await import("../src/app/api/variant/route");
  const reveal = await import("../src/app/api/reveal/route");
  const checkAnswer = await import("../src/app/api/check-answer/route");
  const drill = await import("../src/app/api/drill/route");
  const progress = await import("../src/lib/progress");
  return { variant, reveal, checkAnswer, drill, progress };
}

async function setup(bankSize: number, wrongs = 2) {
  const m = await modules();
  const drillId = fixture(bankSize);
  m.progress.mutateProblemState(drillId, unitCode, qid, (state) => {
    state.cycleStartedAt = "2026-12-06T00:00:00.000Z";
    state.attempts = Array.from({ length: wrongs }, (_, i) => ({
      ts: `2026-12-06T00:0${i + 1}:00.000Z`, input: `fixture-${i}`, verdict: "incorrect" as const,
    }));
  });
  const post = (body: object) => m.variant.POST(new NextRequest("http://localhost/api/variant", {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ drillId, qid, ...body }),
  }));
  const postCheck = (body: object) => m.checkAnswer.POST(new NextRequest("http://localhost/api/check-answer", {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ drillId, qid, ...body }),
  }));
  const getDrill = () => m.drill.GET(new NextRequest(`http://localhost/api/drill?id=${drillId}`));
  const getVariant = (query: string) =>
    m.variant.GET(new NextRequest(`http://localhost/api/variant?drillId=${drillId}&qid=${qid}&${query}`));
  const getSteps = (token: string) => m.reveal.GET(new NextRequest(
    `http://localhost/api/reveal?drillId=${drillId}&qid=${qid}&variantToken=${token}&part=steps`));
  const record = (token: string) => m.progress.resolveVariantToken(drillId, qid, token)!.record;
  return { ...m, drillId, post, postCheck, getDrill, getVariant, getSteps, record };
}

describe("C09: Similar steps need current-generation evidence", () => {
  it("refuses reveal-steps and the steps read before a check or Skip, and writes no flag", async () => {
    const t = await setup(2);
    const opened = await t.post({ action: "open-next" });
    const { token, session } = await opened.json();
    const early = await t.post({ action: "reveal-steps", variantToken: token, generation: session.generation, operationId: "early" });
    assert.equal(early.status, 403);
    assert.equal(t.record(token).stepsRevealed, false);
    assert.equal((await t.getSteps(token)).status, 403);
  });

  it("a flag written without evidence (older save) never authorizes the read or the open payload", async () => {
    const t = await setup(2);
    const { token } = await (await t.post({ action: "open-next" })).json();
    t.progress.mutateProblemState(t.drillId, unitCode, qid, (state) => {
      state.variants![token] = { ...state.variants![token], stepsRevealed: true };
    });
    assert.equal((await t.getSteps(token)).status, 403);
    const reopened = await (await t.getVariant(`mode=open&token=${token}`)).json();
    assert.equal(reopened.revealed?.steps, undefined);
    assert.equal(reopened.session?.stepsRevealed, false);
  });

  it("a Skip, or a substantive check, unlocks reveal-steps once (operationId idempotent)", async () => {
    const t = await setup(2);
    const { token, session } = await (await t.post({ action: "open-next" })).json();
    assert.equal((await t.post({ action: "skip", variantToken: token, generation: session.generation })).status, 200);
    const body = { action: "reveal-steps", variantToken: token, generation: session.generation, operationId: "steps" };
    assert.equal((await t.post(body)).status, 200);
    assert.equal((await t.post(body)).status, 200);
    assert.equal(t.record(token).stepsRevealed, true);
    assert.equal((await t.getSteps(token)).status, 200);
  });

  it("a Reset clears the evidence: steps lock again for the new generation", async () => {
    const t = await setup(2);
    const { token, session } = await (await t.post({ action: "open-next" })).json();
    await t.post({ action: "skip", variantToken: token, generation: session.generation });
    assert.equal((await t.getSteps(token)).status, 200);
    assert.equal((await t.post({ action: "reset", variantToken: token, generation: session.generation, operationId: "r1" })).status, 200);
    assert.equal((await t.getSteps(token)).status, 403);
    assert.equal((await t.post({ action: "reveal-steps", variantToken: token, generation: session.generation + 1 })).status, 403);
  });
});

describe("C3: a worked example never reuses the item reserved for Try", () => {
  it("a one-item bank: Try first leaves no distinct example (exhausted)", async () => {
    const t = await setup(1);
    assert.equal((await t.post({ action: "open-next" })).status, 200);
    const example = await t.getVariant("mode=example");
    assert.equal(example.status, 404);
    assert.equal((await example.json()).exhausted, true);
  });

  it("a legacy unserved Try reservation is excluded; the spare item is served", async () => {
    const t = await setup(2);
    t.progress.mutateProblemState(t.drillId, unitCode, qid, (state) => {
      state.similarSlots = ["legacy"];
      state.variants = { legacy: { role: "try", variantId: "Reserved", attempts: [], servedAt: "" } };
    });
    const example = await t.getVariant("mode=example");
    assert.equal(example.status, 200);
    const { token } = await example.json();
    assert.equal(t.record(token).variantId, "Spare1");
  });

  it("example first, then Try: the Try never gets the example item", async () => {
    const t = await setup(2);
    const { token: exampleToken } = await (await t.getVariant("mode=example")).json();
    const exampleItem = t.record(exampleToken).variantId;
    const opened = await t.post({ action: "open-next" });
    const { token } = await opened.json();
    assert.notEqual(t.record(token).variantId, exampleItem);
    const exhausted = await t.post({ action: "open-next" });
    assert.equal((await exhausted.json()).exhausted, true);
  });
});

describe("N2: Similar writes carry the generation; a replayed Reset returns the committed one", () => {
  it("a replayed Reset (same operationId) returns the committed generation, not 409", async () => {
    const t = await setup(2);
    const { token, session } = await (await t.post({ action: "open-next" })).json();
    const body = { action: "reset", variantToken: token, generation: session.generation, operationId: "fixture-reset" };
    const first = await t.post(body);
    const retry = await t.post(body);
    assert.equal(first.status, 200);
    assert.equal(retry.status, 200);
    assert.equal((await retry.json()).generation, session.generation + 1);
    assert.equal(t.record(token).generation, session.generation + 1);
  });

  it("a different operationId on the stale generation is still 409", async () => {
    const t = await setup(2);
    const { token, session } = await (await t.post({ action: "open-next" })).json();
    await t.post({ action: "reset", variantToken: token, generation: session.generation, operationId: "a" });
    const stale = await t.post({ action: "reset", variantToken: token, generation: session.generation, operationId: "b" });
    assert.equal(stale.status, 409);
  });

  it("a late note from before a Reset cannot restore the cleared note", async () => {
    const t = await setup(2);
    const { token, session } = await (await t.post({ action: "open-next" })).json();
    await t.post({ action: "note", variantToken: token, generation: session.generation, mistakeNote: "first" });
    await t.post({ action: "reset", variantToken: token, generation: session.generation, operationId: "r" });
    const late = await t.post({ action: "note", variantToken: token, generation: session.generation, mistakeNote: "late" });
    assert.equal(late.status, 409);
    assert.equal(t.record(token).mistakeNote, undefined);
  });

  it("every Similar mutation without a generation, or with a stale one, is rejected with 409 and writes nothing", async () => {
    const t = await setup(2);
    const { token, session } = await (await t.post({ action: "open-next" })).json();
    await t.post({ action: "reset", variantToken: token, generation: session.generation, operationId: "r" });
    const before = JSON.stringify(t.record(token));
    const actions: Array<Record<string, unknown>> = [
      { action: "note", mistakeNote: "x" },
      { action: "duration", durationMs: 5000 },
      { action: "diverged-step", stepIdx: 1 },
      { action: "toggle-mistake", tag: "sign-error" },
      { action: "self-score", score: 1 },
      { action: "skip" },
      { action: "reveal-steps" },
      { action: "reset", operationId: "other" },
    ];
    for (const action of actions) {
      assert.equal((await t.post({ variantToken: token, ...action })).status, 409, `${action.action} without generation`);
      assert.equal(
        (await t.post({ variantToken: token, generation: session.generation, ...action })).status, 409,
        `${action.action} with a stale generation`,
      );
    }
    assert.equal(JSON.stringify(t.record(token)), before);
  });

  it("Reset receipts stay bounded", async () => {
    const t = await setup(2);
    const { token, session } = await (await t.post({ action: "open-next" })).json();
    let generation = session.generation as number;
    for (let i = 0; i < 20; i++) {
      const res = await t.post({ action: "reset", variantToken: token, generation, operationId: `r${i}` });
      generation = (await res.json()).generation;
    }
    assert.ok((t.record(token).resetReceipts?.length ?? 0) <= 16);
  });

  it("check-answer requires a matching generation (missing or stale gets 409 and leaves Steps locked)", async () => {
    const t = await setup(2);
    const { token, session } = await (await t.post({ action: "open-next" })).json();
    assert.equal((await t.post({ action: "reset", variantToken: token, generation: session.generation, operationId: "r1" })).status, 200);

    const missingGen = await t.postCheck({ variantToken: token, input: "1" });
    assert.equal(missingGen.status, 409);
    const staleGen = await t.postCheck({ variantToken: token, generation: session.generation, input: "1" });
    assert.equal(staleGen.status, 409);
    assert.equal(t.record(token).attempts.length, 0);
    assert.equal((await t.getSteps(token)).status, 403);

    const currentGen = await t.postCheck({ variantToken: token, generation: session.generation + 1, input: "1" });
    assert.equal(currentGen.status, 200);
    assert.equal(t.record(token).attempts.length, 1);
    assert.equal((await t.getSteps(token)).status, 200);
  });

  it("Reset replay requires the receipt's source generation (missing or unrelated gets 409, even after a second Reset)", async () => {
    const t = await setup(2);
    const { token, session } = await (await t.post({ action: "open-next" })).json();
    const g0 = session.generation as number;
    assert.equal((await t.post({ action: "reset", variantToken: token, generation: g0, operationId: "r1" })).status, 200);

    // Missing generation or wrong generation on replay -> 409
    assert.equal((await t.post({ action: "reset", variantToken: token, operationId: "r1" })).status, 409);
    assert.equal((await t.post({ action: "reset", variantToken: token, generation: g0 + 1, operationId: "r1" })).status, 409);

    // Second Reset advances generation to g0 + 2
    assert.equal((await t.post({ action: "reset", variantToken: token, generation: g0 + 1, operationId: "r2" })).status, 200);
    assert.equal((await t.post({ action: "reset", variantToken: token, generation: g0 + 2, operationId: "r1" })).status, 409);

    // Original request replay with source generation g0 still returns 200 with committed generation g0 + 1
    const replay = await t.post({ action: "reset", variantToken: token, generation: g0, operationId: "r1" });
    assert.equal(replay.status, 200);
    const replayData = await replay.json();
    assert.equal(replayData.generation, g0 + 1);
    assert.equal(replayData.replayed, true);
  });
});

describe("C3 round-1 fixes: two-cycle example filtering and exhausted example state", () => {
  it("a saved example from cycle 1 is excluded in cycle 2 once Try reserves that item", async () => {
    const t = await setup(2);
    const ex1Res = await t.getVariant("mode=example");
    assert.equal(ex1Res.status, 200);
    const ex1 = await ex1Res.json();
    const ex1VariantId = t.record(ex1.token).variantId;

    // Cycle 2: Try reserves the item that was shown as an example in cycle 1
    t.progress.mutateProblemState(t.drillId, unitCode, qid, (state) => {
      state.cycleStartedAt = "2026-12-06T01:00:00.000Z";
      state.exampleViewedAt = undefined;
      state.attempts = [
        { ts: "2026-12-06T01:01:00.000Z", input: "w1", verdict: "incorrect" },
        { ts: "2026-12-06T01:02:00.000Z", input: "w2", verdict: "incorrect" },
      ];
      state.similarSlots = ["try2"];
      state.variants = {
        ...state.variants,
        try2: { role: "try", variantId: ex1VariantId, attempts: [], servedAt: "2026-12-06T01:00:30.000Z" },
      };
    });

    const ex2Res = await t.getVariant("mode=example");
    assert.equal(ex2Res.status, 200);
    const ex2 = await ex2Res.json();
    assert.notEqual(t.record(ex2.token).variantId, ex1VariantId);
  });

  it("example exhaustion is reported by drill/list/open-next and suppresses See a worked example", async () => {
    const t = await setup(1);
    const openRes = await t.post({ action: "open-next" });
    assert.equal(openRes.status, 200);
    assert.equal((await openRes.json()).hasWorkedExamples, false);

    const listRes = await (await t.getVariant("mode=list")).json();
    assert.equal(listRes.hasWorkedExamples, false);

    const drillJson = await (await t.getDrill()).json();
    assert.equal(drillJson.problems[0].hasWorkedExamples, false);
    assert.equal(drillJson.problems[0].hasVariants, true);

    const { resultCardActions } = await import("../src/lib/similarTabs");
    const plan = resultCardActions({
      tab: "q",
      hasVariants: true,
      hasWorkedExamples: false,
      canOpenNext: false,
      rState: {
        userInput: "",
        score: 0,
        hintsRevealed: 0,
        setupRevealed: false,
        stepsRevealed: false,
        skipped: false,
        mistakes: [],
        durationMs: 0,
        cycleStartedAt: "2026-12-06T00:00:00.000Z",
        attempts: [
          { ts: "2026-12-06T00:01:00.000Z", input: "a", verdict: "incorrect" },
          { ts: "2026-12-06T00:02:00.000Z", input: "b", verdict: "incorrect" },
        ],
        lastCheck: { verdict: "incorrect", message: "Wrong", components: [], diagnostics: [] },
      },
      statuses: [{ token: "t1", slot: 1, status: "untried" }],
      exampleViewed: false,
    });
    assert.equal(plan.showSeeExample, false);
  });
});

describe("N2 client: queued writes carry the generation captured when they were made", () => {
  it("postSimilarNote sends the payload generation", async () => {
    const { postSimilarNote } = await import("../src/hooks/useSimilarTabs");
    let sent: Record<string, unknown> = {};
    const fetchFn = (async (_url: string, init?: RequestInit) => {
      sent = JSON.parse(String(init?.body));
      return new Response("{}");
    }) as unknown as typeof fetch;
    await postSimilarNote(fetchFn, { drillId: "D", qid: "Q01", generation: 3, mistakeNote: "n" }, "vtok", false);
    assert.equal(sent.generation, 3);
  });
});
