import { NextRequest, NextResponse } from "next/server";
import { spawn } from "child_process";
import path from "path";
import {
  getPythonBin,
  getWorkspaceRoot,
  isSafeId,
  loadProblemFromDisk,
} from "@/lib/paths";
import { readProgress, recordVariantAttempt, resolveVariantToken } from "@/lib/progress";
import { openedSimilarTokens, similarUnlock } from "@/lib/similarTabs";
import { loadServedVariant } from "@/lib/variants";
import { isSubstantiveVerdict } from "@/lib/reviewGuard";
import { currentPracticeCycle, practiceDuration, recordOriginalCheck } from "@/lib/practiceEvidence";
import type { CheckResult, DrillDocument, Problem, ProblemState } from "@/types/drill";

const TIMEOUT_MS = 5000;

function extractVariantMatchedTrap(
  variant: Record<string, unknown>,
  userInput: string,
  result: { verdict?: string; trapMatched?: boolean }
): string | undefined {
  if (result.verdict !== "incorrect" && result.verdict !== "partial") return undefined;
  const spec = variant.answerSpec as Record<string, unknown> | undefined;
  if (spec?.type === "choice" && Array.isArray(spec.options)) {
    const trimmed = userInput.trim();
    const chosen = (spec.options as Array<Record<string, unknown>>).find(
      (o) => o && String(o.id ?? "").trim() === trimmed
    );
    const choiceTrap =
      (typeof chosen?.trapTag === "string" && chosen.trapTag) ||
      (typeof chosen?.tag === "string" && chosen.tag) ||
      "";
    if (choiceTrap) return choiceTrap;
  }
  if (result.trapMatched && typeof variant.commonTrapTag === "string" && variant.commonTrapTag) {
    return variant.commonTrapTag;
  }
  return undefined;
}

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const variantToken =
      typeof body.variantToken === "string" ? body.variantToken.trim() : "";
    const rawVariantId =
      typeof body.variantId === "string" ? body.variantId.trim() : "";
    const drillId = body.drillId || body.drill;
    const problemId = body.problemId || body.qid || body.q;
    const userInput = typeof body.input === "string" ? body.input : "";
    const durationMs =
      typeof body.durationMs === "number" && Number.isFinite(body.durationMs)
        ? body.durationMs
        : undefined;

    if (rawVariantId) {
      return NextResponse.json(
        {
          verdict: "invalid input",
          message: "Use opaque variantToken instead of variantId",
          components: [],
          diagnostics: [],
        },
        { status: 400 }
      );
    }

    let engineModule = "math_engine.answer_check";
    let enginePayload: Record<string, unknown>;
    let original: {
      doc: DrillDocument;
      problem: Problem;
      cycle: string | null;
    } | null = null;
    let variantMeta: {
      generation: number;
      variantToken: string;
      variant: Record<string, unknown>;
      unitCode: string;
      drillId: string;
      qid: string;
      cycle: string | null;
    } | null = null;

    if (variantToken) {
      if (
        !isSafeId(variantToken) ||
        !isSafeId(drillId) ||
        !isSafeId(problemId)
      ) {
        return NextResponse.json(
          {
            verdict: "invalid input",
            message: "Missing or invalid drillId, qid, or variantToken",
            components: [],
            diagnostics: [],
          },
          { status: 400 }
        );
      }

      const progress = readProgress(drillId);
      const probState = (progress?.problems?.[problemId] as ProblemState | undefined) ?? null;
      if (!similarUnlock(probState)) {
        return NextResponse.json(
          {
            verdict: "invalid input",
            message: "Similar questions unlock after an attempt on the original question.",
            components: [],
            diagnostics: [],
          },
          { status: 403 }
        );
      }

      const resolved = resolveVariantToken(drillId, problemId, variantToken);
      if (!resolved || !resolved.record.variantId) {
        return NextResponse.json(
          {
            verdict: "invalid input",
            message: "Variant not found",
            components: [],
            diagnostics: [],
          },
          { status: 404 }
        );
      }

      if (!openedSimilarTokens(resolved.state).includes(variantToken)) {
        return NextResponse.json(
          {
            verdict: "invalid input",
            message: "Invalid similar question token for this problem.",
            components: [],
            diagnostics: [],
          },
          { status: 403 }
        );
      }

      const generation = resolved.record.generation ?? 0;
      if (typeof body.generation !== "number" || body.generation !== generation) {
        return NextResponse.json({ error: "The similar question was reset" }, { status: 409 });
      }
      const loadedVariant = loadServedVariant(drillId, problemId, resolved.record.variantId);
      if (!loadedVariant) {
        return NextResponse.json(
          {
            verdict: "invalid input",
            message: "Variant not found",
            components: [],
            diagnostics: [],
          },
          { status: 404 }
        );
      }

      const { variant } = loadedVariant;
      const verify = variant.verify as Record<string, unknown> | undefined;
      enginePayload = {
        answerSpec: variant.answerSpec ?? {},
        trapValue: variant.trapValue ?? verify?.trapValue,
        input: userInput,
      };
      variantMeta = {
        generation,
        variantToken,
        variant: loadedVariant.variant,
        unitCode: loadedVariant.unitCode,
        drillId,
        qid: problemId,
        cycle: resolved.state.cycleStartedAt ?? null,
      };
    } else {
      if (!drillId || !problemId || !isSafeId(drillId) || !isSafeId(problemId)) {
        return NextResponse.json(
          {
            verdict: "invalid input",
            message: "Missing or invalid drillId or problemId",
            components: [],
            diagnostics: [],
          },
          { status: 400 }
        );
      }

      const loaded = loadProblemFromDisk(drillId, problemId);
      if (!loaded) {
        return NextResponse.json(
          {
            verdict: "invalid input",
            message: "Drill or problem not found",
            components: [],
            diagnostics: [],
          },
          { status: 404 }
        );
      }

      const { doc, problem } = loaded;
      original = {
        doc: doc as unknown as DrillDocument,
        problem: problem as unknown as Problem,
        cycle: currentPracticeCycle(drillId, problemId),
      };
      if (body.cycleStartedAt !== undefined && body.cycleStartedAt !== original.cycle) {
        return NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 });
      }
      // Server copy wins: ignore any answerSpec or trapValue sent by the client.
      const answerSpec = (problem.answerSpec || {}) as Record<string, unknown>;
      const subject =
        doc.subject === "PRG" || String(doc.unitCode || "").startsWith("PRG-")
          ? "PRG"
          : "MATH";

      enginePayload = {
        subject,
        answerSpec,
        trapValue: problem.trapValue,
        input: userInput,
      };

      const isPrg =
        subject === "PRG" ||
        ["code_output", "predict_output", "line_number", "find_bug"].includes(
          String(answerSpec.type || "")
        );
      engineModule = isPrg
        ? "code_engine.answer_check"
        : "math_engine.answer_check";
    }

    const rootDir = getWorkspaceRoot();
    const pythonBin = getPythonBin(rootDir);

    const pythonPath = [
      rootDir,
      path.resolve(rootDir, ".."),
      path.join(rootDir, "practice-studio"),
      process.cwd(),
    ].join(path.delimiter);

    const spawnEnv: NodeJS.ProcessEnv = {
      ...process.env,
      PYTHONPATH: pythonPath,
    };

    return new Promise<NextResponse>((resolve) => {
      let isSettled = false;

      const proc = spawn(pythonBin, ["-m", engineModule], {
        cwd: rootDir,
        env: spawnEnv,
      });

      const timer = setTimeout(() => {
        if (!isSettled) {
          isSettled = true;
          try {
            proc.kill("SIGKILL");
          } catch {
            // Process might have already closed
          }
          resolve(
            NextResponse.json(
              {
                verdict: "invalid input",
                message: "The input is too complex and evaluation timed out (Evaluation timed out after 5s)",
                components: [],
                diagnostics: [],
              },
              { status: variantMeta ? 504 : 200 }
            )
          );
        }
      }, TIMEOUT_MS);

      let stdout = "";

      proc.stdout.on("data", (data) => {
        stdout += data.toString();
      });

      proc.stderr.resume();

      proc.on("error", (err) => {
        clearTimeout(timer);
        if (isSettled) return;
        isSettled = true;
        console.error("[check-answer] spawn error", {
          name: err instanceof Error ? err.name : "Error",
          code: (err as NodeJS.ErrnoException)?.code,
        });
        resolve(
          NextResponse.json(
            {
              verdict: "invalid input",
              message: "Could not evaluate the answer. Please try again.",
              components: [],
              diagnostics: [],
            },
            { status: variantMeta ? 500 : 200 }
          )
        );
      });

      proc.on("close", (code) => {
        clearTimeout(timer);
        if (isSettled) return;
        isSettled = true;

        if (code !== 0) {
          console.error("[check-answer] engine failed", { code });
          resolve(
            NextResponse.json(
              {
                verdict: "invalid input",
                message: "Could not evaluate the answer. Please try again.",
                components: [],
                diagnostics: [],
              },
              { status: variantMeta ? 500 : 200 }
            )
          );
          return;
        }

        try {
          const result = JSON.parse(stdout) as CheckResult;
          if (original) {
            if (currentPracticeCycle(drillId, problemId) !== original.cycle) {
              resolve(NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 }));
              return;
            }
            const event = recordOriginalCheck(
              original.doc, original.problem, original.cycle, userInput, result,
              practiceDuration(durationMs)
            );
            if (!event.eventId && userInput.trim() && isSubstantiveVerdict(result.verdict)) {
              resolve(NextResponse.json({ error: "This problem is already complete" }, { status: 409 }));
              return;
            }
            resolve(NextResponse.json({ ...result, ...event }));
            return;
          }
          if (variantMeta && userInput.trim()) {
            if (currentPracticeCycle(variantMeta.drillId, variantMeta.qid) !== variantMeta.cycle) {
              resolve(NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 }));
              return;
            }
            try {
              const diagCodes = Array.isArray(result.diagnostics)
                ? result.diagnostics
                    .map((d) => (typeof d?.code === "string" ? d.code : ""))
                    .filter(Boolean)
                : [];
              const matchedTrap = extractVariantMatchedTrap(
                variantMeta.variant,
                userInput,
                result
              );
              // Persist variant attempt with kind: "variant" under opaque token.
              // Review schedule is NEVER modified by variant attempts.
              const recorded = recordVariantAttempt(
                variantMeta.drillId,
                variantMeta.unitCode,
                variantMeta.qid,
                variantMeta.variantToken,
                {
                  input: userInput.trim(),
                  ts: new Date().toISOString(),
                  verdict: String(result.verdict || "invalid input"),
                  kind: "variant",
                  ...(diagCodes.length > 0 ? { diagnosticCodes: diagCodes } : {}),
                  ...(matchedTrap ? { matchedTrap } : {}),
                },
                durationMs,
                { expectedGeneration: variantMeta.generation }
              );
              if (!recorded) {
                resolve(NextResponse.json({ error: "The similar question was reset" }, { status: 409 }));
                return;
              }
            } catch {
              resolve(NextResponse.json({ error: "Couldn't save the similar attempt" }, { status: 500 }));
              return;
            }
          }
          resolve(NextResponse.json(result));
        } catch (e: unknown) {
          console.error("[check-answer] parse failed", {
            name: e instanceof Error ? e.name : "Error",
          });
          resolve(
            NextResponse.json(
              {
                verdict: "invalid input",
                message: "Could not evaluate the answer. Please try again.",
                components: [],
                diagnostics: [],
              },
              { status: variantMeta ? 500 : 200 }
            )
          );
        }
      });

      proc.stdin.on("error", (err: NodeJS.ErrnoException) => {
        if (err.code === "EPIPE" || err.code === "ERR_STREAM_DESTROYED") return;
        console.error("[check-answer] stdin error", { name: err.name, code: err.code });
      });
      proc.stdin.write(JSON.stringify(enginePayload));
      proc.stdin.end();
    });
  } catch (err: unknown) {
    console.error("[check-answer] unexpected error", {
      name: err instanceof Error ? err.name : "Error",
      code: err && typeof err === "object" ? (err as NodeJS.ErrnoException).code : undefined,
    });
    return NextResponse.json(
      {
        verdict: "invalid input",
        message: "Internal server error",
        components: [],
        diagnostics: [],
      },
      { status: 500 }
    );
  }
}
