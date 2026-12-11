import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, it } from "node:test";
import { GET, POST } from "../src/app/api/english/practice/route";

const url = "http://localhost/api/english/practice";
const UNIT = "ENG-T01-C01-U01";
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

async function send(body: Record<string, unknown>) {
  const response = await POST(new Request(url, {
    method: "POST", body: JSON.stringify(body), headers: { "content-type": "application/json", origin: "http://localhost" },
  }));
  assert.equal(response.headers.get("cache-control"), "no-store");
  const text = await response.text();
  return { status: response.status, text, data: JSON.parse(text) };
}

function assertKeyFree(text: string) {
  for (const name of KEY_NAMES) assert.ok(!text.includes(`"${name}"`), `response leaked ${name}`);
}

type Item = { itemId: string; responseType: string; left?: string[]; tokens?: string[]; rubric?: string[]; fields?: Array<{ key: string }> };
function payloadFor(item: Item): Record<string, unknown> {
  switch (item.responseType) {
    case "mc": return { answer: 0 };
    case "matching": return { answer: item.left!.map((_, i) => i) };
    case "structured-fields": return { answer: Object.fromEntries(item.fields!.map((f) => [f.key, "x"])) };
    case "ordering": return { answer: item.tokens!.map((_, i) => i) };
    case "short-writing": return item.rubric ? { checks: item.rubric.map(() => true) } : { answer: "x" };
    default: return { answer: "x" };
  }
}

