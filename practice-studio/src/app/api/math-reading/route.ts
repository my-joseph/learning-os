import { spawn } from "node:child_process";
import { readLocalJson } from "@/lib/english/localJson";
import {
  isMathReadingStatus,
  MAX_ENGLISH_READING_LENGTH,
  MAX_MATH_READING_INPUT_LENGTH,
  type MathReadingStatus,
} from "@/lib/mathReading";
import { getPythonBin, getWorkspaceRoot } from "@/lib/paths";
import { appendBoundedOutput, buildPrgPythonEnv, killProcessTree } from "@/lib/runnerEnv";

export const runtime = "nodejs";

const MAX_BODY_BYTES = 8 * 1024;
const MAX_REPLY_BYTES = 1024;
const TIMEOUT_MS = 4_000;
type ReadingResult = { status: MathReadingStatus } | { error: "timeout" | "unavailable" };

function runReadingCheck(mathInput: string, reading: string): Promise<ReadingResult> {
  const rootDir = getWorkspaceRoot();
  return new Promise((resolve) => {
    const proc = spawn(getPythonBin(rootDir), ["-m", "math_engine.answer_reading"], {
      cwd: rootDir,
      detached: process.platform !== "win32",
      stdio: ["pipe", "pipe", "ignore"],
      env: { ...buildPrgPythonEnv(rootDir, rootDir), PYTHONDONTWRITEBYTECODE: "1" },
    });
    let settled = false;
    const finish = (result: ReadingResult) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(result);
    };
    const timer = setTimeout(() => {
      finish({ error: "timeout" });
      killProcessTree(proc);
    }, TIMEOUT_MS);

    let stdout = "";
    proc.stdout.setEncoding("utf8");
    proc.stdout.on("data", (chunk: string) => {
      if (settled) return;
      const next = appendBoundedOutput(stdout, chunk, MAX_REPLY_BYTES);
      stdout = next.value;
      if (next.exceeded) {
        finish({ error: "unavailable" });
        killProcessTree(proc);
      }
    });
    proc.once("error", () => finish({ error: "unavailable" }));
    proc.once("close", (code) => {
      if (code === 0) {
        try {
          const status: unknown = JSON.parse(stdout)?.status;
          if (isMathReadingStatus(status)) {
            finish({ status });
            return;
          }
        } catch {
          // Treat malformed child output as unavailable without logging it.
        }
      }
      finish({ error: "unavailable" });
    });
    proc.stdin.on("error", () => undefined);
    proc.stdin.end(JSON.stringify({ math_input: mathInput, english_reading: reading }));
  });
}

function json(body: unknown, status = 200): Response {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
}

export async function POST(request: Request): Promise<Response> {
  const body = await readLocalJson(request, MAX_BODY_BYTES);
  if (!body || Object.keys(body).length !== 2) return json({ error: "bad_request" }, 400);
  const { mathInput, reading } = body;
  if (
    typeof mathInput !== "string" || mathInput.length > MAX_MATH_READING_INPUT_LENGTH || !mathInput.trim() ||
    typeof reading !== "string" || reading.length > MAX_ENGLISH_READING_LENGTH || !reading.trim()
  ) {
    return json({ error: "bad_request" }, 400);
  }

  try {
    const result = await runReadingCheck(mathInput.trim(), reading.trim());
    if ("status" in result) return json(result);
    if (result.error === "timeout") return json({ error: "unavailable" }, 504);
  } catch {
    // Keep process failures and learner text out of the response and logs.
  }
  return json({ error: "unavailable" }, 503);
}
