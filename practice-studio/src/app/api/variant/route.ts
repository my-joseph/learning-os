import { NextRequest, NextResponse } from "next/server";
import { isSafeId, loadProblemFromDisk } from "@/lib/paths";
import {
  addVariantDuration,
  markVariantServed,
  readProgress,
  recordVariantAttempt,
  registerServedVariant,
  resolveVariantToken,
  updateVariantSession,
} from "@/lib/progress";
import {
  canRevealVariantSteps,
  extractRevealedPart,
  formatWorkedExampleVariant,
  redactVariantForTry,
} from "@/lib/redact";
import { isSubstantiveVerdict } from "@/lib/reviewGuard";
import { scoreVariant } from "@/lib/scoring";
import {
  countCycleOriginalWrongAttempts,
  cycleAttempts,
  deriveTabStatuses,
  openedSimilarTokens,
  isInCycle,
  similarUnlock,
} from "@/lib/similarTabs";
import { hasCheckpointHint } from "@/lib/studioRules";
import {
  collectSeenVariantIds,
  collectTryReservedVariantIds,
  findServedVariant,
  findVariantsForProblem,
  loadServedVariant,
  pickExampleVariant,
  pickNextVariantForCycle,
} from "@/lib/variants";
import { AttemptRecord, Problem, ProblemState, VariantSessionRecord } from "@/types/drill";

export const dynamic = "force-dynamic";

function resolveParams(req: NextRequest) {
  const { searchParams } = new URL(req.url);
  const drillId = searchParams.get("drillId") || searchParams.get("drill");
  const qid =
    searchParams.get("qid") || searchParams.get("q") || searchParams.get("problemId");
  const mode = searchParams.get("mode");
  const token = searchParams.get("token");
  return { drillId, qid, mode, token };
}

function sanitizeVariantAttemptsForClient(attempts?: AttemptRecord[]): AttemptRecord[] {
  if (!Array.isArray(attempts)) return [];
  return attempts.map((a) => {
    const copy: AttemptRecord = { ...a };
    delete copy.matchedTrap;
    return copy;
  });
}

function openedVariantPayload(
  drillId: string,
  qid: string,
  token: string,
  slot: number,
  total: number,
  variant: Record<string, unknown>,
  state: ProblemState,
  record: VariantSessionRecord
) {
  const cycleStartedAt = state.cycleStartedAt ?? null;
  const cycleRecAttempts = cycleAttempts(record.attempts, cycleStartedAt);
  const inCurrentCycle =
    !cycleStartedAt ||
    cycleRecAttempts.length > 0 ||
    isInCycle(record.servedAt, cycleStartedAt);

  const hasCorrectInCycle = cycleRecAttempts.some((a) => a.verdict === "correct");
  const lastCycleAttempt =
    cycleRecAttempts.length > 0 ? cycleRecAttempts[cycleRecAttempts.length - 1] : null;
  const isSkippedInCycle = !hasCorrectInCycle && lastCycleAttempt?.verdict === "skipped";
  const revealed: Record<string, unknown> = {};
  if ((record.setupRevealed && inCurrentCycle) || hasCorrectInCycle || isSkippedInCycle) {
    const disp = extractRevealedPart(variant as Partial<Problem>, "display");
    if ("display" in disp && (disp.display || disp.plainText)) {
      revealed.display = disp.display;
      revealed.plainText = disp.plainText;
    }
  }
  if (
    hasCorrectInCycle ||
    isSkippedInCycle ||
    (record.stepsRevealed &&
      canRevealVariantSteps(record, cycleStartedAt))
  ) {
    const stp = extractRevealedPart(variant as Partial<Problem>, "steps");
    if ("steps" in stp) {
      revealed.steps = stp.steps;
      revealed.answerDisplay = stp.answerDisplay;
      revealed.answerPlain = stp.answerPlain;
    }
  }

  return {
    mode: "open",
    drillId,
    qid,
    token,
    slot,
    total,
    variant: redactVariantForTry(variant, token),
    session: {
      attempts: sanitizeVariantAttemptsForClient(cycleRecAttempts),
      hintsRevealed: inCurrentCycle ? record.hintsRevealed || 0 : 0,
      setupRevealed: Boolean(record.setupRevealed && inCurrentCycle),
      stepsRevealed: Boolean(
        record.stepsRevealed &&
          canRevealVariantSteps(record, cycleStartedAt)
      ),
      durationMs: inCurrentCycle ? record.durationMs || 0 : 0,
      servedAt: record.servedAt,
      generation: record.generation ?? 0,
      skipped: isSkippedInCycle,
      divergedStep:
        inCurrentCycle && typeof record.divergedStep === "number" ? record.divergedStep : null,
      selfScore:
        inCurrentCycle && typeof record.selfScore === "number" ? record.selfScore : null,
      mistakes:
        inCurrentCycle && Array.isArray(record.mistakes)
          ? record.mistakes.filter((m): m is string => typeof m === "string")
          : [],
      mistakeNote:
        inCurrentCycle && typeof record.mistakeNote === "string" ? record.mistakeNote : "",
      revisitNote:
        inCurrentCycle && typeof record.revisitNote === "string" ? record.revisitNote : "",
    },
    ...(Object.keys(revealed).length > 0 ? { revealed } : {}),
  };
}