it("lists units with no keys and sends no-store on GET", async () => {
  const response = await GET();
  assert.equal(response.headers.get("cache-control"), "no-store");
  const text = await response.text();
  assertKeyFree(text);
  const { units } = JSON.parse(text);
  assert.deepEqual(units.map((u: { unitCode: string }) => u.unitCode), [
    "ENG-T01-C01-U01", "ENG-T01-C01-U02", "ENG-T01-C01-U04",
    "ENG-T01-C02-U01", "ENG-T01-C02-U02", "ENG-T01-C02-U04",
  ]);
  const listed = units.map((u: { unitCode: string }) => u.unitCode);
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
    const answer = await send({ cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, ...payloadFor(start.data.item) });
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
    { cmd: "item", sessionId: start.data.sessionId, itemId: "../etc" },
    { cmd: "item", sessionId: start.data.sessionId, itemId: 7 },
    { cmd: "item", sessionId: start.data.sessionId, itemId: null },
    { cmd: "item", sessionId: start.data.sessionId, itemId: "i_0123456789abcdef", answer: 0 },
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

it("records a guided check from ticks only and keeps the learner text out of every stored file", async () => {
  let guided: { sessionId: string; item: Item } | null = null;
  for (const unit of ["ENG-T01-C01-U01", "ENG-T01-C01-U02"]) {
    const start = await send({ cmd: "start", unitCode: unit, skillChannel: "writing" });
    let item: Item | null = start.data.item;
    while (item && !guided) {
      if (item.rubric) { guided = { sessionId: start.data.sessionId, item }; break; }
      const next: { data: { nextItem: Item | null } } = await send({ cmd: "answer", sessionId: start.data.sessionId, itemId: item.itemId, ...payloadFor(item) });
      item = next.data.nextItem;
    }
    if (guided) break;
  }
  assert.ok(guided, "a guided writing item is served");
  const { sessionId, item } = guided!;
  const wrong = await send({ cmd: "answer", sessionId, itemId: item.itemId, checks: [true] });
  assert.equal(wrong.data.error, "bad_request");
  const ok = await send({ cmd: "answer", sessionId, itemId: item.itemId, checks: item.rubric!.map(() => true) });
  assert.equal(ok.data.outcome, "self_checked");
  for (const file of readdirSync(folder)) assert.ok(!readFileSync(path.join(folder, file), "utf8").includes(TYPED), file);
});

it("late commit: a retried answer returns the stored outcome and is not counted twice", async () => {
  const start = await send({ cmd: "start", unitCode: UNIT, skillChannel: "reading" });
  const body = { cmd: "answer", sessionId: start.data.sessionId, itemId: start.data.item.itemId, answer: 1 };
  const first = await send(body); // the browser gave up waiting; the engine had already recorded it
  assert.equal(first.data.idempotentReplay, false);
  const retry = await send(body);
  assert.equal(retry.status, 200);
  assert.equal(retry.data.idempotentReplay, true);
  for (const key of ["attemptId", "outcome", "trapTag", "cursor", "reveal"]) assert.deepEqual(retry.data[key], first.data[key], key);
  const summary = await send({ cmd: "summary" });
  assert.equal(summary.data.totalAttempts, 1);
  assert.equal(retry.data.sessionSummary.answeredItems, 1);
  // The next item cannot be answered out of order, and the retry did not move the cursor.
  assert.equal(retry.data.cursor, 1);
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

const ROW_KEYS = ["misses", "name", "recurring", "skillChannel"];

it("review: an empty store gives zero due, an empty list and a calm nothing_to_review", async () => {
  const due = await send({ cmd: "review_due" });
  assert.equal(due.status, 200);
  assert.deepEqual(due.data, { dueCount: 0, byChannel: { reading: 0, writing: 0 } });
  const wrong = await send({ cmd: "wrong_list" });
  assert.deepEqual(wrong.data, { total: 0, entries: [] });
  for (const skillChannel of ["reading", "writing"]) {
    const practice = await send({ cmd: "review_practice", skillChannel });
    assert.deepEqual({ status: practice.status, data: practice.data }, { status: 409, data: { error: "nothing_to_review" } });
  }
});

it("review: only listed fields are accepted, and listening and speaking are never offered", async () => {
  const bad = { status: 400, data: { error: "bad_request" } };
  for (const body of [
    { cmd: "review_due", today: "2026-01-01" },
    { cmd: "review_due", unitCode: UNIT },
    { cmd: "wrong_list", unitCode: UNIT },
    { cmd: "wrong_list", limit: 3 },
    { cmd: "review_practice" },
    { cmd: "review_practice", skillChannel: "listening" },
    { cmd: "review_practice", skillChannel: "speaking" },
    { cmd: "review_practice", skillChannel: "reading", fresh: true },
    { cmd: "review_practice", skillChannel: "reading", today: "2026-01-01" },
  ]) {
    const { status, data } = await send(body);
    assert.deepEqual({ status, data }, bad, JSON.stringify(body));
  }
});

it("review: a real miss lists a plain name only, and review practice runs through item and answer without a key", async () => {
  // Miss one reading question: try each option until the engine says incorrect.
  let missed = false;
  for (let option = 0; option < 4 && !missed; option += 1) {
    const start = await send({ cmd: "start", unitCode: UNIT, skillChannel: "reading" });
    const item = start.data.item as Item | null;
    if (!item || item.responseType !== "mc") break;
    const answer = await send({ cmd: "answer", sessionId: start.data.sessionId, itemId: item.itemId, answer: option });
    missed = answer.data.outcome === "incorrect";
  }
  assert.ok(missed, "one reading miss was recorded");
  const wrong = await send({ cmd: "wrong_list" });
  assert.ok(wrong.data.total >= 1);
  for (const row of wrong.data.entries) {
    assert.deepEqual(Object.keys(row).sort(), ROW_KEYS);
    assert.ok(typeof row.name === "string" && row.name.length > 0);
  }
  for (const name of [...KEY_NAMES, "stage", "dueDate", "archetypeKey", "unitCode", "lastMissDate"]) {
    assert.ok(!wrong.text.includes(`"${name}"`), `wrong_list leaked ${name}`);
    assert.ok(!(await send({ cmd: "review_due" })).text.includes(`"${name}"`), `review_due leaked ${name}`);
  }
  const practice = await send({ cmd: "review_practice", skillChannel: "reading" });
  assert.equal(practice.status, 200);
  assertKeyFree(practice.text);
  assert.ok(practice.data.item && practice.data.totalItems >= 1);
  const next = await send({ cmd: "answer", sessionId: practice.data.sessionId, itemId: practice.data.item.itemId, ...payloadFor(practice.data.item) });
  assert.equal(next.status, 200);
  assert.ok("reveal" in next.data);
});

it("serves any item of a session by itemId, in any order, with a progress list of opaque ids and answered flags only", async () => {
  const start = await send({ cmd: "start", unitCode: UNIT, skillChannel: "reading" });
  assert.equal(start.status, 200);
  const progress: Array<{ itemId: string; answered: boolean }> = start.data.progress;
  assert.ok(progress.length >= 3 && progress.length === start.data.totalItems);
  for (const row of progress) {
    assert.deepEqual(Object.keys(row).sort(), ["answered", "itemId"]);
    assert.match(row.itemId, /^i_[0-9a-f]{16}$/);
    assert.equal(row.answered, false);
  }
  assertKeyFree(start.text);
  const third = await send({ cmd: "item", sessionId: start.data.sessionId, itemId: progress[2].itemId });
  assert.equal(third.status, 200);
  assert.equal(third.data.item.itemId, progress[2].itemId);
  assertKeyFree(third.text);
  const answered = await send({ cmd: "answer", sessionId: start.data.sessionId, itemId: progress[2].itemId, ...payloadFor(third.data.item) });
  assert.equal(answered.status, 200, "question 3 is answered while question 1 is not");
  const after = await send({ cmd: "item", sessionId: start.data.sessionId });
  assert.equal(after.data.item.itemId, progress[0].itemId, "the cursor is still the first unanswered question");
  assert.deepEqual(after.data.progress.map((row: { answered: boolean }) => row.answered), progress.map((_, k) => k === 2));
  const foreign = await send({ cmd: "item", sessionId: start.data.sessionId, itemId: "i_ffffffffffffffff" });
  assert.deepEqual({ status: foreign.status, error: foreign.data.error }, { status: 409, error: "stale_item" });
});

it("cuts progress to {itemId, answered} pairs (also inside a combined reply)", async () => {
  const { cleanProgress } = await import("../src/lib/english/practiceProgress");
  const row = { itemId: "i_0123456789abcdef", answered: true, prompt: "LEAK", extra: 1 };
  const out = cleanProgress({ progress: [row, { itemId: "../x", answered: true }, { itemId: "i_0123456789abcdef", answered: "yes" }, null],
    sessions: { reading: { progress: [row], item: null } } }) as { progress: unknown[]; sessions: { reading: { progress: unknown[] } } };
  assert.deepEqual(out.progress, [{ itemId: "i_0123456789abcdef", answered: true }]);
  assert.deepEqual(out.sessions.reading.progress, [{ itemId: "i_0123456789abcdef", answered: true }]);
  assert.ok(!JSON.stringify(out).includes("LEAK"));
});
