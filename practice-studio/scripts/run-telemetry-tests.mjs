// Runs every line of the list file (default tests/telemetry-tests.txt) as `tsx <args>`, in order,
// stopping at the first failure. Optional argv[2] = another list file (used by tests/telemetryRunner.test.ts).
// Line format: [ENV=VALUE ...] <tsx args>. Env values take no quotes. Blank lines and `#` comments are skipped.
// tsx is started as `node <tsx cli>` without a shell, so it behaves the same on every platform.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const listFile = process.argv[2] ? path.resolve(process.argv[2]) : path.join(root, "tests", "telemetry-tests.txt");
const tsxCli = createRequire(import.meta.url).resolve("tsx/cli");

const fail = (message, code = 1) => {
  console.error(`\ntest:telemetry FAILED: ${message}`);
  process.exit(code);
};

const lines = fs
  .readFileSync(listFile, "utf8")
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter((l) => l && !l.startsWith("#"));
if (lines.length === 0) fail(`no test commands found in ${path.relative(root, listFile) || listFile}`);

let n = 0;
for (const line of lines) {
  const env = { ...process.env };
  const args = [];
  for (const tok of line.split(/\s+/)) {
    const m = args.length === 0 && /^([A-Z_][A-Z0-9_]*)=(.*)$/.exec(tok);
    if (!m) {
      args.push(tok);
      continue;
    }
    if (/['"]/.test(m[2])) fail(`line ${n + 1}: env value must not be quoted: ${tok}`);
    env[m[1]] = m[2];
  }
  if (args.length === 0) fail(`line ${n + 1}: no tsx arguments after the env assignments: ${line}`);
  n += 1;
  console.log(`\n[telemetry ${n}/${lines.length}] ${line}`);
  const r = spawnSync(process.execPath, [tsxCli, ...args], { cwd: root, env, stdio: "inherit" });
  if (r.status !== 0) {
    const why = r.error ? `spawn error: ${r.error.message}` : `exit ${r.status ?? r.signal}`;
    fail(`${n}/${lines.length}: ${line} (${why})`, r.status || 1);
  }
}
console.log(`\ntest:telemetry: ${n}/${lines.length} commands passed`);