export async function GET(req: NextRequest) {
  const { drillId, qid, mode, token } = resolveParams(req);

  if (!drillId || !qid || !isSafeId(drillId) || !isSafeId(qid)) {
    return NextResponse.json(
      { error: "Missing or invalid drillId or qid" },
      { status: 400 }
    );
  }
  if (mode !== "list" && mode !== "open" && mode !== "example") {
    return NextResponse.json(
      { error: "Invalid mode parameter; expected 'list', 'open', or 'example'" },
      { status: 400 }
    );
  }

  const loaded = loadProblemFromDisk(drillId, qid);
  if (!loaded) {
    return NextResponse.json(
      { error: "Drill or problem not found" },
      { status: 404 }
    );
  }

  const { doc, problem } = loaded;
  const progress = readProgress(drillId);
  const state = progress?.problems?.[qid] as ProblemState | undefined;
  const unitCode = typeof doc.unitCode === "string" ? doc.unitCode : undefined;
  if (mode === "list") {
    if (!similarUnlock(state)) {
      return NextResponse.json({ unlocked: false, tabs: [] });
    }
    const variants = findVariantsForProblem(doc, problem);
    const tabs = deriveTabStatuses(state);
    const tryReserved = collectTryReservedVariantIds(state);
    return NextResponse.json({
      unlocked: true,
      tabs,
      exhausted: !pickNextVariantForCycle(variants, state),
      hasWorkedExamples: variants.some((v) => !tryReserved.has(String(v.variantId))),
      exampleViewedAt:
        state?.exampleViewedAt && isInCycle(state.exampleViewedAt, state.cycleStartedAt)
          ? state.exampleViewedAt
          : null,
    });
  }

  if (mode === "open") {
    if (!token || !isSafeId(token)) {
      return NextResponse.json(
        { error: "Missing or invalid token parameter" },
        { status: 400 }
      );
    }
    if (!similarUnlock(state)) {
      return NextResponse.json(
        { error: "Similar questions unlock after an attempt on the original question." },
        { status: 403 }
      );
    }

    const slots = openedSimilarTokens(state);
    const slotIndex = slots.indexOf(token);
    if (slotIndex < 0) {
      return NextResponse.json(
        { error: "Invalid similar question token for this problem." },
        { status: 403 }
      );
    }

    const variantId = state?.variants?.[token]?.variantId;
    const variant = variantId ? findServedVariant(doc, problem, variantId) : undefined;
    if (!variant) {
      return NextResponse.json({ error: "Variant not found" }, { status: 404 });
    }

    const served = markVariantServed(drillId, unitCode, qid, token);
    if (!served.record) {
      return NextResponse.json({ error: "Variant session not found" }, { status: 404 });
    }
    return NextResponse.json(openedVariantPayload(
      drillId, qid, token, slotIndex + 1, slots.length,
      variant, served.state, served.record
    ));
  }

  const variants = findVariantsForProblem(doc, problem);
  // The example pool never includes an item reserved for Try (zero-leak): no distinct item -> exhausted.
  const tryReserved = collectTryReservedVariantIds(state);
  const examplePool = variants.filter((variant) => !tryReserved.has(String(variant.variantId)));
  const examplePoolById = new Map(examplePool.map((variant) => [variant.variantId, variant]));
  const savedExamples = Object.entries(state?.variants ?? {}).flatMap(([token, record]) => {
    const variant = record?.role === "example" ? examplePoolById.get(record.variantId) : undefined;
    return variant ? [{ token, record, variant }] : [];
  });
  const savedExample = savedExamples.find(({ record }) => isInCycle(record.servedAt, state?.cycleStartedAt));
  if (savedExample && state?.exampleViewedAt && isInCycle(state.exampleViewedAt, state.cycleStartedAt)) {
    return NextResponse.json({
      mode: "example",
      drillId,
      qid,
      token: savedExample.token,
      variant: formatWorkedExampleVariant(savedExample.variant, savedExample.token),
      exampleViewedAt: state.exampleViewedAt,
    });
  }

  const origWrongs = countCycleOriginalWrongAttempts(state);
  if (origWrongs < 2) {
    return NextResponse.json(
      {
        error: "A worked example unlocks after 2 wrong attempts.",
        wrongAttempts: origWrongs,
      },
      { status: 403 }
    );
  }

  // Reuse a previously served example only if it still belongs to this problem and is not reserved for Try.
  const picked = savedExamples[0]?.variant ?? pickExampleVariant(examplePool, collectSeenVariantIds(state));
  if (!picked) {
    return NextResponse.json(
      { error: "No worked examples available for this problem.", exhausted: true },
      { status: 404 }
    );
  }

  const pickedId = String(picked.variantId);
  const { token: exToken, state: nextState } = registerServedVariant(
    drillId,
    unitCode,
    qid,
    pickedId,
    "example"
  );

  return NextResponse.json({
    mode: "example",
    drillId,
    qid,
    token: exToken,
    variant: formatWorkedExampleVariant(picked, exToken),
    exampleViewedAt: nextState.exampleViewedAt,
  });
}

