import { NextRequest, NextResponse } from "next/server";
import { toggleMistakeTag } from "@/lib/applyCheckResult";
import { isSafeId, loadProblemFromDisk } from "@/lib/paths";
import { mutateProblemState, readProgress, resolveVariantToken, setProblemDuration, updateVariantSession } from "@/lib/progress";
import {
  canRevealVariantSteps,
  extractRevealedPart,
  isPartUnlocked,
  RevealPart,
} from "@/lib/redact";
import {
  currentPracticeCycle,
  loadPracticeDocument,
  practiceDuration,
  recordOriginalCheck,
  recordPracticeHelp,
  recordSelfScore,
  resetPractice,
} from "@/lib/practiceEvidence";
import {
  getReviewItemsSchedule,
  loadSavedReviewItems,
  reviewItemKey,
  writeReviewItemsStore,
} from "@/lib/reviewItems";
import { isSubstantiveVerdict } from "@/lib/reviewGuard";
import { cycleAttempts, openedSimilarTokens, similarUnlock } from "@/lib/similarTabs";
import { loadServedVariant } from "@/lib/variants";
import { Problem, ProblemState } from "@/types/drill";
import { MAX_MANUAL_DURATION_MS } from "@/lib/telemetryTimer";

const VALID_PARTS = new Set<RevealPart>(["steps", "display", "solution"]);
const VALID_VARIANT_PARTS = new Set<RevealPart | "hint">(["steps", "display", "hint"]);

export async function GET(req: NextRequest) {
  const { searchParams } = new URL(req.url);
  const variantToken = searchParams.get("variantToken");
  const rawVariantId = searchParams.get("variantId");
  const drillId = searchParams.get("drill") || searchParams.get("drillId");
  const problemId =
    searchParams.get("q") || searchParams.get("qid") || searchParams.get("problemId");
  const partParam = searchParams.get("part");

  if (rawVariantId) {
    return NextResponse.json(
      { error: "Use opaque variantToken instead of variantId" },
      { status: 400 }
    );
  }

  if (variantToken) {
    if (!drillId || !problemId || !partParam) {
      return NextResponse.json(
        { error: "Missing drillId, qid, or part parameter" },
        { status: 400 }
      );
    }
    if (!isSafeId(variantToken) || !isSafeId(drillId) || !isSafeId(problemId)) {
      return NextResponse.json(
        { error: "Invalid variantToken, drillId, or qid" },
        { status: 400 }
      );
    }
    if (!VALID_VARIANT_PARTS.has(partParam as RevealPart | "hint")) {
      return NextResponse.json(
        { error: "Invalid part parameter for variant; expected hint, steps, or display" },
        { status: 400 }
      );
    }
    const resolved = resolveVariantToken(drillId, problemId, variantToken);
    if (!resolved || !resolved.record.variantId) {
      return NextResponse.json({ error: "Variant not found" }, { status: 404 });
    }
    if (
      !similarUnlock(resolved.state) ||
      !openedSimilarTokens(resolved.state).includes(variantToken)
    ) {
      return NextResponse.json(
        { error: "Requested variant is locked or invalid for this problem" },
        { status: 403 }
      );
    }
    const generationParam = searchParams.get("generation");
    const generation = generationParam === null ? undefined : Number(generationParam);
    if (generation !== undefined && generation !== (resolved.record.generation ?? 0)) {
      return NextResponse.json({ error: "The similar question was reset" }, { status: 409 });
    }
    const loadedVariant = loadServedVariant(drillId, problemId, resolved.record.variantId);
    if (!loadedVariant) {
      return NextResponse.json({ error: "Variant not found" }, { status: 404 });
    }

    const cycleRecAttempts = cycleAttempts(
      resolved.record.attempts,
      resolved.state.cycleStartedAt
    );
    const hasSubstantiveInCycle = cycleRecAttempts.some((a) =>
      isSubstantiveVerdict(a.verdict)
    );
    const hasCorrectInCycle = cycleRecAttempts.some((a) => a.verdict === "correct");

    if (partParam === "hint") {
      if (!hasCorrectInCycle) {
        const opId = searchParams.get("opId");
        if (generation === undefined) {
          return NextResponse.json({ error: "The similar question generation is required" }, { status: 409 });
        }
        updateVariantSession(drillId, loadedVariant.unitCode, problemId, variantToken, {
          hintIncrement: 1,
          expectedGeneration: generation,
          operationId: isSafeId(opId) && opId.length <= 100 ? opId : undefined,
        });
      }
      return NextResponse.json({ checkpointHint: loadedVariant.variant.checkpointHint || "" });
    }

    const part = partParam as RevealPart;
    if (part === "display") {
      // Equation set-up is allowed on request; marks the variant as assisted only before a substantive attempt.
      if (!hasSubstantiveInCycle) {
        if (generation === undefined) {
          return NextResponse.json({ error: "The similar question generation is required" }, { status: 409 });
        }
        updateVariantSession(drillId, loadedVariant.unitCode, problemId, variantToken, {
          setupRevealed: true,
          expectedGeneration: generation,
        });
      }
      return NextResponse.json(
        extractRevealedPart(loadedVariant.variant as Partial<Problem>, "display")
      );
    }

    // part === "steps": unlocked after a substantive attempt or explicit reveal-steps.
    if (!canRevealVariantSteps(resolved.record, resolved.state.cycleStartedAt)) {
      return NextResponse.json(
        { error: "Requested part is locked until earned" },
        { status: 403 }
      );
    }
    return NextResponse.json(
      extractRevealedPart(loadedVariant.variant as Partial<Problem>, "steps")
    );
  }

  if (!drillId || !problemId || !partParam) {
    return NextResponse.json(
      { error: "Missing drill, q, or part parameter" },
      { status: 400 }
    );
  }
  if (!isSafeId(drillId) || !isSafeId(problemId)) {
    return NextResponse.json(
      { error: "Invalid drill or problem id" },
      { status: 400 }
    );
  }
  if (!VALID_PARTS.has(partParam as RevealPart)) {
    return NextResponse.json(
      { error: "Invalid part parameter; expected steps, display, or solution" },
      { status: 400 }
    );
  }

  const part = partParam as RevealPart;
  const loaded = loadProblemFromDisk(drillId, problemId);
  if (!loaded) {
    return NextResponse.json(
      { error: "Drill or problem not found" },
      { status: 404 }
    );
  }

  const progress = readProgress(drillId);
  const state = (progress?.problems?.[problemId] as ProblemState | undefined) ?? null;

  const requestCycle = searchParams.get("cycleStartedAt");
  if (requestCycle !== null && (requestCycle || null) !== (state?.cycleStartedAt ?? null)) {
    return NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 });
  }

  if (!isPartUnlocked(part, state)) {
    return NextResponse.json(
      { error: "Requested part is locked until earned" },
      { status: 403 }
    );
  }

  return NextResponse.json(extractRevealedPart(loaded.problem as Partial<Problem>, part));
}

