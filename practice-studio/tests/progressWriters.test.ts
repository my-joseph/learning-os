import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { getPythonBin } from "../src/lib/paths";

const drillId = "DRL-MTH-X-WRITERS";
const repoRoot = path.resolve(__dirname, "..", "..");
const python = process.env.PYTHON || getPythonBin(repoRoot);
const studioWriter = `
const fs = require('fs');
const { writeProgress } = require('./src/lib/progress');
const rename = fs.renameSync;
let reported = false;
fs.renameSync = (src, dst) => {
  try {
    return rename(src, dst);
  } catch (error) {
    if (!reported && dst.endsWith('.json.lock') && ['EEXIST', 'ENOTEMPTY'].includes(error.code)) {
      reported = true;
      console.log('waiting');
    }
    throw error;
  }
};
writeProgress({ drillId: '${drillId}', problems: [{ id: 'Q02', state: { mistakeNote: 'Studio' } }] });
console.log('committed');
`;

test("Studio waits for a Python progress writer and preserves both updates", { timeout: 15_000 }, async () => {
  const progressDir = fs.mkdtempSync(path.join(os.tmpdir(), "progress-writers-"));
  const env = { ...process.env, PROGRESS_DIR: progressDir };
  const writer = spawn(python, ["-c", `
import os, sys
from progress_store import save_progress
replace = os.replace
def pause_at_replace(src, dst):
    print('at replace', flush=True)
    if sys.stdin.readline().strip() != 'commit':
        raise RuntimeError('Test did not release writer')
    replace(src, dst)
os.replace = pause_at_replace
save_progress({'drillId': '${drillId}', 'problems': [{'id': 'Q01', 'state': {'mistakeNote': 'Python'}}]})
`], { cwd: repoRoot, env, timeout: 10_000, stdio: ["pipe", "pipe", "inherit"] });
  const pythonDone = once(writer, "close");
  const pythonLines = createInterface({ input: writer.stdout })[Symbol.asyncIterator]();
  try {
    assert.equal((await pythonLines.next()).value, "at replace");
    const studio = spawn(process.execPath, ["--import", "tsx", "-e", studioWriter], {
      env, timeout: 10_000, stdio: ["ignore", "pipe", "inherit"],
    });
    const studioDone = once(studio, "close");
    const studioLines = createInterface({ input: studio.stdout })[Symbol.asyncIterator]();
    try {
      const firstMessage = (await studioLines.next()).value;
      writer.stdin.end("commit\n");
      assert.equal((await pythonDone)[0], 0);
      assert.equal((await studioDone)[0], 0);
      const saved = JSON.parse(fs.readFileSync(path.join(progressDir, `${drillId}.json`), "utf8"));
      assert.deepEqual(saved.problems, {
        Q01: { mistakeNote: "Python" },
        Q02: { mistakeNote: "Studio" },
      });
      assert.equal(firstMessage, "waiting");
    } finally {
      studio.kill();
      await studioDone;
    }
  } finally {
    writer.kill();
    await pythonDone;
    fs.rmSync(progressDir, { recursive: true, force: true });
  }
});

test("Studio reclaims a lock left by a dead PID and bounds its wait on a live lock", () => {
  const progressDir = fs.mkdtempSync(path.join(os.tmpdir(), "progress-lock-"));
  const env = { ...process.env, PROGRESS_DIR: progressDir };
  const lock = path.join(progressDir, `${drillId}.json.lock`);
  const write = () => spawnSync(process.execPath, ["--import", "tsx", "-e", studioWriter], {
    env, timeout: 5_000, encoding: "utf8",
  });
  try {
    const dead = spawnSync(process.execPath, ["-e", "console.log(process.pid)"], { encoding: "utf8", timeout: 5_000 });
    assert.equal(dead.status, 0);
    fs.mkdirSync(path.join(lock, `${Date.now()}-${dead.stdout.trim()}-test-owner`), { recursive: true });
    const recovered = write();
    assert.equal(recovered.status, 0, recovered.stderr);
    assert.equal(fs.existsSync(lock), false);

    fs.mkdirSync(path.join(lock, `${Date.now()}-${process.pid}-test-owner`), { recursive: true });
    const contended = write();
    assert.equal(contended.status, 1, contended.stderr);
    assert.match(contended.stderr, /Timed out waiting for progress lock.*DRL-MTH-X-WRITERS/);
    assert.equal(fs.existsSync(lock), true);
  } finally {
    fs.rmSync(progressDir, { recursive: true, force: true });
  }
});
