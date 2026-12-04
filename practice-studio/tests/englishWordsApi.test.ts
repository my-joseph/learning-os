import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, it } from "node:test";
import { GET, POST } from "../src/app/api/english/words/route";

// Synthetic words only. The real bank and progress are never read: PROGRESS_DIR is a temp folder.
const WORDS = ["zorbant", "glimbar", "venzilo", "okdrun", "tramby", "quelmix", "praxon", "sundril"];
const POS = ["adjective", "noun", "verb", "noun", "adjective", "verb", "noun", "adjective"];
const SCENE = "SCENE-SENTINEL";
const LINE = "LINE-SENTINEL";
const THAI = "THAI-SENTINEL";
const SESSION = "session-aaaaaaaa";
const DEVICE = "d_0123456789abcdef";
const KEY_NAMES = ["accepted", "alternatives", "lemma", "inflectionsOk", "slipOk", "known"];

let progressDir = "";
let previousProgress: string | undefined;
let previousRoot: string | undefined;
let counter = 0;
const bodies: string[] = [];

function writeBank(words = WORDS) {
  const entries = words.map((word, i) => ({
    id: `synthetic-page-${i}`, word, rawTitle: word, pos: [POS[i]], meaningTh: `${THAI}-${i}`,
    sentence: `The big dog had a ${word} day at home.`, note: "", metIn: `${SCENE}-${i}`, originalLine: `${LINE}-${i}`,
    useFor: `a thing number ${String.fromCharCode(97 + i)} for people in a quiet town`, source: null, status: null,
    created: `2030-01-0${i + 1}`, flags: [],
  }));
  mkdirSync(path.join(progressDir, "_english"), { recursive: true });
  writeFileSync(path.join(progressDir, "_english", "vocab.json"), JSON.stringify({ source: {}, syncedAt: "2030-01-01T00:00:00+00:00", count: entries.length, entries }));
}

/** Seed a synthetic word that reached stage 2 ten days ago (through the engine, never the real progress). */
function seedStageTwo(index: number): string {
  const script = [
    "import sys", "from datetime import date, timedelta",
    "from english_engine import vocab_bank, word_items as wi, word_stages as ws",
    "entries = vocab_bank.load_bank()['entries']; e = entries[int(sys.argv[1])]",
    "store = ws.load_store(); today = date.today()",
    "d1 = (today - timedelta(days=10)).isoformat(); d2 = (today - timedelta(days=8)).isoformat()",
    "wid = ws.opaque_word_id(e['id']); ws.introduce_word(store, wid, d1)",
    "pool = [x for x in entries if x is not e]",
    "def rec(item, day, sess, k): ws.record_attempt(store, wi.attempt_for(item, 'correct', session=sess, day=day, attempt_key=k))",
    "rec(wi.build_items(e, 1)[0], d1, 'sess-seed-0001', 'key-seed-0001')",
    "g = wi.build_items(e, 2, pool=pool, days_since_meet=10)",
    "rec(g[0], d1, 'sess-seed-0001', 'key-seed-0002'); rec(g[1], d2, 'sess-seed-0002', 'key-seed-0003'); rec(g[2], d2, 'sess-seed-0002', 'key-seed-0004')",
    "ws.save_store(store); print(wid)",
  ].join("\n");
  const root = path.resolve(process.cwd(), "..");
  const run = spawnSync("python3", ["-c", script, String(index)], { cwd: root, env: { ...process.env, PYTHONPATH: root, PROGRESS_DIR: progressDir }, encoding: "utf8" });
  assert.equal(run.status, 0, "seeding failed");
  return run.stdout.trim();
}

const readStore = () => JSON.parse(readFileSync(path.join(progressDir, "_english", "word_stages.json"), "utf8"));

async function get(query = "") {
  const response = await GET(new Request(`http://localhost/api/english/words${query}`));
  const text = await response.text();
  bodies.push(text);
  return { status: response.status, json: JSON.parse(text) as Record<string, any> };
}

