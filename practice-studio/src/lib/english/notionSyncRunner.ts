import "server-only";
import { spawn } from "child_process";
import path from "path";
import { getPythonBin, getWorkspaceRoot } from "@/lib/paths";
import { appendBoundedOutput, buildPrgPythonEnv, killProcessTree } from "@/lib/runnerEnv";

export const ENGLISH_NOTION_SYNC_TIMEOUT_MS = 45_000;
const MAX_OUTPUT_BYTES = 64 * 1024;
const ERROR_CODES = new Set(["corrupt_store", "missing_token", "schema_mismatch", "bad_request", "sync_failed"]);

export type EnglishNotionSyncResult =
  | { kind: "summary"; totalCount: number; createdCount: number; updatedCount: number; skippedCount: number; failedCount: number; dryRun: boolean }
  | { kind: "error"; error: string }
  | { kind: "timeout" }
  | { kind: "unavailable" };

export interface EnglishNotionSyncSpawnArgs {
  pythonBin: string; args: string[]; cwd: string; env: NodeJS.ProcessEnv; timeoutMs: number;
}
export type EnglishNotionSyncSpawner = (args: EnglishNotionSyncSpawnArgs) => Promise<{ code: number | null; stdout: string; timedOut?: boolean }>;

function parseOutput(stdout: string, code: number | null): EnglishNotionSyncResult {
  const lines = stdout.trim().split(/\r?\n/).reverse();
  for (const line of lines) {
    try {
      const value = JSON.parse(line) as Record<string, unknown>;
      if (typeof value.error === "string" && ERROR_CODES.has(value.error)) return { kind: "error", error: value.error };
      const fields = ["totalCount", "createdCount", "updatedCount", "skippedCount", "failedCount"];
      if (fields.every((key) => Number.isInteger(value[key]) && Number(value[key]) >= 0) && typeof value.dryRun === "boolean") {
        return { kind: "summary", totalCount: Number(value.totalCount), createdCount: Number(value.createdCount), updatedCount: Number(value.updatedCount), skippedCount: Number(value.skippedCount), failedCount: Number(value.failedCount), dryRun: value.dryRun };
      }
    } catch { /* ignore non-JSON output */ }
  }
  return code === null ? { kind: "unavailable" } : { kind: "error", error: "sync_failed" };
}

export const spawnEnglishNotionSync: EnglishNotionSyncSpawner = ({ pythonBin, args, cwd, env, timeoutMs }) => new Promise((resolve) => {
  const proc = spawn(pythonBin, args, { cwd, env, detached: process.platform !== "win32", stdio: ["ignore", "pipe", "ignore"] });
  let stdout = "";
  let settled = false;
  const finish = (result: { code: number | null; stdout: string; timedOut?: boolean }) => { if (!settled) { settled = true; clearTimeout(timer); resolve(result); } };
  const timer = setTimeout(() => { killProcessTree(proc); finish({ code: null, stdout, timedOut: true }); }, timeoutMs);
  proc.stdout?.on("data", (chunk: Buffer | string) => {
    const bounded = appendBoundedOutput(stdout, chunk, MAX_OUTPUT_BYTES);
    stdout = bounded.value;
    if (bounded.exceeded) killProcessTree(proc);
  });
  proc.on("error", () => finish({ code: null, stdout }));
  proc.on("close", (code) => finish({ code, stdout }));
});

let activeSpawner: EnglishNotionSyncSpawner = spawnEnglishNotionSync;
export function setEnglishNotionSyncSpawnerForTests(spawner: EnglishNotionSyncSpawner | null): void { activeSpawner = spawner ?? spawnEnglishNotionSync; }

export async function runEnglishNotionSync(options: { unitCode: string; skillChannel: "reading" | "writing"; isDryRun: boolean; rootDir?: string; pythonPath?: string; }): Promise<EnglishNotionSyncResult> {
  const rootDir = options.rootDir ?? getWorkspaceRoot();
  const pythonPath = options.pythonPath ?? [rootDir, path.join(rootDir, "practice-studio")].join(path.delimiter);
  const env = buildPrgPythonEnv(rootDir, pythonPath, { includeWorkspaceHints: true });
  env.NOTION_DRY_RUN = options.isDryRun ? "1" : (process.env.NOTION_DRY_RUN ?? "");
  if (!options.isDryRun && typeof process.env.NOTION_TOKEN === "string" && process.env.NOTION_TOKEN.length > 0) env.NOTION_TOKEN = process.env.NOTION_TOKEN;
  const args = ["-m", "english_engine.notion_sync", "--json", "--unit", options.unitCode, "--channel", options.skillChannel];
  if (options.isDryRun) args.push("--dry-run");
  const result = await activeSpawner({ pythonBin: getPythonBin(rootDir), args, cwd: rootDir, env, timeoutMs: ENGLISH_NOTION_SYNC_TIMEOUT_MS });
  if (result.timedOut) return { kind: "timeout" };
  return parseOutput(result.stdout, result.code);
}
