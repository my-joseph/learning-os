import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, it } from "node:test";
import { GET, POST } from "../src/app/api/english/sentences/route";
import { POST as WORDS_POST } from "../src/app/api/english/words/route";
import { localToday } from "../src/lib/english/words/bridge";

const url = "http://localhost/api/english/sentences";
const wordsUrl = "http://localhost/api/english/words";
const session = "sentence-synthetic-session";
const original = "Yesterday, I carried the basket.";
const unconfirmed = "Tomorrow, we open the small bottle.";
const draft = "Two children filled their baskets with pears.";
const privateField = "PRIVATE SNAPSHOT SENTINEL";
let folder: string;
const previous = { root: process.env.LEARNINGOS_ROOT, progress: process.env.PROGRESS_DIR };

function yesterday(): string {
  const d = new Date();
  d.setDate(d.getDate() - 1);
  return localToday(d);
}

beforeEach(() => {
  process.env.LEARNINGOS_ROOT = path.resolve(process.cwd(), "..");
  process.env.PROGRESS_DIR = mkdtempSync(path.join(tmpdir(), "sentences-api-"));
  folder = path.join(process.env.PROGRESS_DIR, "_english");
  mkdirSync(folder);
  writeFileSync(path.join(folder, "vocab.json"), JSON.stringify({
    entries: [{ id: "synthetic-vocab-item", word: "basket", sentence: original, metIn: privateField, originalLine: privateField }],
  }));
});

afterEach(() => {
  rmSync(path.dirname(folder), { recursive: true, force: true });
  for (const [key, value] of [["LEARNINGOS_ROOT", previous.root], ["PROGRESS_DIR", previous.progress]] as const) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
});

async function send(action: string, body: Record<string, unknown> = {}, headers: Record<string, string> = {}) {
  const response = await POST(new Request(url, {
    method: "POST", body: JSON.stringify({ action, session, ...body }),
    headers: { "content-type": "application/json", origin: "http://localhost", ...headers },
  }));
  assert.equal(response.headers.get("cache-control"), "no-store");
  const text = await response.text();
  assert.ok(!text.includes(privateField) && !text.includes(draft));
  return { status: response.status, data: JSON.parse(text) };
}

async function sendWords(body: Record<string, unknown>) {
  const response = await WORDS_POST(new Request(wordsUrl, {
    method: "POST", body: JSON.stringify(body),
    headers: { "content-type": "application/json", host: "localhost" },
  }));
  return { status: response.status, data: JSON.parse(await response.text()) };
}

it("never orders a newly confirmed sentence in the same round, and orders sentences confirmed on an earlier day", async () => {
  const plan = await GET();
  assert.equal(plan.headers.get("cache-control"), "no-store");
  assert.ok("maxConfirm" in (await plan.json()).caps);

  // Round 1: unconfirmed sentence goes write -> end-of-round confirm -> done (no same-day ordering).
  const { data: writeFirst } = await send("start");
  assert.equal(writeFirst.kind, "write");
  assert.equal((await send("write", { itemId: writeFirst.itemId, text: draft })).status, 200);
  const { data: confirmFirst } = await send("next");
  assert.equal(confirmFirst.kind, "confirm");
  assert.equal(confirmFirst.sentence, original);
  assert.deepEqual(await send("order", { itemId: confirmFirst.itemId, order: [0, 1, 2, 3, 4] }), {
    status: 409, data: { error: "stale_item" },
  });
  assert.equal((await send("confirm", { itemId: confirmFirst.itemId, choice: "confirm" })).status, 200);
  assert.deepEqual((await send("next")).data, { kind: "done", reason: "finished" });
  // Repeated open the same day does not reset caps or allow ordering the just-confirmed sentence.
  assert.deepEqual((await send("start", { session: "reopen-same-day-session" })).data, { kind: "done", reason: "finished" });

  // Simulate next local day by backdating confirmation day & clearing today's daily round.
  const state = JSON.parse(readFileSync(path.join(folder, "sentences.json"), "utf8"));
  for (const sid of Object.keys(state.choices)) state.choices[sid] = { choice: "confirm", day: yesterday() };
  delete state.daily;
  writeFileSync(path.join(folder, "sentences.json"), JSON.stringify(state));

  // Also add a second unconfirmed word to exercise the full order -> write -> confirm batch flow.
  writeFileSync(path.join(folder, "vocab.json"), JSON.stringify({
    entries: [
      { id: "synthetic-vocab-item", word: "basket", sentence: original, metIn: privateField, originalLine: privateField },
      { id: "synthetic-vocab-two", word: "bottle", sentence: unconfirmed, metIn: privateField, originalLine: privateField },
    ],
  }));

  const { data: order } = await send("start", { session: "day-two-sentence-session" });
  assert.deepEqual(Object.keys(order).sort(), ["chunks", "itemId", "kind"]);
  assert.equal(order.kind, "order");
  assert.deepEqual([...order.chunks].sort(), ["I", "basket", "carried", "the", "yesterday"]);
  assert.notDeepEqual(order.chunks, ["yesterday", "I", "carried", "the", "basket"]);
  assert.notDeepEqual(order.chunks, ["I", "carried", "the", "basket", "yesterday"]);
  const answer = { itemId: order.itemId, order: order.chunks.map((_: string, index: number) => index) };
  const checks = await Promise.all([
    send("order", { ...answer, session: "day-two-sentence-session" }),
    send("order", { ...answer, session: "day-two-sentence-session" }),
  ]);
  const statuses = checks.map((result) => result.status).sort();
  assert.deepEqual(statuses, [200, 409]);
  assert.deepEqual(checks.find((check) => check.status === 200)?.data, { kind: "ordered", matched: false, sentence: original });

  const { data: write1 } = await send("next", { session: "day-two-sentence-session" });
  assert.deepEqual(Object.keys(write1).sort(), ["itemId", "kind", "scene", "word"]);
  const checked = await send("write", { session: "day-two-sentence-session", itemId: write1.itemId, text: draft, extra: privateField });
  assert.deepEqual(checked.data, {
    kind: "written", checks: { containsWord: true, wordCount: true, english: true, ownSentence: true },
  });
  assert.equal((await send("write", { session: "day-two-sentence-session", itemId: write1.itemId, text: draft })).status, 409);

  const { data: write2 } = await send("next", { session: "day-two-sentence-session" });
  assert.equal(write2.kind, "write");
  assert.equal((await send("write", { session: "day-two-sentence-session", itemId: write2.itemId, text: draft })).status, 200);

  const { data: confirm2 } = await send("next", { session: "day-two-sentence-session" });
  assert.equal(confirm2.kind, "confirm");
  assert.equal(confirm2.sentence, unconfirmed);

  const files = readdirSync(folder);
  assert.ok(files.includes("sentences.json"));
  assert.ok(!files.includes("word_stages.json"));
  const saved = readFileSync(path.join(folder, "sentences.json"), "utf8");
  for (const text of [original, unconfirmed, draft, privateField, "basket"]) assert.ok(!saved.includes(text));
});

