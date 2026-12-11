import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, it } from "node:test";
import { GET, POST } from "../src/app/api/english/practice/route";
import { delayRoute } from "./helpers/lateCommit";

const url = "http://localhost/api/english/practice";
const UNIT = "ENG-T01-C01-U01";
const HIDDEN_UNIT = "ENG-T01-C01-U02";
const TYPED = "PRIVATE-TYPED-SENTINEL";
// Names that only an answer reveal may carry. None may appear in any response before an answer.
const KEY_NAMES = ["answerIndex", "answerText", "answerPairs", "acceptedAnswers", "acceptedOrders", "exampleAnswer", "explanation", "distractorTraps", "trapTag", "defaultTrapTag", "accepted", "caseSensitive"];
let folder: string;
const previous = { root: process.env.LEARNINGOS_ROOT, progress: process.env.PROGRESS_DIR };

beforeEach(() => {
  process.env.LEARNINGOS_ROOT = path.resolve(process.cwd(), "..");
  process.env.PROGRESS_DIR = mkdtempSync(path.join(tmpdir(), "practice-api-"));
  folder = path.join(process.env.PROGRESS_DIR, "_english");
});

afterEach(() => {
  rmSync(process.env.PROGRESS_DIR!, { recursive: true, force: true });
  for (const [key, value] of [["LEARNINGOS_ROOT", previous.root], ["PROGRESS_DIR", previous.progress]] as const) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
});

function requestInit(body: Record<string, unknown>): RequestInit {
  return {
    method: "POST", body: JSON.stringify(body), headers: { "content-type": "application/json", origin: "http://localhost" },
  };
}

async function send(body: Record<string, unknown>) {
  return readResponse(await POST(new Request(url, requestInit(body))));
}

async function readResponse(response: Response) {
  assert.equal(response.headers.get("cache-control"), "no-store");
  const text = await response.text();
  return { status: response.status, text, data: JSON.parse(text) };
}

function assertKeyFree(text: string) {
  for (const name of KEY_NAMES) assert.ok(!text.includes(`"${name}"`), `response leaked ${name}`);
}

type Item = { itemId: string; responseType: string; rubric?: string[] };

it("lists units with no keys and sends no-store on GET", async () => {
  const response = await GET();
  assert.equal(response.headers.get("cache-control"), "no-store");
  const text = await response.text();
  assertKeyFree(text);
  const { units } = JSON.parse(text);
  const listed = units.map((u: { unitCode: string }) => u.unitCode);
  assert.ok(listed.includes(UNIT));
  assert.ok(listed.includes("ENG-T01-C01-U04"));
  assert.ok(!listed.includes(HIDDEN_UNIT));
  assert.ok(!listed.includes("ENG-T01-C02-U03") && !listed.includes("ENG-T01-C02-U05"));
  assert.ok(units.every((u: { selectableChannels: string[] }) => u.selectableChannels.join() === "reading,writing"));
});

it("sends no answer key before an answer, in start, item or resume, and only a reveal after one", async () => {
  for (const skillChannel of ["reading", "writing"]) {
    const start = await send({ cmd: "start", unitCode: UNIT, skillChannel });
    assert.equal(start.status, 200);
    assertKeyFree(start.text);
    const resumed = await send({ cmd: "start", unitCode: UNIT, skillChannel });
    assert.equal(resumed.data.resumed, true);
    assertKeyFree(resumed.text);
    const item = await send({ cmd: "item", sessionId: start.data.sessionId });
    assertKeyFree(item.text);
    if (skillChannel === "reading") assert.equal(start.data.item.responseType, "mc");
    const answer = await send({
      cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId,
      answer: skillChannel === "reading" ? 0 : TYPED,
    });
    assert.equal(answer.status, 200);
    assert.ok("reveal" in answer.data && "explanation" in answer.data);
    assertKeyFree(JSON.stringify(answer.data.nextItem));
  }
});

it("never accepts a today key or any unknown or learner-text field", async () => {
  const start = await send({ cmd: "start", unitCode: UNIT, skillChannel: "writing" });
  const bad = { status: 400, data: { error: "bad_request" } };
  for (const body of [
    { cmd: "units", today: "2026-01-01" },
    { cmd: "start", unitCode: UNIT, skillChannel: "reading", today: "2026-01-01" },
    { cmd: "start", unitCode: UNIT, skillChannel: "reading", fresh: true },
    { cmd: "item", sessionId: start.data.sessionId, today: "2026-01-01" },
    { cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, today: "2026-01-01", answer: 0 },
    { cmd: "start", unitCode: UNIT, skillChannel: "listening" },
    { cmd: "start", unitCode: "../../etc", skillChannel: "reading" },
    { cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId },
    { cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, answer: 0, checks: [true] },
    { cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, checks: [true], text: TYPED },
    { cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, checks: [TYPED] },
    { cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, answer: "x".repeat(201) },
  ]) {
    const { status, data } = await send(body);
    assert.deepEqual({ status, data }, bad, JSON.stringify(Object.keys(body)));
  }
});

