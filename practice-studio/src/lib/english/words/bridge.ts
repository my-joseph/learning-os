import "server-only";
import { spawn } from "child_process";
import path from "path";
import { getPythonBin, getWorkspaceRoot } from "@/lib/paths";
import { appendBoundedOutput, buildPrgPythonEnv, killProcessTree } from "@/lib/runnerEnv";

/**
 * Calls `python -m english_engine.word_session` once per request: one JSON object on stdin, one on stdout.
 * The engine owns the vocabulary snapshot, the answer keys and the text-free records under progress/_english/.
 * Nothing from stdin, stdout or stderr is ever logged here: they can carry the learner's words.
 */
export const WORD_BRIDGE_TIMEOUT_MS = 15_000;
const MAX_BRIDGE_OUTPUT_BYTES = 512 * 1024;

export type BridgeRequest = { cmd: string } & Record<string, unknown>;
export type BridgeResult = { ok: true; data: Record<string, unknown> } | { ok: false; code: string };

export function localToday(now: Date = new Date()): string {
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

export function runWordBridge(request: BridgeRequest): Promise<BridgeResult> {
  return runBridge("english_engine.word_session", request);
}

export function runSentenceBridge(request: BridgeRequest): Promise<BridgeResult> {
  return runBridge("english_engine.sentence_session", request);
}

/** Reading and writing practice: `english_engine.unified_session`. It rejects a `today` key, so the server clock decides the date. */
export function runPracticeBridge(request: BridgeRequest): Promise<BridgeResult> {
  return runBridge("english_engine.unified_session", request);
}

function runBridge(module: "english_engine.word_session" | "english_engine.sentence_session" | "english_engine.unified_session", request: BridgeRequest): Promise<BridgeResult> {
  const rootDir = getWorkspaceRoot();
  const pythonPath = [rootDir, path.join(rootDir, "practice-studio")].join(path.delimiter);
  return new Promise<BridgeResult>((resolve) => {
    let settled = false;
    const finish = (result: BridgeResult) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const proc = spawn(getPythonBin(rootDir), ["-m", module], {
      cwd: rootDir,
      detached: process.platform !== "win32",
      stdio: ["pipe", "pipe", "ignore"],
      env: buildPrgPythonEnv(rootDir, pythonPath, { includeWorkspaceHints: true }),
    });
    const timer = setTimeout(() => {
      killProcessTree(proc);
      finish({ ok: false, code: "timeout" });
    }, WORD_BRIDGE_TIMEOUT_MS);
    let stdout = "";
    proc.stdout.setEncoding("utf8");
    proc.stdout.on("data", (chunk: string) => {
      const next = appendBoundedOutput(stdout, chunk, MAX_BRIDGE_OUTPUT_BYTES);
      stdout = next.value;
      if (next.exceeded) {
        killProcessTree(proc);
        finish({ ok: false, code: "output_too_large" });
      }
    });
    proc.on("error", () => finish({ ok: false, code: "unavailable" }));
    proc.on("close", () => {
      try {
        const parsed: unknown = JSON.parse(stdout.trim());
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("shape");
        const data = parsed as Record<string, unknown>;
        if (typeof data.error === "string") finish({ ok: false, code: data.error });
        else finish({ ok: true, data });
      } catch {
        finish({ ok: false, code: "internal" });
      }
    });
    proc.stdin.on("error", () => undefined);
    proc.stdin.end(JSON.stringify(request));
  });
}

export const BRIDGE_STATUS: Record<string, number> = {
  bad_request: 400,
  empty_answer: 400,
  unknown_word: 404,
  no_hint: 404,
  stale_item: 409,
  unknown_unit: 404,
  unknown_session: 404,
  session_expired: 409,
  channel_unavailable: 409,
  channel_not_ready: 409,
  nothing_to_review: 409,
  corrupt_store: 500,
  cap: 409,
  retry_not_allowed: 409,
  not_target: 409,
  clock_backwards: 409,
  time_box: 409,
  timeout: 504,
  unavailable: 503,
};

export function bridgeErrorStatus(code: string): number {
  return BRIDGE_STATUS[code] ?? 500;
}