/** Record a deliberate learner action against canonical practice content. */
export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const { drillId, qid, action } = body;
    if (!isSafeId(drillId) || (action !== "reset-all" && !isSafeId(qid))) {
      return NextResponse.json({ error: "Invalid drillId or qid" }, { status: 400 });
    }
    const doc = loadPracticeDocument(drillId);
    const problem = doc?.problems.find((p) => p.id === qid);
    if (!doc || (!problem && action !== "reset-all")) {
      return NextResponse.json({ error: "Drill or problem not found" }, { status: 404 });
    }
    if (action === "set-duration") {
      const cycleStartedAt = body.cycleStartedAt === undefined ? undefined : body.cycleStartedAt;
      const operationId = body.operationId;
      const durationMs = body.durationMs;
      const isMainSurface = typeof doc.unitCode === "string" && /^(MTH|PHY|PRG)-/.test(doc.unitCode);
      if (!("cycleStartedAt" in body) || body.cycleStartedAt === undefined) {
        return NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 });
      }
      if (
        !problem ||
        !isMainSurface ||
        body.variantToken !== undefined ||
        body.version !== 1 ||
        !isSafeId(operationId) || operationId.length > 100 ||
        (cycleStartedAt !== undefined && cycleStartedAt !== null && typeof cycleStartedAt !== "string") ||
        typeof durationMs !== "number" || !Number.isInteger(durationMs) ||
        durationMs < 0 || durationMs > MAX_MANUAL_DURATION_MS
      ) {
        return NextResponse.json({ error: "Invalid manual duration request" }, { status: 400 });
      }
      const result = setProblemDuration(
        drillId,
        qid,
        cycleStartedAt,
        durationMs,
        operationId,
        doc.unitCode,
      );
      if (result.kind === "excluded") {
        return NextResponse.json({ error: "Manual duration is unavailable for Daily Review" }, { status: 400 });
      }
      if (result.kind === "conflict") {
        return NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 });
      }
      return NextResponse.json({
        durationMs: result.durationMs,
        cycleStartedAt: result.cycleStartedAt,
        ...(result.replayed ? { replayed: true } : {}),
      });
    }
    const savedProblems = readProgress(drillId)?.problems;
    const operationId = isSafeId(body.operationId) && body.operationId.length <= 100
      ? body.operationId
      : undefined;
    const receiptKey = operationId && (action === "reset" || action === "reset-all" || action === "reset-review")
      ? `${action}:${operationId}`
      : undefined;
    if (receiptKey) {
      const receiptQid = action === "reset-all" ? doc.problems[0]?.id : qid;
      const saved = receiptQid ? savedProblems?.[receiptQid] as ProblemState | undefined : undefined;
      const receipt = saved?.resetReceipts?.find(({ key }) => key === receiptKey);
      if (receipt) {
        return NextResponse.json({ cycleStartedAt: receipt.cycle, replayed: true });
      }
    }
    if (action === "reset-all") {
      const cycles = body.problemCycles;
      if (!cycles || doc.problems.some((p) =>
        cycles[p.id] !== ((savedProblems?.[p.id] as ProblemState | undefined)?.cycleStartedAt ?? null)
      )) {
        return NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 });
      }
      return NextResponse.json({ cycleStartedAt: resetPractice(doc, doc.problems, { resetSummary: true, receiptKey }) });
    }
    if (!problem) return NextResponse.json({ error: "Problem not found" }, { status: 404 });
    if (action === "start-review" || action === "reset-review") {
      const key = reviewItemKey(drillId, qid);
      const saved = loadSavedReviewItems();
      const previous = savedProblems?.[qid] as ProblemState | undefined;
      const cycle = previous?.cycleStartedAt;
      if (body.cycleStartedAt !== undefined && body.cycleStartedAt !== (cycle ?? null)) {
        return NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 });
      }
      const unfinished = cycle && previous.reviewBaseLevel !== undefined &&
        saved[key]?.completedCycle !== cycle;
      if (unfinished && action === "start-review") {
        return NextResponse.json({ cycleStartedAt: cycle });
      }
      const item = getReviewItemsSchedule()[key];
      if (!item && !unfinished) {
        return NextResponse.json({ error: "Review item is unavailable" }, { status: 409 });
      }
      // Preserve the starting schedule even if legacy evidence only existed in the old summary.
      if (item && item.lastReviewed !== saved[key]?.lastReviewed) {
        writeReviewItemsStore({ ...saved, [key]: item });
      }
      return NextResponse.json({
        cycleStartedAt: resetPractice(doc, [problem], {
          reviewBaseLevel: unfinished ? previous.reviewBaseLevel : item.level,
          keepReviewHelp: Boolean(unfinished),
          receiptKey,
        }),
      });
    }
    const cycle = currentPracticeCycle(drillId, qid);
    if (body.cycleStartedAt !== undefined && body.cycleStartedAt !== cycle) {
      return NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 });
    }
    if (action === "reset") {
      if ((body.cycleStartedAt ?? null) !== cycle) {
        return NextResponse.json({ error: "The practice cycle has changed" }, { status: 409 });
      }
      return NextResponse.json({ cycleStartedAt: resetPractice(doc, [problem], { receiptKey }) });
    }
    if (action === "skip") {
      const input = typeof body.input === "string" ? body.input : "";
      const event = recordOriginalCheck(
        doc, problem, cycle, input,
        { verdict: "skipped", message: "", components: [], diagnostics: [] },
        practiceDuration(body.durationMs),
        body.countHint === true
      );
      if (!event.eventId) {
        return NextResponse.json({ error: "This problem is already complete" }, { status: 409 });
      }
      return NextResponse.json(event);
    }
    if (action === "toggle-mistake" && body.tag !== "concept-gap" &&
        doc.mistakeTags?.some((tag) => tag.id === body.tag)) {
      mutateProblemState(drillId, doc.unitCode, qid, (state) => toggleMistakeTag(state, body.tag));
      return NextResponse.json({ ok: true });
    }
    if (action === "self-score" && (
      body.score === null || (typeof body.score === "number" && Number.isFinite(body.score))
    )) {
      recordSelfScore(doc, qid, body.score);
      return NextResponse.json({ ok: true });
    }
    if (action === "hint" || action === "setup" || action === "steps") {
      if (!recordPracticeHelp(doc, qid, action, operationId)) {
        return NextResponse.json({ error: "Requested part is locked until earned" }, { status: 403 });
      }
      return NextResponse.json({ ok: true });
    }
    return NextResponse.json({ error: "Invalid practice action" }, { status: 400 });
  } catch {
    return NextResponse.json({ error: "Could not record practice action" }, { status: 500 });
  }
}
