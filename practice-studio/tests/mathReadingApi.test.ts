import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, it } from "node:test";
import { POST } from "../src/app/api/math-reading/route";
import { MAX_ENGLISH_READING_LENGTH, MAX_MATH_READING_INPUT_LENGTH } from "../src/lib/mathReading";

const URL = "http://localhost/api/math-reading";
const ROOT = mkdtempSync(path.join(tmpdir(), "studio-math-reading-"));
const previousRoot = process.env.LEARNINGOS_ROOT;
const previousSentinel = process.env.MATH_READING_SECRET_SENTINEL;

before(() => {
  // An isolated CLI fixture checks the real spawn, stdin mapping and env without
  // requiring the parser lane or touching drill data, Notion or progress.
  const moduleDir = path.join(ROOT, "math_engine");
  mkdirSync(moduleDir);
  writeFileSync(path.join(moduleDir, "answer_reading.py"), `
import json, os, sys, time

data = json.load(sys.stdin)
assert len(sys.argv) == 1
assert set(data) == {"math_input", "english_reading"}
assert "MATH_READING_SECRET_SENTINEL" not in os.environ
math_input, reading = data["math_input"], data["english_reading"]
if math_input == "timeout":
    time.sleep(30)
if math_input == "exit":
    print(json.dumps({"status": "match"}))
    sys.exit(2)
if math_input == "overflow":
    print(json.dumps({"status": "match", "private": "x" * 2048}))
    sys.exit()
if math_input == "bad output":
    print("private child output")
    sys.exit()
if math_input == "unknown":
    print(json.dumps({"status": "private string"}))
    sys.exit()
cases = {"3+5": "Three plus five", "5": "Five", "i": "i"}
status = "unsupported" if math_input not in cases else "match" if cases[math_input] == reading else "mismatch"
print(json.dumps({"status": status, "private": reading}))
`);
  process.env.LEARNINGOS_ROOT = ROOT;
  process.env.MATH_READING_SECRET_SENTINEL = "synthetic";
});

after(() => {
  if (previousRoot === undefined) delete process.env.LEARNINGOS_ROOT;
  else process.env.LEARNINGOS_ROOT = previousRoot;
  if (previousSentinel === undefined) delete process.env.MATH_READING_SECRET_SENTINEL;
  else process.env.MATH_READING_SECRET_SENTINEL = previousSentinel;
  rmSync(ROOT, { recursive: true, force: true });
});

function request(body: string, headers: Record<string, string> = {}) {
  return new Request(URL, {
    method: "POST", body,
    headers: { "content-type": "application/json", origin: "http://localhost", ...headers },
  });
}

async function expectResponse(req: Request, status: number, expected: unknown) {
  const response = await POST(req);
  assert.equal(response.status, status);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(await response.json(), expected);
}

it("maps only the expected fields, trims input and exposes only an allowed status", async () => {
  for (const [mathInput, reading, status] of [
    [" 3+5 ", " Three plus five ", "match"],
    ["5", "Five", "match"],
    ["i", "i", "match"],
    ["3+5", "Three minus five", "mismatch"],
    ["2x", "two x", "unsupported"],
    ["1".repeat(MAX_MATH_READING_INPUT_LENGTH), "x".repeat(MAX_ENGLISH_READING_LENGTH), "unsupported"],
  ]) {
    await expectResponse(request(JSON.stringify({ mathInput, reading })), 200, { status });
  }
});

it("rejects invalid fields, excess bytes, cross-origin posts and non-JSON bodies", async () => {
  const valid = { mathInput: "3+5", reading: "Three plus five" };
  for (const body of [
    "{", "[]", " ".repeat(8 * 1024 + 1) + JSON.stringify(valid),
    JSON.stringify({ ...valid, itemId: "extra" }),
    JSON.stringify({ ...valid, reading: "x".repeat(MAX_ENGLISH_READING_LENGTH + 1) }),
    JSON.stringify({ ...valid, mathInput: "x".repeat(MAX_MATH_READING_INPUT_LENGTH + 1) }),
    JSON.stringify({ ...valid, reading: " " }),
    JSON.stringify({ ...valid, mathInput: ["3+5"] }),
    JSON.stringify({ ...valid, reading: null }),
  ]) {
    await expectResponse(request(body), 400, { error: "bad_request" });
  }
  await expectResponse(request(JSON.stringify(valid), { origin: "https://example.com" }), 400, { error: "bad_request" });
  await expectResponse(request(JSON.stringify(valid), { "content-type": "text/plain" }), 400, { error: "bad_request" });
});

it("returns generic errors for bad status, exit failure, malformed and overlarge output", async () => {
  for (const mathInput of ["unknown", "exit", "bad output", "overflow"]) {
    await expectResponse(request(JSON.stringify({ mathInput, reading: "private" })), 503, { error: "unavailable" });
  }
});

it("returns within the route deadline when the child hangs", async () => {
  await expectResponse(request(JSON.stringify({ mathInput: "timeout", reading: "private" })), 504, { error: "unavailable" });
});