async function post(body: unknown, headers: Record<string, string> = {}) {
  const response = await POST(new Request("http://localhost/api/english/words", {
    method: "POST", headers: { "content-type": "application/json", host: "localhost", ...headers }, body: typeof body === "string" ? body : JSON.stringify(body),
  }));
  const text = await response.text();
  bodies.push(text);
  return { status: response.status, json: JSON.parse(text) as Record<string, any> };
}

const key = () => `key-${String(++counter).padStart(8, "0")}`;
const answer = (wordId: string, itemId: string, text: string, extra: Record<string, unknown> = {}) =>
  post({ action: "answer", wordId, itemId, answer: text, session: SESSION, attemptKey: key(), mode: "due", firstTry: true, ...extra });

async function meetTwo() {
  const plan = await get(`?view=plan&device=${DEVICE}`);
  const ids = plan.json.new.map((row: { wordId: string }) => row.wordId) as string[];
  for (const wordId of ids) assert.equal((await post({ action: "meet", wordId, session: SESSION, attemptKey: key() })).status, 200);
  return ids;
}

beforeEach(() => {
  progressDir = mkdtempSync(path.join(tmpdir(), "words-api-"));
  previousProgress = process.env.PROGRESS_DIR;
  previousRoot = process.env.LEARNINGOS_ROOT;
  process.env.PROGRESS_DIR = progressDir;
  process.env.LEARNINGOS_ROOT = path.resolve(process.cwd(), "..");
  bodies.length = 0;
});
afterEach(() => {
  if (previousProgress === undefined) delete process.env.PROGRESS_DIR; else process.env.PROGRESS_DIR = previousProgress;
  if (previousRoot === undefined) delete process.env.LEARNINGOS_ROOT; else process.env.LEARNINGOS_ROOT = previousRoot;
  rmSync(progressDir, { recursive: true, force: true });
});

