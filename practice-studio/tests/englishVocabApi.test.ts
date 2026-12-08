import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, it } from "node:test";
import { POST } from "../src/app/api/english/vocab/route";
import { GET } from "../src/app/api/english/words/route";
import { runVocabAdd, VOCAB_BRIDGE_STATUS } from "../src/lib/english/words/vocabBridge";

let progressDir: string;
const keys = ["LEARNINGOS_ROOT", "PROGRESS_DIR", "LEARNINGOS_PILOT", "NOTION_DRY_RUN", "LEARNINGOS_VOCAB_DB"] as const;
const previous = keys.map((key) => process.env[key]);
const sample = {
  word: "  glimbar  ", pos: ["Noun"], meaningTh: "a tool", sentence: "She put the glimbar away.",
  useFor: "a tool for cleaning", metIn: "PRIVATE-SCENE", originalLine: "PRIVATE-LINE",
  note: "synthetic", source: "Movies", status: "New word",
};

beforeEach(() => {
  progressDir = mkdtempSync(path.join(tmpdir(), "english-vocab-api-"));
  Object.assign(process.env, {
    LEARNINGOS_ROOT: path.resolve(process.cwd(), ".."),
    PROGRESS_DIR: progressDir,
    LEARNINGOS_PILOT: "1",
    NOTION_DRY_RUN: "1",
    LEARNINGOS_VOCAB_DB: "synthetic-db",
  });
});
afterEach(() => {
  keys.forEach((key, index) => {
    const value = previous[index];
    if (value === undefined) delete process.env[key]; else process.env[key] = value;
  });
  rmSync(progressDir, { recursive: true, force: true });
});

async function post(body: string | object, headers: Record<string, string> = {}) {
  const response = await POST(new Request("http://localhost/api/english/vocab", {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  }));
  assert.equal(response.headers.get("cache-control"), "no-store");
  const raw = await response.text();
  for (const field of ["glimbar", "PRIVATE-SCENE", "PRIVATE-LINE", "synthetic-db"]) assert.ok(!raw.includes(field));
  return { status: response.status, data: JSON.parse(raw) };
}

it("rejects cross-origin, malformed, non-object, wrong content type and oversized bodies", async () => {
  const bad = { status: 400, data: { error: "bad_request" } };
  assert.deepEqual(await post(sample, { origin: "https://example.com" }), bad);
  assert.deepEqual(await post(sample, { origin: "https://localhost" }), bad);
  assert.deepEqual(await post(sample, { "content-type": "application/jsonp" }), bad);
  assert.deepEqual(await post(sample, { "content-length": "8193" }), bad);
  assert.deepEqual(await post({ word: "é".repeat(4500) }), bad);
  for (const value of ["[]", "null", "not JSON", '{"word":"glimbar","__proto__":{}}']) assert.deepEqual(await post(value), bad);
});

it("validates known field types and bounds before adding a word", async () => {
  const cases = [
    [{ word: " " }, "empty_word"],
    [{ word: 4 }, "bad_request"],
    [{ word: "x".repeat(121) }, "bad_request"],
    [{ sentence: "x".repeat(501) }, "bad_request"],
    [{ meaningTh: "x".repeat(301) }, "bad_request"],
    [{ originalLine: [] }, "bad_request"],
    [{ pos: [4] }, "invalid_pos"],
    [{ pos: "Noun" }, "invalid_pos"],
    [{ source: "Movies,Coding" }, "invalid_source"],
    [{ source: "x".repeat(41) }, "invalid_source"],
    [{ status: "Archived" }, "invalid_status"],
    [{ status: "draft" }, "invalid_status"],
    [{ status: " Draft " }, "invalid_status"],
    [{ status: "DRAFT" }, "invalid_status"],
    [{ allowDuplicate: "true" }, "bad_request"],
    [{ secret: "extra" }, "bad_request"],
  ] as const;
  for (const [extra, error] of cases) assert.deepEqual(await post({ ...sample, ...extra }), { status: 400, data: { error } });
});

