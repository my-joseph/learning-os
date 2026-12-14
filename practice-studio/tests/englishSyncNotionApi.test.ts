import assert from "node:assert/strict";
import { afterEach, beforeEach, it } from "node:test";
import { NextRequest } from "next/server";
import { POST, } from "../src/app/api/english/sync-notion/route";
import { setEnglishNotionSyncSpawnerForTests } from "../src/lib/english/notionSyncRunner";

const url = "http://localhost/api/english/sync-notion";
const valid = { unitCode: "ENG-T01-C01-U01", skillChannel: "reading" };
const request = (body: unknown, init: RequestInit = {}) => new Request(url, {
  method: "POST", headers: { "content-type": "application/json", origin: "http://localhost" },
  body: JSON.stringify(body), ...init,
});
const read = async (response: Response) => {
  assert.equal(response.headers.get("cache-control"), "no-store");
  return { status: response.status, data: await response.json() as Record<string, unknown> };
};

const previousPilot = process.env.LEARNINGOS_PILOT;
beforeEach(() => { delete process.env.LEARNINGOS_PILOT; });
afterEach(() => {
  setEnglishNotionSyncSpawnerForTests(null);
  if (previousPilot === undefined) delete process.env.LEARNINGOS_PILOT;
  else process.env.LEARNINGOS_PILOT = previousPilot;
});

it("rejects malformed, cross-origin, and oversized requests with no-store JSON", async () => {
  for (const body of [
    { ...valid, today: "2026-12-14" }, { ...valid, fresh: true },
    { ...valid, unitCode: "bad" }, { ...valid, skillChannel: "listening" },
    { ...valid, dryRun: "yes" },
  ]) {
    const result = await read(await POST(request(body)));
    assert.deepEqual(result, { status: 400, data: { ok: false, error: "bad_request" } });
  }
  assert.equal((await read(await POST(request(valid, { headers: { "content-type": "application/json", origin: "http://evil.example" } })))).status, 400);
  assert.equal((await read(await POST(new Request(url, { method: "POST", headers: { "content-type": "text/plain" }, body: "{}" })))).status, 400);
  const huge = "x".repeat(5 * 1024);
  assert.equal((await read(await POST(request(huge)))).status, 400);
});

it("pilot mode acknowledges without spawning Python", async () => {
  process.env.LEARNINGOS_PILOT = "1";
  let spawned = false;
  setEnglishNotionSyncSpawnerForTests(async () => { spawned = true; return { code: 0, stdout: "" }; });
  const result = await read(await POST(request(valid)));
  assert.deepEqual(result.data, { ok: true, pilotSkipped: true, dryRun: true, skillChannel: "reading", totalCount: 0, createdCount: 0, updatedCount: 0, skippedCount: 0, failedCount: 0 });
  assert.equal(spawned, false);
});

it("uses the engine dry-run result and maps runner outcomes", async () => {
  setEnglishNotionSyncSpawnerForTests(async () => ({ code: 0, stdout: JSON.stringify({ totalCount: 1, createdCount: 0, updatedCount: 0, skippedCount: 0, failedCount: 0, dryRun: true }) }));
  let result = await read(await POST(request({ ...valid, dryRun: true })));
  assert.equal(result.status, 200);
  assert.equal(result.data.dryRun, true);

  setEnglishNotionSyncSpawnerForTests(async () => ({ code: 0, stdout: JSON.stringify({ totalCount: 1, createdCount: 0, updatedCount: 0, skippedCount: 0, failedCount: 1, dryRun: true }) }));
  result = await read(await POST(request(valid)));
  assert.equal(result.status, 502);
  assert.equal(result.data.dryRun, true);

  setEnglishNotionSyncSpawnerForTests(async () => ({ code: 2, stdout: JSON.stringify({ error: "missing_token" }) }));
  assert.equal((await read(await POST(request(valid)))).status, 409);
  setEnglishNotionSyncSpawnerForTests(async () => ({ code: 2, stdout: JSON.stringify({ error: "corrupt_store" }) }));
  assert.equal((await read(await POST(request(valid)))).status, 500);
  setEnglishNotionSyncSpawnerForTests(async () => ({ code: 2, stdout: JSON.stringify({ error: "bad_request" }) }));
  assert.equal((await read(await POST(request(valid)))).status, 400);
});

it("maps empty, timeout, unavailable, and same-channel lock outcomes", async () => {
  setEnglishNotionSyncSpawnerForTests(async () => ({ code: 0, stdout: JSON.stringify({ totalCount: 0, createdCount: 0, updatedCount: 0, skippedCount: 0, failedCount: 0, dryRun: true }) }));
  assert.equal((await read(await POST(request(valid)))).data.error, "nothing_to_sync");
  setEnglishNotionSyncSpawnerForTests(async () => ({ code: null, stdout: "", timedOut: true }));
  assert.equal((await read(await POST(request(valid)))).data.error, "timeout");
  setEnglishNotionSyncSpawnerForTests(async () => ({ code: null, stdout: "" }));
  assert.equal((await read(await POST(request(valid)))).data.error, "sync_failed");

  let release!: () => void;
  setEnglishNotionSyncSpawnerForTests(() => new Promise((resolve) => { release = () => resolve({ code: 0, stdout: JSON.stringify({ totalCount: 1, createdCount: 1, updatedCount: 0, skippedCount: 0, failedCount: 0, dryRun: false }) }); }));
  const first = POST(request(valid));
  const locked = await read(await POST(request(valid)));
  assert.deepEqual(locked, { status: 409, data: { ok: false, error: "already_syncing" } });
  release();
  assert.equal((await read(await first)).status, 200);
});