it("serves only single-box writing forms and keeps learner text out of responses and stored files", async () => {
  const forms = new Set<string>();
  for (const unit of [UNIT, "ENG-T01-C01-U04"]) {
    const start = await send({ cmd: "start", unitCode: unit, skillChannel: "writing" });
    assert.equal(start.status, 200);
    assert.ok(start.data.item);
    assertKeyFree(start.text);
    let item: Item | null = start.data.item;
    for (let index = 0; index < start.data.totalItems; index++) {
      assert.ok(item);
      assert.ok(!("rubric" in item), "a guided writing item is not served");
      assert.ok(["gap-fill", "short-writing"].includes(item.responseType), item.responseType);
      forms.add(item.responseType);
      const next = await send({ cmd: "answer", sessionId: start.data.sessionId, itemId: item.itemId, answer: TYPED });
      assert.equal(next.status, 200);
      assert.ok(!next.text.includes(TYPED));
      assertKeyFree(JSON.stringify(next.data.nextItem));
      assert.equal(next.data.done, index + 1 === start.data.totalItems);
      item = next.data.nextItem;
    }
    assert.equal(item, null);
  }
  assert.deepEqual(forms, new Set(["gap-fill", "short-writing"]));
  for (const file of readdirSync(folder)) assert.ok(!readFileSync(path.join(folder, file), "utf8").includes(TYPED), file);
});

it("refuses to start a unit whose items are all hidden", async () => {
  for (const body of [
    { cmd: "start", unitCode: HIDDEN_UNIT, skillChannel: "reading" },
    { cmd: "start", unitCode: HIDDEN_UNIT, skillChannel: "writing" },
    { cmd: "start_combined", unitCode: HIDDEN_UNIT },
  ]) {
    const { status, data } = await send(body);
    assert.deepEqual({ status, data }, { status: 409, data: { error: "channel_not_ready" } });
  }
});

it("late commit: a retried answer returns the stored outcome and is not counted twice", async () => {
  const start = await send({ cmd: "start", unitCode: UNIT, skillChannel: "reading" });
  const body = { cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, answer: 1 };
  const transport = delayRoute((input, init) => POST(new Request(input, init)));
  void transport.fetch(url, requestInit(body));
  const first = await readResponse(await transport.deliver()); // The original fetch still has no response.
  assert.equal(first.status, 200);
  assert.equal(first.data.idempotentReplay, false);
  const retry = await send(body);
  assert.equal(retry.status, 200);
  assert.equal(retry.data.idempotentReplay, true);
  for (const key of ["attemptId", "outcome", "trapTag", "cursor", "reveal"]) assert.deepEqual(retry.data[key], first.data[key], key);
  const summary = await send({ cmd: "summary" });
  assert.equal(summary.data.totalAttempts, 1);
  assert.equal(retry.data.sessionSummary.answeredItems, 1);
  assert.equal(retry.data.cursor, first.data.cursor);
});

it("returns unknown_session for a session that no longer exists, then still serves the saved counts", async () => {
  const start = await send({ cmd: "start", unitCode: UNIT, skillChannel: "reading" });
  const answered = await send({ cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, answer: 0 });
  rmSync(path.join(folder, "unified_sessions.json"));
  const lost = await send({ cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, answer: 0 });
  assert.deepEqual({ status: lost.status, data: lost.data }, { status: 404, data: { error: "unknown_session" } });
  const counts = await send({ cmd: "summary" });
  assert.equal(counts.status, 200);
  assert.equal(counts.data.byAxis["grammar:reading"].gradedTotal, 1);
  assert.equal(answered.data.itemId, start.data.item.itemId);
  const unknown = await send({ cmd: "summary", sessionId: start.data.sessionId });
  assert.equal(unknown.data.error, "unknown_session");
});

it("keeps reading and writing separate in a combined session", async () => {
  const start = await send({ cmd: "start_combined", unitCode: UNIT });
  assert.equal(start.status, 200);
  assertKeyFree(start.text);
  const { reading, writing } = start.data.sessions;
  const both = await send({ cmd: "combined_summary", readingSessionId: reading.sessionId, writingSessionId: writing.sessionId });
  assert.equal(both.data.reading.skillChannel, "reading");
  assert.equal(both.data.writing.skillChannel, "writing");
  assert.ok(!("totalCorrect" in both.data) && !("correctCount" in both.data));
});