it("forwards dry run and adds into the temporary pilot snapshot when dry run is off", async () => {
  const folder = path.join(progressDir, "_english");
  mkdirSync(folder);
  writeFileSync(path.join(folder, "known_words.txt"), "glimbar\n");
  const snapshot = path.join(folder, "vocab.json");
  const dry = await post(sample, { "content-type": "application/json; charset=UTF-8", origin: "http://localhost" });
  assert.equal(dry.status, 200);
  assert.equal(dry.data.localSynced, false);
  assert.throws(() => readFileSync(snapshot));
  delete process.env.NOTION_DRY_RUN;
  const added = await post(sample);
  assert.deepEqual(added, { status: 200, data: { ok: true, notionSynced: false, localSynced: true, playableInMyWords: true } });
  const { entries } = JSON.parse(readFileSync(snapshot, "utf8"));
  assert.equal(entries[0].word, sample.word.trim());
  assert.equal(entries[0].metIn, sample.metIn);
  assert.equal(entries[0].originalLine, sample.originalLine);
  const plan = await GET(new Request("http://localhost/api/english/words"));
  assert.equal((await plan.json()).new.length, 1);
  assert.deepEqual(await post(sample), { status: 409, data: { error: "duplicate_word" } });
  assert.equal((await post({ ...sample, allowDuplicate: true })).status, 200);
});

it("passes private input only on stdin, preserves partial success and discards unknown output fields", async () => {
  const result = await runVocabAdd(sample, (command, args, options) => {
    assert.match(command, /python/);
    assert.deepEqual(args, ["-m", "english_engine.vocab_bank", "add", "--stdin-json"]);
    assert.equal(options.cwd, process.env.LEARNINGOS_ROOT);
    assert.deepEqual(options.stdio, ["pipe", "pipe", "ignore"]);
    assert.equal(options.env?.NOTION_DRY_RUN, "1");
    assert.equal(options.env?.LEARNINGOS_VOCAB_DB, "synthetic-db");
    assert.ok(!Object.hasOwn(options.env ?? {}, "NOTION_TOKEN"));
    const script = `const body = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
      console.log(JSON.stringify({ error: "local_save_failed", notionSynced: body.metIn === "PRIVATE-SCENE", originalLine: body.originalLine }));
      process.exitCode = 1;`;
    return spawn(process.execPath, ["-e", script], options);
  });
  assert.deepEqual(result, { ok: false, error: "local_save_failed", notionSynced: true, localSynced: false });
  assert.equal(VOCAB_BRIDGE_STATUS.local_save_failed, 500);
  const malformed = await runVocabAdd(sample, (_command, _args, options) =>
    spawn(process.execPath, ["-e", 'process.stdout.write("PRIVATE-LINE")'], options));
  assert.deepEqual(malformed, { ok: false, error: "unavailable" });
});

it("saves a Draft word, never offers it in My words, and keeps duplicate and limit checks", async () => {
  delete process.env.NOTION_DRY_RUN;
  const folder = path.join(progressDir, "_english");
  mkdirSync(folder);
  writeFileSync(path.join(folder, "known_words.txt"), "glimbar\nzorbant\n");
  const bare = await post({ word: "glimbar", status: "Draft" });
  assert.deepEqual(bare, { status: 200, data: { ok: true, notionSynced: false, localSynced: true, playableInMyWords: false } });
  // Complete detail still does not make a draft playable.
  const full = await post({ ...sample, word: "glimbar", pos: ["Verb"], status: "Draft", allowDuplicate: true });
  assert.equal(full.status, 200);
  assert.equal(full.data.playableInMyWords, false);
  const { entries } = JSON.parse(readFileSync(path.join(folder, "vocab.json"), "utf8"));
  assert.deepEqual(entries.map((entry: { status: string }) => entry.status), ["Draft", "Draft"]);
  const plan = await (await GET(new Request("http://localhost/api/english/words"))).json();
  const draftIds = new Set(entries.map((entry: { id: string }) => entry.id));
  assert.equal(draftIds.size, 2);
  assert.equal(plan.state, "empty_bank");
  assert.equal(plan.onlyDrafts, true);
  assert.deepEqual(plan.new, []);
  // With one normal word beside the two drafts, exactly that one word is offered (a leaked draft would make two).
  const normal = await post({ word: "zorbant", pos: ["Noun"], meaningTh: "m", sentence: "A zorbant sat there today.", useFor: "a thing for a quiet town" });
  assert.equal(normal.status, 200);
  const mixed = await (await GET(new Request("http://localhost/api/english/words"))).json();
  assert.equal(mixed.state, "ok");
  assert.equal(mixed.new.length, 1);
  assert.equal(mixed.onlyDrafts, undefined);
  assert.deepEqual(await post({ word: "glimbar", status: "Draft" }), { status: 409, data: { error: "duplicate_word" } });
  assert.equal((await post({ word: "glimbar", pos: ["Noun"], status: "Draft", allowDuplicate: true })).status, 200);
  const limits = { word: "w".repeat(120), meaningTh: "m".repeat(300), sentence: "s".repeat(500), note: "n".repeat(500), status: "Draft" };
  assert.equal((await post(limits)).status, 200);
  assert.deepEqual(await post({ ...limits, word: "w".repeat(121) }), { status: 400, data: { error: "bad_request" } });
});
