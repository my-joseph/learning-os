import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";

const runner = path.resolve(__dirname, "../scripts/run-telemetry-tests.mjs");

function run(list: string) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "telemetry-runner-"));
  try {
    const file = path.join(dir, "list.txt");
    fs.writeFileSync(file, list);
    const r = spawnSync(process.execPath, [runner, file], { encoding: "utf8" });
    return { status: r.status, out: `${r.stdout}${r.stderr}` };
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

describe("run-telemetry-tests", () => {
  it("fails on an empty or comments-only list", () => {
    const r = run("# only a comment\n\n");
    assert.equal(r.status, 1);
    assert.match(r.out, /no test commands found/);
  });

  it("rejects quoted env values", () => {
    const r = run("NODE_OPTIONS='--a=b' -e 1\n");
    assert.equal(r.status, 1);
    assert.match(r.out, /must not be quoted/);
  });

  it("passes env through and reports the full line on failure", () => {
    const ok = run("FOO=bar -e process.exit(process.env.FOO==='bar'?0:1)\n");
    assert.equal(ok.status, 0, ok.out);
    assert.match(ok.out, /1\/1 commands passed/);
    const bad = run("FOO=bar -e process.exit(3)\n");
    assert.equal(bad.status, 3);
    assert.match(bad.out, /FAILED: 1\/1: FOO=bar -e process\.exit\(3\) \(exit 3\)/);
  });
});
