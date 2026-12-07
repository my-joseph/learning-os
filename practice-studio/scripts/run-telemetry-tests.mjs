// Runs every line of tests/telemetry-tests.txt as `tsx <args>`, in order, stopping at the first failure.
// Line format: [ENV=VALUE ...] <tsx args>. Blank lines and `#` comments are skipped.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const lines = fs
  .readFileSync(path.join(root, "tests", "telemetry-tests.txt"), "utf8")
  .split(/\r?\n/)
  .map((l) => l.trim())
  .filter((l) => l && !l.startsWith("#"));

const tsx = path.join(root, "node_modules", ".bin", process.platform === "win32" ? "tsx.cmd" : "tsx");
let n = 0;
for (const line of lines) {
  const env = { ...process.env };
  const args = [];
  for (const tok of line.split(/\s+/)) {
    const m = args.length === 0 && /^([A-Z_][A-Z0-9_]*)=(.*)$/.exec(tok);
    if (m) env[m[1]] = m[2];
    else args.push(tok);
  }
  n += 1;
  console.log(`\n[telemetry ${n}/${lines.length}] tsx ${args.join(" ")}`);
  const r = spawnSync(tsx, args, { cwd: root, env, stdio: "inherit", shell: process.platform === "win32" });
  if (r.status !== 0) {
    console.error(`\ntest:telemetry FAILED at ${n}/${lines.length}: tsx ${args.join(" ")} (exit ${r.status ?? r.signal})`);
    process.exit(r.status || 1);
  }
}
console.log(`\ntest:telemetry: ${n}/${lines.length} commands passed`);
