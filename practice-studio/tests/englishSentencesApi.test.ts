import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, it } from "node:test";
import { GET, POST } from "../src/app/api/english/sentences/route";

const url = "http://localhost/api/english/sentences";
const session = "sentence-synthetic-session";
const original = "Yesterday, I carried the basket.";
const draft = "Two children filled their baskets with pears.";
const privateField = "PRIVATE SNAPSHOT SENTINEL";
let folder: string;
const previous = { root: process.env.LEARNINGOS_ROOT, progress: process.env.PROGRESS_DIR };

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

it("returns one public item at a time, checks once, and records text-free flags", async () => {
  const plan = await GET();
  assert.equal(plan.headers.get("cache-control"), "no-store");
  assert.deepEqual(Object.keys(await plan.json()), ["caps"]);
  const { data: confirm } = await send("start");
  assert.equal(confirm.sentence, original);
  assert.equal(confirm.kind, "confirm");
  assert.deepEqual(await send("order", { itemId: confirm.itemId, order: [0, 1, 2, 3, 4] }), {
    status: 409, data: { error: "stale_item" },
  });
  assert.equal((await send("confirm", { itemId: confirm.itemId, choice: "confirm" })).status, 200);
  const { data: order } = await send("next");
  assert.deepEqual(Object.keys(order).sort(), ["chunks", "itemId", "kind"]);
  assert.equal(order.kind, "order");
  assert.deepEqual([...order.chunks].sort(), ["I", "basket", "carried", "the", "yesterday"]);
  assert.notDeepEqual(order.chunks, ["yesterday", "I", "carried", "the", "basket"]);
  assert.notDeepEqual(order.chunks, ["I", "carried", "the", "basket", "yesterday"]);
  const answer = { itemId: order.itemId, order: order.chunks.map((_: string, index: number) => index) };
  const checks = await Promise.all([send("order", answer), send("order", answer)]);
  const statuses = checks.map((result) => result.status).sort();
  assert.deepEqual(statuses, [200, 409]);
  assert.deepEqual(checks.find((check) => check.status === 200)?.data, { kind: "ordered", matched: false, sentence: original });
  const { data: write } = await send("next");
  assert.deepEqual(Object.keys(write).sort(), ["itemId", "kind", "scene", "word"]);
  const checked = await send("write", { itemId: write.itemId, text: draft, extra: privateField });
  assert.deepEqual(checked.data, {
    kind: "written", checks: { containsWord: true, wordCount: true, english: true, ownSentence: true },
  });
  assert.equal((await send("write", { itemId: write.itemId, text: draft })).status, 409);
  const files = readdirSync(folder);
  assert.ok(files.includes("sentences.json"));
  assert.ok(!files.includes("word_stages.json"));
  const saved = readFileSync(path.join(folder, "sentences.json"), "utf8");
  for (const text of [original, draft, privateField, "basket"]) assert.ok(!saved.includes(text));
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
  const { data: confirm } = await send("start");
  assert.equal((await send("confirm", { itemId: confirm.itemId, choice: "skip" })).status, 200);
  for (const action of ["next", "start"]) {
    const { data } = await send(action, action === "start" ? { session: "another-sentence-session" } : {});
    assert.equal(data.kind, "write");
    assert.ok(!JSON.stringify(data).includes(original));
  }
});

it("applies the remaining My words time and due slots in the bridge", async () => {
  const { caps } = await (await GET()).json();
  assert.deepEqual((await send("start", { startedAt: Date.now() - caps.minutes * 60_000, wordDue: 0 })).data,
    { kind: "done", reason: "time" });
  assert.deepEqual((await send("start", { session: "full-shared-budget", startedAt: Date.now(), wordDue: caps.maxDue })).data,
    { kind: "done", reason: "finished" });
});