describe("My words API", () => {
  it("reports an empty state when there is no word list or it is empty", async () => {
    assert.equal((await get()).json.state, "no_bank");
    writeBank([]);
    const empty = await get();
    assert.equal(empty.json.state, "empty_bank");
    assert.deepEqual(empty.json.due, []);
    assert.equal((await get("?view=summary")).json.state, "empty_bank");
  });

  it("sends a plan of opaque ids and counts only", async () => {
    writeBank();
    const plan = await get(`?view=plan&device=${DEVICE}`);
    assert.equal(plan.status, 200);
    assert.equal(plan.json.state, "ok");
    assert.equal(plan.json.new.length, 2);
    assert.deepEqual(plan.json.caps, { maxDueItems: 12, maxNewPerDay: 2, newToday: 0, minutes: 10 });
    const text = JSON.stringify(plan.json);
    for (const word of WORDS) assert.ok(!text.includes(word));
    for (const needle of [SCENE, LINE, THAI, "a thing number", ...KEY_NAMES]) assert.ok(!text.includes(needle), needle);
    assert.ok(plan.json.new.every((row: { wordId: string }) => /^w_[0-9a-f]{16}$/.test(row.wordId)));
  });

  it("shows the scene fields only on the stage-1 meet card and hands out one key-free item at a time", async () => {
    writeBank();
    const [first] = await meetTwo();
    const meet = await post({ action: "item", wordId: first, stage: 1 });
    assert.equal(meet.status, 200);
    assert.ok(String(meet.json.card.originalLine).startsWith(LINE) && String(meet.json.card.metIn).startsWith(SCENE));
    const plan = await get(`?view=plan&device=${DEVICE}`);
    assert.equal(plan.json.due.length, 2, "both started words are due for a same-day check");
    const [due] = plan.json.due as { wordId: string; itemId: string }[];
    const item = await post({ action: "item", wordId: due.wordId, itemId: due.itemId });
    assert.equal(item.status, 200);
    assert.equal(item.json.card, undefined);
    for (const name of KEY_NAMES) assert.ok(!(name in item.json.item), name);
    const text = JSON.stringify(item.json);
    for (const needle of [SCENE, LINE, THAI]) assert.ok(!text.includes(needle));
    const others = WORDS.filter((word) => !String(item.json.item.prompt).includes(word) && !(item.json.item.options ?? []).includes(word));
    assert.ok(others.length > 0);
    assert.ok(!JSON.stringify(item.json).includes(`"word":`), "no bank entry fields are sent");
  });

  it("never puts an answer key, accepted set or other learner word in any response before an answer", async () => {
    writeBank();
    const ids = await meetTwo();
    const plan = await get(`?view=plan&device=${DEVICE}`);
    const asked = new Set<string>();
    for (const row of plan.json.due as { wordId: string; itemId: string }[]) {
      const item = await post({ action: "item", wordId: row.wordId, itemId: row.itemId });
      asked.add(JSON.stringify(item.json.item));
    }
    const summary = await get("?view=summary");
    assert.equal(summary.json.started, 2);
    const planAndSummary = JSON.stringify([plan.json, summary.json]);
    for (const word of WORDS) assert.ok(!planAndSummary.includes(word));
    for (const text of bodies) for (const name of KEY_NAMES) assert.ok(!text.includes(`"${name}"`), name);
    assert.equal(ids.length, 2);
    assert.equal(asked.size, 2);
  });

  it("grades a typed item on the server: slip is neutral and its retry is not recorded; wrong shows the answer", async () => {
    writeBank();
    const wordId = seedStageTwo(0);
    const plan = await get(`?view=plan&device=${DEVICE}`);
    const row = (plan.json.due as { wordId: string; itemId: string }[]).find((entry) => entry.wordId === wordId);
    assert.ok(row, "the stage-2 word is due");
    const item = (await post({ action: "item", wordId, itemId: row.itemId })).json.item;
    assert.equal(item.options, null, "stage 3 items are typed with no options");
    assert.equal(item.stage, 3);
    const before = readStore().words[wordId].attempts.length;
    // Unknown fields are ignored: the route cannot be told to record a speed trial or a result.
    const slip = await answer(wordId, row.itemId, "zorbanx", { kind: "speed", result: "correct", accepted: ["zorbanx"] });
    assert.equal(slip.json.result, "spelling_slip");
    assert.equal(slip.json.expected, undefined, "a slip keeps the word hidden");
    assert.equal(slip.json.stageBefore, slip.json.stageAfter);
    const afterSlip = readStore().words[wordId].attempts;
    assert.equal(afterSlip.length, before + 1);
    assert.equal(afterSlip.at(-1).result, "spelling_slip");
    assert.equal(afterSlip.at(-1).kind, "recall");
    const retryWrong = await answer(wordId, row.itemId, "still not it", { mode: "retry", firstTry: false });
    assert.equal(retryWrong.json.result, "wrong");
    assert.equal(retryWrong.json.recorded, "not_recorded");
    assert.equal(retryWrong.json.expected, "zorbant");
    assert.equal(readStore().words[wordId].attempts.length, before + 1, "a retry never creates a miss");
    const wrong = await answer(wordId, row.itemId, "definitely not it");
    assert.equal(wrong.json.result, "wrong");
    assert.equal(wrong.json.expected, "zorbant");
    assert.equal(wrong.json.stageBefore, wrong.json.stageAfter);
    assert.equal(readStore().words[wordId].attempts.at(-1).result, "miss");
    const right = await answer(wordId, row.itemId, "zorbant", { firstTry: false });
    assert.equal(right.json.result, "correct");
  });

  it("records a correct typed answer and its latency without any text", async () => {
    writeBank();
    const wordId = seedStageTwo(1);
    const plan = await get(`?view=plan&device=${DEVICE}`);
    const row = (plan.json.due as { wordId: string; itemId: string }[]).find((entry) => entry.wordId === wordId)!;
    const ok = await answer(wordId, row.itemId, "glimbar", { latencyMs: 640, device: DEVICE, idle: false, tabSwitch: true });
    assert.equal(ok.json.result, "correct");
    const last = readStore().words[wordId].attempts.at(-1);
    assert.equal(last.latencyMs, 640);
    assert.equal(last.tabSwitch, true);
    assert.equal(last.device, DEVICE);
    assert.ok(!JSON.stringify(last).includes("glimbar"));
  });

  it("holds the new-word cap and rejects a third meet", async () => {
    writeBank();
    await meetTwo();
    const plan = await get(`?view=plan&device=${DEVICE}`);
    assert.deepEqual(plan.json.new, []);
    assert.equal(plan.json.caps.newToday, 2);
    const store = JSON.parse(readFileSync(path.join(progressDir, "_english", "word_stages.json"), "utf8"));
    const third = "w_" + createHash("sha256").update("wordId:synthetic-page-5").digest("hex").slice(0, 16);
    assert.ok(!(third in store.words));
    const capped = await post({ action: "meet", wordId: third, session: SESSION, attemptKey: key() });
    assert.equal(capped.status, 409);
    assert.deepEqual(capped.json, { error: "cap" });
    assert.equal(Object.keys(readStore().words).length, 2);
  });

  it("stores no word text in the records", async () => {
    writeBank();
    await meetTwo();
    const [due] = (await get(`?view=plan&device=${DEVICE}`)).json.due as { wordId: string; itemId: string }[];
    await answer(due.wordId, due.itemId, "something else entirely", { latencyMs: 640, help: true });
    const raw = readFileSync(path.join(progressDir, "_english", "word_stages.json"), "utf8");
    for (const needle of [...WORDS, SCENE, LINE, THAI, "something else entirely", "a thing number"]) assert.ok(!raw.includes(needle), needle);
  });

  it("rejects malformed, cross-origin and oversized requests", async () => {
    writeBank();
    assert.equal((await get("?view=nope")).status, 400);
    assert.equal((await get("?view=plan&device=laptop")).status, 400);
    assert.equal((await post("not json")).status, 400);
    assert.equal((await post({ action: "item", wordId: "zorbant", stage: 1 })).status, 400);
    assert.equal((await post({ action: "nope" })).status, 400);
    assert.equal((await post({ action: "words", which: "everything" })).status, 400);
    assert.equal((await post({ action: "calibrate", device: DEVICE, latencyMs: 0 })).status, 400);
    assert.equal((await post({ action: "item", wordId: "w_" + "a".repeat(16), stage: 1 }, { origin: "http://evil.example" })).status, 400);
    const big = await post({ action: "answer", wordId: "w_" + "a".repeat(16), itemId: "i_" + "a".repeat(16), answer: "x".repeat(5000), session: SESSION, attemptKey: key(), mode: "due" });
    assert.equal(big.status, 400);
    const noJson = await POST(new Request("http://localhost/api/english/words", { method: "POST", headers: { "content-type": "text/plain" }, body: "{}" }));
    assert.equal(noJson.status, 400);
    const unknownWord = await post({ action: "item", wordId: "w_" + "a".repeat(16), stage: 1 });
    assert.equal(unknownWord.status, 404);
    assert.deepEqual(unknownWord.json, { error: "unknown_word" });
  });

  it("records copy-type calibration per device and reports the trial count", async () => {
    writeBank();
    for (const ms of [420, 380, 400]) assert.equal((await post({ action: "calibrate", device: DEVICE, latencyMs: ms })).status, 200);
    const last = await post({ action: "calibrate", device: DEVICE, latencyMs: 410 });
    assert.equal(last.json.trials, 4);
    assert.equal(last.json.ready, true);
    const store = JSON.parse(readFileSync(path.join(progressDir, "_english", "word_stages.json"), "utf8"));
    assert.deepEqual(Object.keys(store.calibration), [DEVICE]);
  });

  it("lists words only when asked for a summary list", async () => {
    writeBank();
    await meetTwo();
    const none = await post({ action: "words", which: "slipping" });
    assert.deepEqual(none.json, { words: [] });
  });
});
