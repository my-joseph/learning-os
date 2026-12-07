import { NextRequest, NextResponse } from "next/server";
import { spawn } from "child_process";
import path from "path";
import {
  getDrillsDataDir,
  getPythonBin,
  getWorkspaceRoot,
  isSafeId,
} from "@/lib/paths";

export const dynamic = "force-dynamic";

const WEAK_SPOTS_TIMEOUT_MS = 15_000;

export async function GET(req: NextRequest) {
  try {
    const { searchParams } = new URL(req.url);
    const rawScope = searchParams.get("scope");
    const scope = rawScope ? rawScope.trim() : "";

    if (scope && !isSafeId(scope)) {
      return NextResponse.json({ error: "Invalid scope" }, { status: 400 });
    }

    const rootDir = getWorkspaceRoot();
    const pythonBin = getPythonBin(rootDir);
    const pythonPath = [
      rootDir,
      path.resolve(rootDir, ".."),
      path.join(rootDir, "practice-studio"),
      process.cwd(),
    ].join(path.delimiter);

    const args = ["-m", "scripts.weak_spots", ...(scope ? [scope] : []), "--json"];

    return new Promise<NextResponse>((resolve) => {
      const proc = spawn(pythonBin, args, {
        cwd: rootDir,
        env: {
          ...process.env,
          PYTHONPATH: pythonPath,
          DRILLS_DATA_DIR: getDrillsDataDir(),
        },
      });

      let stdout = "";
      let timedOut = false;

      const timer = setTimeout(() => {
        timedOut = true;
        proc.kill("SIGKILL");
        resolve(NextResponse.json({ error: "Weak-spots lookup timed out" }, { status: 504 }));
      }, WEAK_SPOTS_TIMEOUT_MS);

      proc.stdout.on("data", (chunk) => {
        stdout += chunk.toString();
      });

      proc.stderr.resume();

      proc.on("close", (code) => {
        clearTimeout(timer);
        if (timedOut) return;

        if (code !== 0) {
          console.error("[weak-spots] script failed", { code });
          resolve(
            NextResponse.json(
              { error: "Could not load weak spots" },
              { status: 500 }
            )
          );
          return;
        }

        try {
          const parsed = JSON.parse(stdout.trim());
          resolve(NextResponse.json(parsed));
        } catch (err: unknown) {
          console.error("[weak-spots] parse failed", {
            name: err instanceof Error ? err.name : "Error",
          });
          resolve(
            NextResponse.json(
              { error: "Could not load weak spots" },
              { status: 500 }
            )
          );
        }
      });
    });
  } catch (err: unknown) {
    console.error("[weak-spots] unexpected error", {
      name: err instanceof Error ? err.name : "Error",
      code: err && typeof err === "object" ? (err as NodeJS.ErrnoException).code : undefined,
    });
    return NextResponse.json({ error: "Could not load weak spots" }, { status: 500 });
  }
}
