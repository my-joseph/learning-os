import "server-only";
import { spawn, type SpawnOptionsWithStdioTuple } from "node:child_process";
import path from "node:path";
import { getPythonBin, getWorkspaceRoot } from "@/lib/paths";
import { appendBoundedOutput, buildPrgPythonEnv, killProcessTree } from "@/lib/runnerEnv";

export const VOCAB_BRIDGE_STATUS = {
  bad_request: 400,
  empty_word: 400,
  invalid_pos: 400,
  invalid_source: 400,
  invalid_status: 400,
  duplicate_word: 409,
  notion_rejected: 502,
  missing_notion_token: 503,
  notion_unavailable: 503,
  local_unavailable: 503,
  corrupt_bank: 503,
  unavailable: 503,
  local_save_failed: 500,
  timeout: 504,
} as const;

type ErrorCode = keyof typeof VOCAB_BRIDGE_STATUS;
type VocabResult =
  | { ok: true; notionSynced: boolean; localSynced: boolean; playableInMyWords: boolean }
  | { ok: false; error: Exclude<ErrorCode, "local_save_failed"> }
  | { ok: false; error: "local_save_failed"; notionSynced: boolean; localSynced: false };

const unavailable = { ok: false, error: "unavailable" } as const;

function parseResult(stdout: string): VocabResult {
  try {
    const data = JSON.parse(stdout);
    if (data?.ok === true && typeof data.notionSynced === "boolean" &&
      typeof data.localSynced === "boolean" && typeof data.playableInMyWords === "boolean") {
      const { notionSynced, localSynced, playableInMyWords } = data;
      return { ok: true, notionSynced, localSynced, playableInMyWords };
    }
    if (data?.error === "local_save_failed") {
      return { ok: false, error: data.error, notionSynced: data.notionSynced === true, localSynced: false };
    }
    const error = data?.error;
    if (typeof error === "string" && Object.hasOwn(VOCAB_BRIDGE_STATUS, error)) {
      return { ok: false, error: error as Exclude<ErrorCode, "local_save_failed"> };
    }
  } catch {
    // Child output is private even if it is not valid JSON.
  }
  return unavailable;
}

const spawnVocab = (command: string, args: string[], options: SpawnOptionsWithStdioTuple<"pipe", "pipe", "ignore">) =>
  spawn(command, args, options);

export async function runVocabAdd(payload: Record<string, unknown>, runner = spawnVocab): Promise<VocabResult> {
  try {
    const rootDir = getWorkspaceRoot();
    const pythonPath = [rootDir, path.join(rootDir, "practice-studio")].join(path.delimiter);
    const env = buildPrgPythonEnv(rootDir, pythonPath, { includeWorkspaceHints: true });
    for (const key of ["NOTION_DRY_RUN", "LEARNINGOS_VOCAB_DB"]) {
      if (process.env[key]) env[key] = process.env[key];
    }
    return await new Promise<VocabResult>((resolve) => {
      const proc = runner(getPythonBin(rootDir), ["-m", "english_engine.vocab_bank", "add", "--stdin-json"], {
        cwd: rootDir,
        detached: process.platform !== "win32",
        stdio: ["pipe", "pipe", "ignore"],
        env,
      });
      const finish = (result: VocabResult) => {
        clearTimeout(timer);
        resolve(result);
      };
      const timer = setTimeout(() => {
        killProcessTree(proc);
        finish({ ok: false, error: "timeout" });
      }, 30_000);

      let stdout = "";
      proc.stdout.on("data", (chunk: Buffer) => {
        const next = appendBoundedOutput(stdout, chunk, 8 * 1024);
        stdout = next.value;
        if (next.exceeded) {
          finish(unavailable);
          killProcessTree(proc);
        }
      });
      proc.on("error", () => finish(unavailable));
      proc.on("close", () => finish(parseResult(stdout)));
      proc.stdin.on("error", () => undefined);
      proc.stdin.end(JSON.stringify(payload));
    });
  } catch {
    return unavailable;
  }
}