const ALLOWED_ACTIONS = new Set([
  "open-next",
  "reveal-steps",
  "skip",
  "reset",
  "duration",
  "self-score",
  "toggle-mistake",
  "diverged-step",
  "note",
]);

function clampVariantSelfScore(val: unknown): 1 | 0.5 | 0 | null {
  if (val === null) return null;
  if (typeof val !== "number" || !Number.isFinite(val)) return null;
  if (val >= 1) return 1;
  if (val > 0) return 0.5;
  return 0;
}

/** Per-note character cap; large enough that a long learner note is never silently cut. */
const MAX_NOTE_CHARS = 20_000;

export async function POST(req: NextRequest) {
  try {
    const body = (await req.json()) as Record<string, unknown>;
    const drillId = typeof body.drillId === "string" ? body.drillId.trim() : "";
    const qid = typeof body.qid === "string" ? body.qid.trim() : "";
    const variantToken =
      typeof body.variantToken === "string" ? body.variantToken.trim() : "";
    const action = typeof body.action === "string" ? body.action.trim() : "";

    if (!isSafeId(drillId) || !isSafeId(qid) || !ALLOWED_ACTIONS.has(action)) {
      return NextResponse.json(
        { ok: false, error: "Invalid drillId or variant action" },
        { status: 400 }
      );
    }
    if (action === "open-next") {
      const loaded = loadProblemFromDisk(drillId, qid);
      if (!loaded) {
        return NextResponse.json({ error: "Drill or problem not found" }, { status: 404 });
      }
      const state = readProgress(drillId)?.problems?.[qid] as ProblemState | undefined;
      if (!similarUnlock(state)) {
        return NextResponse.json(
          { error: "Similar questions unlock after an attempt on the original question." },
          { status: 403 }
        );
      }

      const { doc, problem } = loaded;
      const variants = findVariantsForProblem(doc, problem);
      const picked = pickNextVariantForCycle(variants, state);
      if (!picked) {
        const tabs = deriveTabStatuses(state);
        return NextResponse.json({ exhausted: true, tabs });
      }

      const unitCode = typeof doc.unitCode === "string" ? doc.unitCode : undefined;
      const served = registerServedVariant(drillId, unitCode, qid, String(picked.variantId), "try");
      const tabs = deriveTabStatuses(served.state);
      const tryReserved = collectTryReservedVariantIds(served.state);
      return NextResponse.json({
        ...openedVariantPayload(
          drillId, qid, served.token, tabs.length, tabs.length,
          picked, served.state, served.state.variants![served.token]
        ),
        tabs,
        exhausted: !pickNextVariantForCycle(variants, served.state),
        hasWorkedExamples: variants.some((v) => !tryReserved.has(String(v.variantId))),
      });
    }

    if (!isSafeId(variantToken)) {
      return NextResponse.json(
        { ok: false, error: "Invalid drillId, qid, or variantToken" },
        { status: 400 }
      );
    }
    const resolved = resolveVariantToken(drillId, qid, variantToken);
    if (!resolved?.record.variantId) {
      return NextResponse.json(
        { ok: false, error: "Variant session not found" },
        { status: 404 }
      );
    }
    if (
      !similarUnlock(resolved.state) ||
      !openedSimilarTokens(resolved.state).includes(variantToken)
    ) {
      return NextResponse.json(
        { ok: false, error: "Invalid or locked similar question token" },
        { status: 403 }
      );
    }

    const loadedVariant = loadServedVariant(drillId, qid, resolved.record.variantId);
    if (!loadedVariant) {
      return NextResponse.json({ error: "Variant not found" }, { status: 404 });
    }
    const { doc, unitCode, variant } = loadedVariant;

    const cycleRecAttempts = cycleAttempts(
      resolved.record.attempts,
      resolved.state.cycleStartedAt
    );
    const hasCorrectInCycle = cycleRecAttempts.some((a) => a.verdict === "correct");
    const hasSubstantiveInCycle = cycleRecAttempts.some((a) => isSubstantiveVerdict(a.verdict));

    const generation = resolved.record.generation ?? 0;
    // Every Similar mutation names the generation it was made for; a missing one is rejected before receipt lookup.
    if (typeof body.generation !== "number") {
      return NextResponse.json({ error: "The similar question was reset" }, { status: 409 });
    }
    const operationId = isSafeId(body.operationId) && body.operationId.length <= 100
      ? body.operationId
      : undefined;
    // A replayed Reset whose first request already committed returns the committed generation
    // only when the caller's generation matches the receipt's source generation.
    const receipt = action === "reset" && operationId
      ? resolved.record.resetReceipts?.find(({ key }) => key === operationId)
      : undefined;
    if (receipt) {
      if (body.generation !== receipt.generation - 1) {
        return NextResponse.json({ error: "The similar question was reset" }, { status: 409 });
      }
      return NextResponse.json({
        ok: true, token: variantToken, action, generation: receipt.generation, replayed: true,
      });
    }
    // A stale generation on a new mutation is rejected so a delayed write cannot restore state a Reset cleared.
    if (body.generation !== generation) {
      return NextResponse.json({ error: "The similar question was reset" }, { status: 409 });
    }
    if (action === "reveal-steps" || action === "reset") {
      // Steps unlock only with current-generation evidence (a substantive check or Skip), never by a flag alone.
      if (action === "reveal-steps" && !canRevealVariantSteps(resolved.record, resolved.state.cycleStartedAt)) {
        return NextResponse.json({ error: "Requested part is locked until earned" }, { status: 403 });
      }
      const record = action === "reset" || (!hasCorrectInCycle && !resolved.record.stepsRevealed)
        ? updateVariantSession(drillId, unitCode, qid, variantToken, {
            expectedGeneration: generation,
            ...(action === "reset" ? { reset: true, operationId } : { stepsRevealed: true, operationId }),
          }).record
        : resolved.record;
      if (!record) {
        return NextResponse.json({ error: "The similar question was reset" }, { status: 409 });
      }
      return NextResponse.json({ ok: true, token: variantToken, action, generation: record.generation ?? 0 });
    } else if (action === "skip") {
      if (hasCorrectInCycle) {
        return NextResponse.json(
          { ok: false, error: "This similar question is already complete" },
          { status: 409 }
        );
      }
      const rawInput = typeof body.input === "string" ? body.input.trim() : "";
      const durationMs =
        typeof body.durationMs === "number" && Number.isFinite(body.durationMs)
          ? body.durationMs
          : undefined;
      const countHint = body.countHint === true &&
        hasCheckpointHint(typeof variant.checkpointHint === "string" ? variant.checkpointHint : undefined);
      const ts = new Date().toISOString();
      const recorded = recordVariantAttempt(
        drillId,
        unitCode,
        qid,
        variantToken,
        {
          input: rawInput || "(Skipped)",
          ts,
          verdict: "skipped",
          kind: "variant",
        },
        durationMs,
        { ...(countHint ? { hintIncrement: 1 } : {}), expectedGeneration: generation }
      );
      return NextResponse.json({
        ok: true,
        token: variantToken,
        action: "skip",
        ts: recorded?.record.attempts.at(-1)?.ts || ts,
        verdict: "skipped",
      });
    } else if (action === "duration") {
      const durationMs =
        typeof body.durationMs === "number" && Number.isFinite(body.durationMs)
          ? body.durationMs
          : 0;
      if (durationMs > 0) {
        addVariantDuration(drillId, unitCode, qid, variantToken, durationMs, generation);
      }
    } else if (action === "self-score") {
      if (!hasSubstantiveInCycle) {
        return NextResponse.json(
          { ok: false, error: "Self-score requires a substantive attempt" },
          { status: 400 }
        );
      }
      const auto = scoreVariant(
        { ...resolved.record, selfScore: undefined },
        resolved.state.cycleStartedAt
      );
      if (auto.outcome === "skipped") {
        return NextResponse.json({ ok: true, token: variantToken, action, selfScore: 0 });
      }
      const requested = body.score === null ? null : clampVariantSelfScore(body.score);
      if (body.score !== null && requested === null) {
        return NextResponse.json({ ok: false, error: "Invalid score value" }, { status: 400 });
      }
      const maxAllowed = auto.score ?? 1;
      const capped =
        requested === null ? null : ((requested > maxAllowed ? maxAllowed : requested) as 1 | 0.5 | 0);
      updateVariantSession(drillId, unitCode, qid, variantToken, { selfScore: capped, expectedGeneration: generation });
      return NextResponse.json({ ok: true, token: variantToken, action, selfScore: capped });
    } else if (action === "toggle-mistake") {
      const tag = typeof body.tag === "string" ? body.tag.trim() : "";
      const drillTags = Array.isArray(doc.mistakeTags)
        ? (doc.mistakeTags as Array<{ id?: string }>)
        : [];
      if (!tag || tag === "concept-gap" || !drillTags.some((t) => t?.id === tag)) {
        return NextResponse.json({ ok: false, error: "Invalid mistake tag" }, { status: 400 });
      }
      updateVariantSession(drillId, unitCode, qid, variantToken, { toggleMistake: tag, expectedGeneration: generation });
    } else if (action === "diverged-step") {
      const stepIdx = body.stepIdx;
      if (
        stepIdx !== null &&
        !(typeof stepIdx === "number" && Number.isSafeInteger(stepIdx) && stepIdx >= 0)
      ) {
        return NextResponse.json({ ok: false, error: "Invalid stepIdx" }, { status: 400 });
      }
      updateVariantSession(drillId, unitCode, qid, variantToken, { divergedStep: stepIdx, expectedGeneration: generation });
    } else if (action === "note") {
      const patch: { mistakeNote?: string; revisitNote?: string } = {};
      if (typeof body.mistakeNote === "string") {
        patch.mistakeNote = body.mistakeNote.slice(0, MAX_NOTE_CHARS);
      }
      if (typeof body.revisitNote === "string") {
        patch.revisitNote = body.revisitNote.slice(0, MAX_NOTE_CHARS);
      }
      updateVariantSession(drillId, unitCode, qid, variantToken, { ...patch, expectedGeneration: generation });
    }

    return NextResponse.json({ ok: true, token: variantToken, action });
  } catch (err: unknown) {
    console.error("[variant] POST failed", {
      name: err instanceof Error ? err.name : "Error",
      code: err && typeof err === "object" ? (err as NodeJS.ErrnoException).code : undefined,
    });
    return NextResponse.json({ ok: false, error: "Could not update similar question" }, { status: 500 });
  }
}