it("honours skip across sessions and refuses cross-origin, malformed, and oversized requests", async () => {
  for (const [body, headers] of [
    [{}, { origin: "https://localhost" }],
    [{}, { origin: "http://foreign.test" }],
    [{}, { "content-type": "application/jsonp" }],
    [{ note: draft.repeat(120) }, {}],
  ] as const) {
    const response = await send("start", body, headers);
    assert.deepEqual(response, { status: 400, data: { error: "bad_request" } });
  }
  const malformed = await POST(new Request(url, {
    method: "POST", body: `{"text":"${draft}`, headers: { "content-type": "application/json" },
  }));
  assert.equal(malformed.headers.get("cache-control"), "no-store");
  assert.deepEqual(await malformed.json(), { error: "bad_request" });

  const { data: w } = await send("start");
  assert.equal(w.kind, "write");
  assert.equal((await send("write", { itemId: w.itemId, text: draft })).status, 200);
  const { data: confirm } = await send("next");
  assert.equal(confirm.kind, "confirm");
  assert.equal((await send("confirm", { itemId: confirm.itemId, choice: "skip" })).status, 200);
  assert.deepEqual((await send("next")).data, { kind: "done", reason: "finished" });

  // Next day with a duplicate entry using the same sentence: never offered for confirm/order/scene.
  const state = JSON.parse(readFileSync(path.join(folder, "sentences.json"), "utf8"));
  delete state.daily;
  writeFileSync(path.join(folder, "sentences.json"), JSON.stringify(state));
  const dupe = { id: "another-entry", word: "outside", sentence: "Yesterday, I carried the basket!", useFor: original };
  writeFileSync(path.join(folder, "vocab.json"), JSON.stringify({
    entries: [{ id: "synthetic-vocab-item", word: "basket", sentence: original }, dupe],
  }));
  const { data: nextDayCard } = await send("start", { session: "another-sentence-session" });
  assert.equal(nextDayCard.kind, "write");
  assert.equal(nextDayCard.scene, "");
  assert.ok(!JSON.stringify(nextDayCard).includes(original));
});

it("shares one daily time box and due-item budget with My words", async () => {
  const { caps } = await (await GET()).json();
  // Start My words and expire today's 10-minute box on the server.
  assert.equal((await sendWords({ action: "start" })).status, 200);
  const state = JSON.parse(readFileSync(path.join(folder, "sentences.json"), "utf8"));
  state.daily.expires = Date.now() - 1;
  writeFileSync(path.join(folder, "sentences.json"), JSON.stringify(state));
  assert.deepEqual((await send("start")).data, { kind: "done", reason: "time" });
  assert.deepEqual(await sendWords({ action: "start" }), { status: 409, data: { error: "time_box" } });

  // Reset expires, fill all 12 due slots from My words, and confirm Sentence Builder skips practice items.
  state.daily.expires = Date.now() + 600_000;
  state.daily.wordDue = Array.from({ length: caps.maxDue }, (_, i) => `i_${String(i).padStart(16, "0")}`);
  state.choices = Object.fromEntries([
    ["p_" + "0".repeat(16), { choice: "confirm", day: yesterday() }],
  ]);
  writeFileSync(path.join(folder, "sentences.json"), JSON.stringify(state));
  // With all 12 due slots used and 1 unconfirmed sentence, Sentence Builder skips write/order and goes to end-of-round confirm.
  const { data: card } = await send("start", { session: "full-shared-budget" });
  assert.equal(card.kind, "confirm");
});
