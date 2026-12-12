"use client";

import { MAX_ATTEMPT_DURATION_MS } from "@/lib/telemetryTimer";
import { useCallback, useEffect, useRef, useState } from "react";
import { fetchRevealJson, REVEAL_TIMEOUT_MS } from "@/lib/revealClient";
import { hasCheckpointHint } from "@/lib/studioRules";
import {
  isSubstantiveVerdict,
  sanitizeCheckMessage,
} from "@/lib/reviewGuard";
import {
  applySelfScore,
  isLockedAfterCorrect,
  scoreProblem,
  scoreVariant,
} from "@/lib/scoring";
import { applyDivergedStep, toggleMistakeTag } from "@/lib/applyCheckResult";
import type { SkipOptions } from "@/hooks/types";
import { useScreenWakeLock } from "@/hooks/useScreenWakeLock";
import {
  cycleOriginalAttempts,
  deriveRealTabStatus,
  deriveTabStatuses,
  deriveVariantStatus,
  isInCycle,
  resolveInitialTab,
  SimilarSlotNumber,
  SimilarTabId,
  SimilarTabStatus,
  SimilarTabSummary,
  similarUnlock,
  slotToTabId,
  tabStatusAccessibleSuffix,
} from "@/lib/similarTabs";
import {
  AttemptRecord,
  CheckResult,
  Problem,
  RedactedVariant,
  Step,
  VariantSessionRecord,
  WorkedExampleVariant,
} from "@/types/drill";

interface ListApiResponse {
  unlocked: boolean;
  tabs: SimilarTabSummary[];
  exhausted?: boolean;
  hasWorkedExamples?: boolean;
  exampleViewedAt?: string | null;
}

interface OpenApiResponse {
  mode: "open";
  drillId: string;
  qid: string;
  token: string;
  slot: SimilarSlotNumber;
  total: number;
  variant: RedactedVariant;
  session: {
    attempts: AttemptRecord[];
    hintsRevealed: number;
    setupRevealed: boolean;
    stepsRevealed: boolean;
    durationMs: number;
    servedAt: string;
    generation?: number;
    skipped?: boolean;
    divergedStep?: number | null;
    selfScore?: 1 | 0.5 | 0 | null;
    mistakes?: string[];
    mistakeNote?: string;
    revisitNote?: string;
  };
  revealed?: {
    display?: string;
    plainText?: string;
    steps?: Step[];
    answerDisplay?: string;
    answerPlain?: string;
  };
}

function buildSimilarProblem(
  variant: RedactedVariant,
  session?: {
    attempts?: AttemptRecord[];
    hintsRevealed?: number;
    setupRevealed?: boolean;
    stepsRevealed?: boolean;
    durationMs?: number;
    servedAt?: string;
    skipped?: boolean;
    divergedStep?: number | null;
    selfScore?: 1 | 0.5 | 0 | null;
    mistakes?: string[];
    mistakeNote?: string;
    revisitNote?: string;
  },
  revealed?: {
    display?: string;
    plainText?: string;
    steps?: Step[];
    answerDisplay?: string;
    answerPlain?: string;
  }
): Problem {
  const attempts = Array.isArray(session?.attempts) ? session!.attempts : [];
  const lastAttempt = attempts.length > 0 ? attempts[attempts.length - 1] : null;
  const isSkipped = Boolean(
    session?.skipped ||
      (!attempts.some((a) => a.verdict === "correct") && lastAttempt?.verdict === "skipped")
  );
  const restoredLastCheck: CheckResult | null = lastAttempt
    ? {
        verdict: lastAttempt.verdict as CheckResult["verdict"],
        message: lastAttempt.verdict === "correct" ? "Correct." : "",
        components: [],
        diagnostics: [],
      }
    : null;
  const restoredScore = scoreVariant(
    {
      role: "try",
      attempts,
      hintsRevealed: session?.hintsRevealed || 0,
      setupRevealed: Boolean(session?.setupRevealed),
      stepsRevealed: Boolean(session?.stepsRevealed),
      ...(typeof session?.selfScore === "number" ? { selfScore: session.selfScore } : {}),
      servedAt: session?.servedAt || "",
    },
    null
  ).score;

  return {
    id: variant.token,
    templateKey: "",
    level: variant.level,
    levelLabel: variant.levelLabel || `Level ${variant.level}`,
    category: variant.category || "",
    context: variant.context,
    prompt: variant.prompt,
    figure: variant.figure,
    visual: variant.visual,
    answerSpec: variant.answerSpec,
    readingPractice: variant.readingPractice,
    inputHint: variant.inputHint,
    placeholder: variant.placeholder,
    checkpointHint: "",
    hasSetup: variant.hasSetup,
    hasHint: variant.hasHint,
    ...(revealed?.display !== undefined ? { display: revealed.display } : {}),
    ...(revealed?.plainText !== undefined ? { plainText: revealed.plainText } : {}),
    ...(Array.isArray(revealed?.steps) ? { steps: revealed.steps } : {}),
    ...(revealed?.answerDisplay !== undefined
      ? { answerDisplay: revealed.answerDisplay }
      : {}),
    ...(revealed?.answerPlain !== undefined
      ? { answerPlain: revealed.answerPlain }
      : {}),
    state: {
      userInput: lastAttempt?.input || "",
      score: restoredScore,
      divergedStep:
        typeof session?.divergedStep === "number" ? session.divergedStep : null,
      mistakes: Array.isArray(session?.mistakes) ? session!.mistakes : [],
      mistakeNote: typeof session?.mistakeNote === "string" ? session.mistakeNote : "",
      revisitNote: typeof session?.revisitNote === "string" ? session.revisitNote : "",
      skipped: isSkipped,
      lastCheck: restoredLastCheck,
      attempts,
      hintsRevealed: session?.hintsRevealed || 0,
      setupRevealedBeforeAnswer: Boolean(session?.setupRevealed),
      solutionRevealedBeforeAnswer: Boolean(session?.stepsRevealed),
      durationMs: session?.durationMs || 0,
    },
  };
}

function readUrlTabIntent(isReviewSession: boolean): {
  tabParam: string | null;
  similarParam: boolean;
} {
  if (typeof window === "undefined" || isReviewSession) {
    return { tabParam: null, similarParam: false };
  }
  try {
    const params = new URLSearchParams(window.location.search);
    return {
      tabParam: params.get("tab"),
      similarParam: params.get("similar") === "1",
    };
  } catch {
    return { tabParam: null, similarParam: false };
  }
}

function syncTabUrlParam(tabId: SimilarTabId, isReviewSession: boolean) {
  if (typeof window === "undefined" || isReviewSession) return;
  try {
    const url = new URL(window.location.href);
    const currentTab = url.searchParams.get("tab");
    const hasSimilar = url.searchParams.has("similar");
    if (tabId === "q") {
      if (currentTab !== null || hasSimilar) {
        url.searchParams.delete("tab");
        url.searchParams.delete("similar");
        window.history.replaceState(
          window.history.state,
          "",
          url.pathname + url.search + url.hash
        );
      }
    } else if (currentTab !== tabId || hasSimilar) {
      url.searchParams.set("tab", tabId);
      url.searchParams.delete("similar");
      window.history.replaceState(
        window.history.state,
        "",
        url.pathname + url.search + url.hash
      );
    }
  } catch {
    // ignore in non-browser / synthetic test environments
  }
}

export interface TabActivatedInfo {
  tabId: SimilarTabId;
  token?: string;
  isCorrect: boolean;
  selectOriginal?: boolean;
}

export interface SimilarProgressPatch {
  similarSlots?: string[];
  variantToken?: string;
  variantRecord?: VariantSessionRecord;
}

/**
 * Compute updated similar problem + server-sync record from the post-await latest tab problem,
 * preserving any hints, set-up, or steps revealed while `/api/check-answer` was in flight.
 */
export function applySimilarCheckToLatestProblem(
  latestProb: Problem,
  resolvedInput: string,
  checked: CheckResult,
  attemptElapsed: number,
  nowIso: string = new Date().toISOString(),
  existingServedAt?: string
): {
  nextProblem: Problem;
  nextRecord: VariantSessionRecord;
  needsSteps: boolean;
  needsDisplay: boolean;
} {
  const prevAttempts = latestProb.state.attempts || [];
  // Rule 2 & 6: lock after correct on similar tabs just like the main question.
  if (isLockedAfterCorrect(latestProb.state, { isVariant: true })) {
    const unchangedRecord: VariantSessionRecord = {
      role: "try",
      attempts: prevAttempts,
      hintsRevealed: latestProb.state.hintsRevealed || 0,
      setupRevealed: Boolean(latestProb.state.setupRevealedBeforeAnswer),
      stepsRevealed: Boolean(latestProb.state.solutionRevealedBeforeAnswer),
      durationMs: latestProb.state.durationMs || 0,
      servedAt: existingServedAt || nowIso,
    };
    return {
      nextProblem: latestProb,
      nextRecord: unchangedRecord,
      needsSteps: false,
      needsDisplay: false,
    };
  }
  const nextAttempt: AttemptRecord = {
    input: resolvedInput,
    ts: nowIso,
    verdict: checked.verdict,
    kind: "variant",
    ...(latestProb.state.setupRevealedBeforeAnswer ? { setupRevealed: true } : {}),
    ...(latestProb.state.solutionRevealedBeforeAnswer ? { solutionRevealed: true } : {}),
  };
  const updatedAttempts = [...prevAttempts, nextAttempt];
  const nextDuration = (latestProb.state.durationMs || 0) + attemptElapsed;
  const substantive = isSubstantiveVerdict(checked.verdict);
  const candidateState = {
    ...latestProb.state,
    userInput: resolvedInput,
    skipped: substantive ? false : Boolean(latestProb.state.skipped),
    lastCheck: checked,
    attempts: updatedAttempts,
    durationMs: nextDuration,
  };
  const nextScore = scoreProblem(candidateState, {
    isVariant: true,
    ignoreStateScore: true,
  }).score;
  const nextProblem: Problem = {
    ...latestProb,
    state: {
      ...candidateState,
      score: nextScore,
    },
  };
  const nextRecord: VariantSessionRecord = {
    role: "try",
    attempts: updatedAttempts,
    hintsRevealed: latestProb.state.hintsRevealed || 0,
    setupRevealed: Boolean(latestProb.state.setupRevealedBeforeAnswer),
    stepsRevealed: Boolean(latestProb.state.solutionRevealedBeforeAnswer),
    durationMs: nextDuration,
    servedAt: existingServedAt || nowIso,
    ...(typeof latestProb.state.divergedStep === "number"
      ? { divergedStep: latestProb.state.divergedStep }
      : {}),
    ...(latestProb.state.mistakes.length > 0 ? { mistakes: latestProb.state.mistakes } : {}),
    ...(latestProb.state.mistakeNote ? { mistakeNote: latestProb.state.mistakeNote } : {}),
    ...(latestProb.state.revisitNote ? { revisitNote: latestProb.state.revisitNote } : {}),
  };
  const needsSteps =
    checked.verdict === "correct" && (!latestProb.steps || latestProb.steps.length === 0);
  const needsDisplay = Boolean(
    checked.verdict === "correct" &&
      latestProb.hasSetup &&
      !latestProb.display &&
      !latestProb.plainText
  );
  return { nextProblem, nextRecord, needsSteps, needsDisplay };
}

/**
 * Compute updated similar problem + sync record after skipping a similar tab,
 * mirroring main-question Skip (score 0, skipped status, auto-reveal needs).
 */
export function applySimilarSkipToLatestProblem(
  latestProb: Problem,
  resolvedInput: string,
  attemptElapsed: number,
  countHint: boolean,
  nowIso: string = new Date().toISOString(),
  existingServedAt?: string
): {
  nextProblem: Problem;
  nextRecord: VariantSessionRecord;
  needsSteps: boolean;
  needsDisplay: boolean;
} {
  const prevAttempts = latestProb.state.attempts || [];
  if (isLockedAfterCorrect(latestProb.state, { isVariant: true })) {
    const unchangedRecord: VariantSessionRecord = {
      role: "try",
      attempts: prevAttempts,
      hintsRevealed: latestProb.state.hintsRevealed || 0,
      setupRevealed: Boolean(latestProb.state.setupRevealedBeforeAnswer),
      stepsRevealed: Boolean(latestProb.state.solutionRevealedBeforeAnswer),
      durationMs: latestProb.state.durationMs || 0,
      servedAt: existingServedAt || nowIso,
    };
    return {
      nextProblem: latestProb,
      nextRecord: unchangedRecord,
      needsSteps: false,
      needsDisplay: false,
    };
  }
  const trimmed = resolvedInput.trim();
  const nextHints =
    (latestProb.state.hintsRevealed || 0) + (countHint && latestProb.hasHint ? 1 : 0);
  const skipAttempt: AttemptRecord = {
    input: trimmed || "(Skipped)",
    ts: nowIso,
    verdict: "skipped",
    kind: "variant",
    ...(latestProb.state.setupRevealedBeforeAnswer ? { setupRevealed: true } : {}),
    ...(latestProb.state.solutionRevealedBeforeAnswer ? { solutionRevealed: true } : {}),
  };
  const updatedAttempts = [...prevAttempts, skipAttempt];
  const nextDuration = (latestProb.state.durationMs || 0) + attemptElapsed;
  const nextProblem: Problem = {
    ...latestProb,
    state: {
      ...latestProb.state,
      userInput: trimmed || "(Skipped)",
      score: 0,
      skipped: true,
      lastCheck: {
        verdict: "skipped",
        message: "",
        components: [],
        diagnostics: [],
      },
      attempts: updatedAttempts,
      hintsRevealed: nextHints,
      durationMs: nextDuration,
    },
  };
  const nextRecord: VariantSessionRecord = {
    role: "try",
    attempts: updatedAttempts,
    hintsRevealed: nextHints,
    setupRevealed: Boolean(latestProb.state.setupRevealedBeforeAnswer),
    stepsRevealed: Boolean(latestProb.state.solutionRevealedBeforeAnswer),
    durationMs: nextDuration,
    servedAt: existingServedAt || nowIso,
    ...(typeof latestProb.state.divergedStep === "number"
      ? { divergedStep: latestProb.state.divergedStep }
      : {}),
    ...(latestProb.state.mistakes.length > 0 ? { mistakes: latestProb.state.mistakes } : {}),
    ...(latestProb.state.mistakeNote ? { mistakeNote: latestProb.state.mistakeNote } : {}),
    ...(latestProb.state.revisitNote ? { revisitNote: latestProb.state.revisitNote } : {}),
  };
  const needsSteps = !latestProb.steps || latestProb.steps.length === 0;
  const needsDisplay = Boolean(
    latestProb.hasSetup && !latestProb.display && !latestProb.plainText
  );
  return { nextProblem, nextRecord, needsSteps, needsDisplay };
}

/**
 * Compute updated similar problem + sync record after `GET /api/reveal?part=hint` finishes,
 * reading from the post-await latest problem so any concurrent check attempt is never dropped.
 */
export function applySimilarHintToLatestProblem(
  latestProb: Problem,
  checkpointHint: string,
  nowIso: string = new Date().toISOString(),
  existingServedAt?: string
): {
  nextProblem: Problem;
  nextRecord: VariantSessionRecord;
  didIncrement: boolean;
} {
  const hasCorrect = isLockedAfterCorrect(latestProb.state, { isVariant: true });
  const nextHints = hasCorrect
    ? latestProb.state.hintsRevealed || 0
    : (latestProb.state.hintsRevealed || 0) + 1;
  const nextProblem: Problem = {
    ...latestProb,
    checkpointHint,
    state: {
      ...latestProb.state,
      hintsRevealed: nextHints,
    },
  };
  const nextRecord: VariantSessionRecord = {
    role: "try",
    attempts: latestProb.state.attempts || [],
    hintsRevealed: nextHints,
    setupRevealed: Boolean(latestProb.state.setupRevealedBeforeAnswer),
    stepsRevealed: Boolean(latestProb.state.solutionRevealedBeforeAnswer),
    durationMs: latestProb.state.durationMs || 0,
    servedAt: existingServedAt || nowIso,
  };
  return { nextProblem, nextRecord, didIncrement: !hasCorrect };
}

/** keepalive bodies are capped near 64 KB by browsers; measure bytes, stay under 60 KB. */
export function similarKeepaliveFits(body: string): boolean {
  return typeof TextEncoder === "undefined" || new TextEncoder().encode(body).length < 60_000;
}

/** POST one Similar note; `keepalive` only on page hide and only when the body fits the browser cap. */
export function postSimilarNote(
  fetchFn: typeof fetch,
  payload: { drillId: string; qid: string; generation?: number; mistakeNote?: string; revisitNote?: string },
  token: string,
  onHide: boolean
): Promise<Response> {
  const body = JSON.stringify({
    drillId: payload.drillId,
    qid: payload.qid,
    variantToken: token,
    action: "note",
    generation: payload.generation ?? 0,
    ...(payload.mistakeNote !== undefined ? { mistakeNote: payload.mistakeNote } : {}),
    ...(payload.revisitNote !== undefined ? { revisitNote: payload.revisitNote } : {}),
  });
  return fetchFn("/api/variant", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    ...(onHide && similarKeepaliveFits(body) ? { keepalive: true } : {}),
    body,
  });
}

/** Return true when opening steps on a similar tab must mark local help and persist `stepsRevealed`. */
export function shouldPersistVariantStepsReveal(prob: Problem): boolean {
  const hasCorrect = isLockedAfterCorrect(prob.state, { isVariant: true });
  return !hasCorrect && !prob.state.solutionRevealedBeforeAnswer;
}

/**
 * Record a similar-tab steps reveal on the server (idempotent whenever not yet solved)
 * BEFORE and INDEPENDENT of fetching steps, then fetch steps only if not already loaded.
 */
export async function executeSimilarStepsReveal(params: {
  drillId: string;
  qid: string;
  token: string;
  existing: Problem;
  generation?: number;
  isCurrent?: () => boolean;
  fetchFn?: typeof fetch;
  timeoutMs?: number;
}): Promise<{
  recordedServerReveal: boolean;
  fetchedSteps: boolean;
  stepsPatch: {
    steps: Step[];
    answerDisplay: string;
    answerPlain: string;
  } | null;
  error?: string | null;
}> {
  const { drillId, qid, token, existing, generation = 0, isCurrent = () => true, fetchFn = fetch, timeoutMs = REVEAL_TIMEOUT_MS } = params;
  const hasCorrect = isLockedAfterCorrect(existing.state, { isVariant: true });
  const needsFetchSteps = !existing.steps || existing.steps.length === 0;
  let recordedServerReveal = false;

  if (!hasCorrect) {
    const postRes = await fetchRevealJson("/api/variant", {
      init: {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          drillId,
          qid,
          variantToken: token,
          action: "reveal-steps",
          generation,
          operationId: "steps",
        }),
      },
      fetchFn,
      timeoutMs,
      logContext: {
        action: "reveal-steps",
        part: "steps",
        drillId,
        qid,
        isVariant: true,
      },
    });
    recordedServerReveal = postRes.ok;
    if (!postRes.ok || !isCurrent()) {
      return {
        recordedServerReveal,
        fetchedSteps: false,
        stepsPatch: null,
        error: postRes.error,
      };
    }
  }

  if (!needsFetchSteps) {
    return {
      recordedServerReveal,
      fetchedSteps: false,
      stepsPatch: null,
    };
  }

  const qs = new URLSearchParams({
    drillId,
    qid,
    variantToken: token,
    part: "steps",
    generation: String(generation),
  });
  const res = await fetchRevealJson<{
    steps?: Step[];
    answerDisplay?: string;
    answerPlain?: string;
  }>(`/api/reveal?${qs.toString()}`, {
    fetchFn,
    timeoutMs,
    logContext: {
      action: "reveal",
      part: "steps",
      drillId,
      qid,
      isVariant: true,
    },
    fallbackError: "Couldn't load steps. Try again.",
  });
  if (!res.ok || !res.data) {
    return {
      recordedServerReveal,
      fetchedSteps: true,
      stepsPatch: null,
      error: res.error || "Couldn't load steps. Try again.",
    };
  }
  const data = res.data;
  return {
    recordedServerReveal,
    fetchedSteps: true,
    stepsPatch: {
      steps: Array.isArray(data.steps) ? data.steps : [],
      answerDisplay: data.answerDisplay || data.answerPlain || "",
      answerPlain: data.answerPlain || "",
    },
    error: null,
  };
}

export const SIMILAR_LIST_RETRY_DELAYS_MS = [1_500, 3_000] as const;
export const SIMILAR_LIST_ERROR_MESSAGE = "Couldn't load similar questions.";

/** Return the backoff delay (ms) for the Nth failed `mode=list` fetch (1-based), or null once retries are exhausted. */
export function getSimilarListRetryDelayMs(failureCount: number): number | null {
  if (!Number.isFinite(failureCount) || failureCount < 1) return null;
  const idx = Math.trunc(failureCount) - 1;
  return idx < SIMILAR_LIST_RETRY_DELAYS_MS.length
    ? SIMILAR_LIST_RETRY_DELAYS_MS[idx]
    : null;
}

export interface UseSimilarTabsOptions {
  drillId?: string;
  problem: Problem;
  questionNumber: number;
  isReviewSession?: boolean;
  autoOpenSimilar?: boolean;
  onAutoOpenSimilarConsumed?: () => void;
  onBeforeFetchVariant?: () => Promise<void>;
  onExampleViewed?: (viewedAt: string) => void;
  onSimilarProgressSync?: (patch: SimilarProgressPatch) => void;
  onTabActivated?: (info: TabActivatedInfo) => void;
}

/**
 * Manages opened Similar tabs, the add button,
 * lazy server loading (`mode=list` / `mode=open`), per-tab timers, URL `?tab=` / `?similar=1`
 * deep-link sync, and the existing worked-example path (`mode=example`).
 */
export function useSimilarTabs({
  drillId,
  problem,
  questionNumber,
  isReviewSession = false,
  autoOpenSimilar = false,
  onAutoOpenSimilarConsumed,
  onBeforeFetchVariant,
  onExampleViewed,
  onSimilarProgressSync,
  onTabActivated,
}: UseSimilarTabsOptions) {
  const isUnlocked = Boolean(
    drillId && problem.hasVariants && similarUnlock(problem.state)
  );
  const cycleKey = problem.state.cycleStartedAt ?? "";
  const cycleSubstantiveCount = cycleOriginalAttempts(problem.state).filter((a) =>
    isSubstantiveVerdict(a.verdict)
  ).length;
  const unlockSignal = `${cycleSubstantiveCount}:${problem.state.skipped ? 1 : 0}`;

  const [selectedTab, setSelectedTab] = useState<SimilarTabId>("q");
  const [tabs, setTabs] = useState<SimilarTabSummary[]>(() =>
    isUnlocked ? deriveTabStatuses(problem.state) : []
  );
  const [exhausted, setExhausted] = useState(false);
  const [listReady, setListReady] = useState(false);
  const [isOpeningNext, setIsOpeningNext] = useState(false);
  const [openNextError, setOpenNextError] = useState<string | null>(null);
  const openNextRequestRef = useRef<symbol | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [isLoadingList, setIsLoadingList] = useState(false);
  const [listFetchNonce, setListFetchNonce] = useState(0);
  const [tabProblems, setTabProblems] = useState<Record<string, Problem>>({});
  const [loadingTabToken, setLoadingTabToken] = useState<string | null>(null);
  const [tabErrors, setTabErrors] = useState<Record<string, string>>({});
  const [variantRevealState, setVariantRevealState] = useState<
    Record<string, { loading: boolean; error: string | null }>
  >({});
  const variantRevealStateRef = useRef(variantRevealState);
  const variantResetEpochRef = useRef<Record<string, number>>({});
  const [announcement, setAnnouncement] = useState("");

  // Existing worked-example path (unchanged per binding scope change)
  const [showingExample, setShowingExample] = useState(false);
  const [example, setExample] = useState<WorkedExampleVariant | null>(null);
  const [exampleViewedAt, setExampleViewedAt] = useState<string | null>(() =>
    problem.state.exampleViewedAt &&
    isInCycle(problem.state.exampleViewedAt, problem.state.cycleStartedAt)
      ? problem.state.exampleViewedAt
      : null
  );
  const [loadingExample, setLoadingExample] = useState(false);
  const [exampleExhausted, setExampleExhausted] = useState(false);
  const [exampleError, setExampleError] = useState<string | null>(null);

  // Per-similar-tab timer
  const [similarBaseMs, setSimilarBaseMs] = useState(0);
  const [similarElapsedMs, setSimilarElapsedMs] = useState(0);
  const [isSimilarPaused, setIsSimilarPaused] = useState(false);
  const similarTickStartRef = useRef<number | null>(null);
  const similarElapsedRef = useRef(0);
  similarElapsedRef.current = similarElapsedMs;

  const isUnlockedRef = useRef(isUnlocked);
  isUnlockedRef.current = isUnlocked;
  const selectedTabRef = useRef<SimilarTabId>(selectedTab);
  selectedTabRef.current = selectedTab;
  const tabsRef = useRef<SimilarTabSummary[]>(tabs);
  tabsRef.current = tabs;
  const tabProblemsRef = useRef<Record<string, Problem>>(tabProblems);
  tabProblemsRef.current = tabProblems;
  const tabServedAtRef = useRef<Record<string, string>>({});
  const variantGenerations = useRef<Record<string, number>>({});
  const resetOperationIds = useRef<Record<string, string>>({});
  const pendingVariantResets = useRef(new Map<string, symbol>());
  const noteTimersRef = useRef<Record<string, number>>({});
  const pendingNotePayloadRef = useRef<
    Record<string, { drillId: string; qid: string; generation?: number; mistakeNote?: string; revisitNote?: string }>
  >({});
  const listRetryTimerRef = useRef<number | null>(null);
  const autoRetryCountRef = useRef(0);
  const lastUnlockSignalRef = useRef(unlockSignal);
  const fetchedListKeyRef = useRef<string | null>(null);
  const questionKey = `${drillId ?? ""}:${problem.id}:${cycleKey}`;
  const questionKeyRef = useRef(questionKey);
  questionKeyRef.current = questionKey;

  const getVariantResetEpoch = useCallback(
    (tok: string) => variantResetEpochRef.current[tok] || 0,
    []
  );

  const setVariantPartState = useCallback(
    (
      tok: string,
      part: "hint" | "display" | "steps",
      next: { loading: boolean; error: string | null }
    ) => {
      const key = `${tok}:${part}`;
      const prev = variantRevealStateRef.current;
      const cur = prev[key];
      if (cur && cur.loading === next.loading && cur.error === next.error) return;
      const updated = { ...prev, [key]: next };
      variantRevealStateRef.current = updated;
      setVariantRevealState(updated);
    },
    []
  );

  const clearListRetryTimer = useCallback(() => {
    if (listRetryTimerRef.current !== null) {
      window.clearTimeout(listRetryTimerRef.current);
      listRetryTimerRef.current = null;
    }
  }, []);

  const retrySimilarList = useCallback(() => {
    clearListRetryTimer();
    autoRetryCountRef.current = 0;
    fetchedListKeyRef.current = null;
    setListFetchNonce((n) => n + 1);
  }, [clearListRetryTimer]);

  const updateTabProblem = useCallback(
    (tok: string, updater: (cur: Problem) => Problem): Problem | null => {
      const cur = tabProblemsRef.current[tok];
      if (!cur) return null;
      const next = updater(cur);
      tabProblemsRef.current = { ...tabProblemsRef.current, [tok]: next };
      setTabProblems((prev) => {
        const existing = prev[tok];
        if (!existing) return prev;
        return { ...prev, [tok]: next };
      });
      return next;
    },
    []
  );

  const onTabActivatedRef = useRef(onTabActivated);
  onTabActivatedRef.current = onTabActivated;
  const onExampleViewedRef = useRef(onExampleViewed);
  onExampleViewedRef.current = onExampleViewed;
  const onSimilarProgressSyncRef = useRef(onSimilarProgressSync);
  onSimilarProgressSyncRef.current = onSimilarProgressSync;
  const onBeforeFetchVariantRef = useRef(onBeforeFetchVariant);
  onBeforeFetchVariantRef.current = onBeforeFetchVariant;
  const onAutoOpenSimilarConsumedRef = useRef(onAutoOpenSimilarConsumed);
  onAutoOpenSimilarConsumedRef.current = onAutoOpenSimilarConsumed;

  const problemStateRef = useRef(problem.state);
  problemStateRef.current = problem.state;

  const activeSimilarTab =
    selectedTab !== "q"
      ? tabs.find((t) => slotToTabId(t.slot) === selectedTab) ?? null
      : null;
  const activeSimilarToken = activeSimilarTab?.token ?? null;
  const activeSimilarProblem = activeSimilarToken
    ? tabProblems[activeSimilarToken] ?? null
    : null;

  const activeTokenRef = useRef<string | null>(activeSimilarToken);
  activeTokenRef.current = activeSimilarToken;

  const flushPendingSimilarNote = useCallback((tokenOverride?: string | null, onHide = false) => {
    const tokens = tokenOverride
      ? [tokenOverride]
      : Object.keys(pendingNotePayloadRef.current);
    for (const tok of tokens) {
      const timerId = noteTimersRef.current[tok];
      if (timerId !== undefined) {
        if (typeof window !== "undefined") window.clearTimeout(timerId);
        delete noteTimersRef.current[tok];
      }
      const payload = pendingNotePayloadRef.current[tok];
      if (!payload) continue;
      delete pendingNotePayloadRef.current[tok];
      void postSimilarNote(fetch, payload, tok, onHide).catch(() => {
        // non-blocking note sync
      });
    }
  }, []);

  // Page hide / unload / unmount must not drop a note still inside its 300 ms debounce.
  useEffect(() => {
    const flushAll = () => flushPendingSimilarNote(undefined, true);
    const onVisibility = () => {
      if (document.visibilityState === "hidden") flushAll();
    };
    window.addEventListener("pagehide", flushAll);
    window.addEventListener("beforeunload", flushAll);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("pagehide", flushAll);
      window.removeEventListener("beforeunload", flushAll);
      document.removeEventListener("visibilitychange", onVisibility);
      flushAll();
    };
  }, [flushPendingSimilarNote]);

  /** Flush accumulated unsent elapsed time on the currently active similar tab to the server. */
  const flushActiveSimilarDuration = useCallback(
    (tokenOverride?: string | null) => {
      const tok = tokenOverride !== undefined ? tokenOverride : activeTokenRef.current;
      const tickDelta =
        similarTickStartRef.current !== null
          ? Math.max(0, Date.now() - similarTickStartRef.current)
          : 0;
      similarTickStartRef.current = null;
      const unsent = Math.min(MAX_ATTEMPT_DURATION_MS, similarElapsedRef.current + tickDelta);
      setSimilarElapsedMs(0);

      if (!isUnlockedRef.current) {
        for (const key of Object.keys(noteTimersRef.current)) {
          if (typeof window !== "undefined") window.clearTimeout(noteTimersRef.current[key]);
          delete noteTimersRef.current[key];
        }
        pendingNotePayloadRef.current = {};
        return;
      }
      flushPendingSimilarNote(tokenOverride);

      if (!tok || !drillId || unsent <= 0) return;

      setTabProblems((prev) => {
        const cur = prev[tok];
        if (!cur) return prev;
        return {
          ...prev,
          [tok]: {
            ...cur,
            state: {
              ...cur.state,
              durationMs: (cur.state.durationMs || 0) + unsent,
            },
          },
        };
      });

      void fetch("/api/variant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          drillId,
          qid: problem.id,
          variantToken: tok,
          action: "duration",
          generation: variantGenerations.current[tok] ?? 0,
          durationMs: unsent,
        }),
      }).catch(() => {
        // non-blocking duration sync
      });
    },
    [drillId, flushPendingSimilarNote, problem.id]
  );

  const openTokenFromServer = useCallback(
    async (
      tab: SimilarTabSummary,
      opts?: { announce?: boolean; focusOnLoad?: boolean }
    ) => {
      if (!drillId) return;
      const targetQuestionKey = questionKeyRef.current;
      const epoch = getVariantResetEpoch(tab.token);
      const tabId = slotToTabId(tab.slot);
      setLoadingTabToken(tab.token);
      setTabErrors((prev) => {
        if (!(tab.token in prev)) return prev;
        const copy = { ...prev };
        delete copy[tab.token];
        return copy;
      });
      try {
        const qs = new URLSearchParams({
          drillId,
          qid: problem.id,
          mode: "open",
          token: tab.token,
        });
        const res = await fetch(`/api/variant?${qs.toString()}`, {
          cache: "no-store",
        });
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }
        const data = (await res.json()) as OpenApiResponse;
        if (questionKeyRef.current !== targetQuestionKey || !isUnlockedRef.current ||
            getVariantResetEpoch(tab.token) !== epoch) return;
        if (!data.variant) {
          throw new Error("Missing variant payload");
        }
        const built = buildSimilarProblem(data.variant, data.session, data.revealed);
        variantGenerations.current[tab.token] = data.session.generation ?? 0;
        if (data.session?.servedAt) {
          tabServedAtRef.current[tab.token] = data.session.servedAt;
        }
        tabProblemsRef.current = { ...tabProblemsRef.current, [tab.token]: built };
        setTabProblems((prev) => ({ ...prev, [tab.token]: built }));
        const alreadySolved = built.state.lastCheck?.verdict === "correct";
        const alreadySkipped = Boolean(
          built.state.skipped || built.state.lastCheck?.verdict === "skipped"
        );
        const alreadyDone = alreadySolved || alreadySkipped;
        if (selectedTabRef.current === tabId) {
          setSimilarBaseMs(data.session.durationMs || 0);
          setSimilarElapsedMs(0);
          setIsSimilarPaused(false);
          similarTickStartRef.current = alreadyDone ? null : Date.now();
          if (opts?.announce) {
            const total = tabsRef.current.length || data.total;
            setAnnouncement(
              `Similar question ${tab.slot} of ${total}${tabStatusAccessibleSuffix(
                tab.status
              )}`
            );
          }
          if (opts?.focusOnLoad !== false) {
            onTabActivatedRef.current?.({
              tabId,
              token: tab.token,
              isCorrect: alreadyDone,
            });
          }
        }
      } catch {
        if (questionKeyRef.current !== targetQuestionKey) return;
        setTabErrors((prev) => ({
          ...prev,
          [tab.token]: "Couldn't load this question. Try again.",
        }));
      } finally {
        if (questionKeyRef.current === targetQuestionKey) {
          setLoadingTabToken((cur) => (cur === tab.token ? null : cur));
        }
      }
    },
    [drillId, getVariantResetEpoch, problem.id]
  );

  const selectTab = useCallback(
    (
      nextTabId: SimilarTabId,
      opts?: { selectOriginal?: boolean }
    ) => {
      if (!isUnlockedRef.current && nextTabId !== "q") {
        return;
      }
      const prevTab = selectedTabRef.current;
      if (prevTab !== "q" && prevTab !== nextTabId) {
        flushActiveSimilarDuration();
      }

      setShowingExample(false);
      setSelectedTab(nextTabId);
      syncTabUrlParam(nextTabId, isReviewSession);

      if (nextTabId === "q") {
        const realStatus = deriveRealTabStatus(problemStateRef.current);
        setAnnouncement(
          `Question ${questionNumber}${tabStatusAccessibleSuffix(realStatus)}`
        );
        onTabActivatedRef.current?.({
          tabId: "q",
          isCorrect: problemStateRef.current.lastCheck?.verdict === "correct",
          selectOriginal: opts?.selectOriginal ?? true,
        });
        return;
      }

      const targetTab = tabsRef.current.find(
        (t) => slotToTabId(t.slot) === nextTabId
      );
      if (!targetTab) {
        setSelectedTab("q");
        syncTabUrlParam("q", isReviewSession);
        return;
      }

      const cached = tabProblemsRef.current[targetTab.token];
      if (cached) {
        const alreadySolved = cached.state.lastCheck?.verdict === "correct";
        const alreadySkipped = Boolean(
          cached.state.skipped || cached.state.lastCheck?.verdict === "skipped"
        );
        const alreadyDone = alreadySolved || alreadySkipped;
        setSimilarBaseMs(cached.state.durationMs || 0);
        setSimilarElapsedMs(0);
        setIsSimilarPaused(false);
        similarTickStartRef.current = alreadyDone ? null : Date.now();
        setAnnouncement(
          `Similar question ${targetTab.slot} of ${tabsRef.current.length}${tabStatusAccessibleSuffix(
            targetTab.status
          )}`
        );
        onTabActivatedRef.current?.({
          tabId: nextTabId,
          token: targetTab.token,
          isCorrect: alreadyDone,
        });
      } else {
        setSimilarBaseMs(0);
        setSimilarElapsedMs(0);
        setIsSimilarPaused(false);
        similarTickStartRef.current = null;
        void openTokenFromServer(targetTab, { announce: true, focusOnLoad: true });
      }
    },
    [
      flushActiveSimilarDuration,
      isReviewSession,
      openTokenFromServer,
      questionNumber,
    ]
  );

  const openNext = useCallback(async () => {
    if (!drillId || !isUnlockedRef.current || openNextRequestRef.current) return;
    const request = Symbol();
    const targetQuestionKey = questionKeyRef.current;
    openNextRequestRef.current = request;
    setIsOpeningNext(true);
    setOpenNextError(null);
    const isCurrent = () =>
      openNextRequestRef.current === request &&
      questionKeyRef.current === targetQuestionKey &&
      isUnlockedRef.current;
    try {
      await onBeforeFetchVariantRef.current?.();
      if (!isCurrent()) return;
      const res = await fetch("/api/variant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "open-next", drillId, qid: problem.id }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as
        | (OpenApiResponse & { tabs: SimilarTabSummary[]; exhausted: boolean; hasWorkedExamples?: boolean })
        | { exhausted: true; tabs: SimilarTabSummary[]; variant?: undefined; hasWorkedExamples?: boolean };
      if (!isCurrent()) return;
      if (!Array.isArray(data.tabs)) throw new Error("Missing Similar tab summaries");

      setExhausted(data.exhausted);
      if (typeof data.hasWorkedExamples === "boolean") {
        setExampleExhausted(!data.hasWorkedExamples);
      }
      setTabs(data.tabs);
      tabsRef.current = data.tabs;
      const patch: SimilarProgressPatch = { similarSlots: data.tabs.map((t) => t.token) };
      if (data.variant) {
        const built = buildSimilarProblem(data.variant, data.session, data.revealed);
        tabServedAtRef.current[data.token] = data.session.servedAt;
        variantGenerations.current[data.token] = data.session.generation ?? 0;
        tabProblemsRef.current = { ...tabProblemsRef.current, [data.token]: built };
        setTabProblems((prev) => ({ ...prev, [data.token]: built }));
        patch.variantToken = data.token;
        patch.variantRecord = { ...data.session, role: "try" };
        selectTab(slotToTabId(data.slot));
      } else {
        setAnnouncement("No more similar questions");
      }
      onSimilarProgressSyncRef.current?.(patch);
    } catch {
      if (isCurrent()) {
        setOpenNextError("Couldn't open a similar question. Try again.");
        retrySimilarList();
      }
    } finally {
      if (openNextRequestRef.current === request) {
        openNextRequestRef.current = null;
        setIsOpeningNext(false);
      }
    }
  }, [drillId, problem.id, retrySimilarList, selectTab]);

  // Reset per-question state when switching to a different question or cycle.
  useEffect(() => {
    clearListRetryTimer();
    autoRetryCountRef.current = 0;
    fetchedListKeyRef.current = null;
    lastUnlockSignalRef.current = unlockSignal;
    setSelectedTab("q");
    setShowingExample(false);
    setExhausted(false);
    setListReady(false);
    setIsOpeningNext(false);
    setOpenNextError(null);
    openNextRequestRef.current = null;
    setListError(null);
    setIsLoadingList(false);
    setTabProblems({});
    setTabErrors({});
    setLoadingTabToken(null);
    setVariantRevealState({});
    variantRevealStateRef.current = {};
    variantResetEpochRef.current = {};
    variantGenerations.current = {};
    pendingVariantResets.current.clear();
    setExample(null);
    setExampleExhausted(false);
    setExampleError(null);
    setExampleViewedAt(
      problem.state.exampleViewedAt &&
        isInCycle(problem.state.exampleViewedAt, problem.state.cycleStartedAt)
        ? problem.state.exampleViewedAt
        : null
    );
    setSimilarBaseMs(0);
    setSimilarElapsedMs(0);
    setIsSimilarPaused(false);
    similarTickStartRef.current = null;
    if (!isUnlocked) {
      setTabs([]);
      const intent = readUrlTabIntent(isReviewSession);
      if (intent.tabParam !== null || intent.similarParam) {
        syncTabUrlParam("q", isReviewSession);
      }
    } else {
      setTabs(deriveTabStatuses(problem.state));
    }
    return () => {
      clearListRetryTimer();
      openNextRequestRef.current = null;
      flushActiveSimilarDuration();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drillId, problem.id, cycleKey]);

  // Fetch mode=list once unlocked (with bounded backoff + retry on next answer/open).
  useEffect(() => {
    if (!isUnlocked || !drillId) {
      clearListRetryTimer();
      autoRetryCountRef.current = 0;
      fetchedListKeyRef.current = null;
      lastUnlockSignalRef.current = unlockSignal;
      setListError(null);
      setIsLoadingList(false);
      setTabs([]);
      if (selectedTabRef.current !== "q") {
        setSelectedTab("q");
        syncTabUrlParam("q", isReviewSession);
      }
      if (autoOpenSimilar) {
        onAutoOpenSimilarConsumedRef.current?.();
      }
      const intent = readUrlTabIntent(isReviewSession);
      if (intent.tabParam !== null || intent.similarParam) {
        syncTabUrlParam("q", isReviewSession);
      }
      return;
    }

    const listKey = `${drillId}:${problem.id}:${cycleKey}`;
    if (lastUnlockSignalRef.current !== unlockSignal) {
      lastUnlockSignalRef.current = unlockSignal;
      if (autoRetryCountRef.current > 0) {
        // New answer submitted while list was not yet loaded: reset backoff and retry immediately.
        clearListRetryTimer();
        autoRetryCountRef.current = 0;
        fetchedListKeyRef.current = null;
      }
    }

    if (fetchedListKeyRef.current === listKey) {
      return;
    }

    let cancelled = false;
    clearListRetryTimer();
    setIsLoadingList(true);

    const scheduleFailureRetry = () => {
      fetchedListKeyRef.current = null;
      setListError(SIMILAR_LIST_ERROR_MESSAGE);
      autoRetryCountRef.current += 1;
      const delay = getSimilarListRetryDelayMs(autoRetryCountRef.current);
      if (delay !== null && typeof window !== "undefined") {
        listRetryTimerRef.current = window.setTimeout(() => {
          listRetryTimerRef.current = null;
          setListFetchNonce((n) => n + 1);
        }, delay);
      }
    };

    const run = async () => {
      try {
        if (onBeforeFetchVariantRef.current) {
          await onBeforeFetchVariantRef.current();
        }
        if (cancelled) return;
        const qs = new URLSearchParams({
          drillId,
          qid: problem.id,
          mode: "list",
        });
        const res = await fetch(`/api/variant?${qs.toString()}`, {
          cache: "no-store",
        });
        if (cancelled) return;
        if (!res.ok) {
          scheduleFailureRetry();
          return;
        }
        const data = (await res.json()) as ListApiResponse;
        if (cancelled) return;

        if (!data.unlocked || !Array.isArray(data.tabs)) {
          // Client is unlocked but server did not see the unlock yet (e.g. save still landing): retry.
          setTabs([]);
          scheduleFailureRetry();
          return;
        }

        fetchedListKeyRef.current = listKey;
        setExhausted(Boolean(data.exhausted));
        if (typeof data.hasWorkedExamples === "boolean") {
          setExampleExhausted(!data.hasWorkedExamples);
        }
        setListReady(true);
        setListError(null);
        autoRetryCountRef.current = 0;
        setTabs(data.tabs);
        tabsRef.current = data.tabs;
        onSimilarProgressSyncRef.current?.({
          similarSlots: data.tabs.map((t) => t.token),
        });

        // Hydrate WorkedExampleDisclosure if an example was already viewed in this cycle.
        const viewedTs =
          data.exampleViewedAt ??
          (problemStateRef.current.exampleViewedAt &&
          isInCycle(
            problemStateRef.current.exampleViewedAt,
            problemStateRef.current.cycleStartedAt
          )
            ? problemStateRef.current.exampleViewedAt
            : null);
        if (viewedTs) {
          setExampleViewedAt(viewedTs);
          const exQs = new URLSearchParams({
            drillId,
            qid: problem.id,
            mode: "example",
          });
          fetch(`/api/variant?${exQs.toString()}`, { cache: "no-store" })
            .then(async (exRes) => (exRes.ok ? await exRes.json() : null))
            .then((exData: { variant?: WorkedExampleVariant } | null) => {
              if (!cancelled && exData?.variant) {
                setExample(exData.variant);
              }
            })
            .catch(() => {
              // non-blocking
            });
        }

        const intent = readUrlTabIntent(isReviewSession);
        const targetId = resolveInitialTab({
          unlocked: true,
          tabs: data.tabs,
          tabParam: intent.tabParam,
        });
        if (intent.tabParam !== null) {
          if (targetId !== "q") selectTab(targetId);
          else syncTabUrlParam("q", isReviewSession);
        }
      } catch {
        if (!cancelled) {
          scheduleFailureRetry();
        }
      } finally {
        if (!cancelled) {
          setIsLoadingList(false);
        }
      }
    };

    void run();

    return () => {
      cancelled = true;
      clearListRetryTimer();
    };
  }, [
    autoOpenSimilar,
    clearListRetryTimer,
    cycleKey,
    drillId,
    isReviewSession,
    isUnlocked,
    listFetchNonce,
    problem.id,
    selectTab,
    unlockSignal,
  ]);

  // Review & sync and ?similar=1 resume a tab or open the first one on demand.
  useEffect(() => {
    if (!isUnlocked || !listReady || isLoadingList) return;
    const intent = readUrlTabIntent(isReviewSession);
    if (!autoOpenSimilar && !intent.similarParam) return;
    if (autoOpenSimilar) onAutoOpenSimilarConsumedRef.current?.();
    const target = resolveInitialTab({
      unlocked: true,
      tabs: tabsRef.current,
      similarParam: true,
    });
    if (target !== "q") {
      selectTab(target);
    } else {
      syncTabUrlParam("q", isReviewSession);
      if (!exhausted) void openNext();
    }
  }, [autoOpenSimilar, exhausted, isLoadingList, isReviewSession, isUnlocked, listReady, openNext, selectTab]);

  // Run per-similar-tab timer only while on a similar tab, unpaused, loaded, and not solved or skipped.
  const activeSolved = activeSimilarProblem?.state.lastCheck?.verdict === "correct";
  const activeSkipped = Boolean(
    activeSimilarProblem?.state.skipped ||
      activeSimilarProblem?.state.lastCheck?.verdict === "skipped"
  );
  const activeDone = Boolean(activeSolved || activeSkipped);
  const shouldTickSimilar =
    !showingExample &&
    selectedTab !== "q" &&
    Boolean(activeSimilarProblem) &&
    !isSimilarPaused &&
    !activeDone;

  useScreenWakeLock(shouldTickSimilar);

  useEffect(() => {
    if (!shouldTickSimilar) {
      if (similarTickStartRef.current !== null) {
        const delta = Math.max(0, Date.now() - similarTickStartRef.current);
        similarTickStartRef.current = null;
        setSimilarElapsedMs((prev) => prev + delta);
      }
      return;
    }

    similarTickStartRef.current = Date.now();
    const id = window.setInterval(() => {
      if (document.hidden) {
        if (similarTickStartRef.current !== null) {
          const delta = Math.max(0, Date.now() - similarTickStartRef.current);
          similarTickStartRef.current = null;
          setSimilarElapsedMs((prev) => prev + delta);
        }
        return;
      }
      if (similarTickStartRef.current === null) {
        similarTickStartRef.current = Date.now();
        return;
      }
      const now = Date.now();
      const delta = now - similarTickStartRef.current;
      similarTickStartRef.current = now;
      setSimilarElapsedMs((prev) => prev + delta);
    }, 500);

    return () => {
      window.clearInterval(id);
      if (similarTickStartRef.current !== null) {
        const delta = Math.max(0, Date.now() - similarTickStartRef.current);
        similarTickStartRef.current = null;
        setSimilarElapsedMs((prev) => prev + delta);
      }
    };
  }, [shouldTickSimilar, activeSimilarToken]);

  const retryActiveTab = useCallback(() => {
    if (!activeSimilarTab) return;
    void openTokenFromServer(activeSimilarTab, { announce: true, focusOnLoad: true });
  }, [activeSimilarTab, openTokenFromServer]);

  const openWorkedExample = useCallback(async () => {
    if (!drillId || loadingExample) return;
    if (selectedTabRef.current !== "q") {
      flushActiveSimilarDuration();
    }
    if (example) {
      setShowingExample(true);
      setAnnouncement(`Worked example for Question ${questionNumber}`);
      return;
    }
    setLoadingExample(true);
    try {
      if (onBeforeFetchVariantRef.current) {
        await onBeforeFetchVariantRef.current();
      }
      const qs = new URLSearchParams({
        drillId,
        qid: problem.id,
        mode: "example",
      });
      const res = await fetchRevealJson<{
        token: string;
        variant: WorkedExampleVariant;
        exampleViewedAt?: string;
      }>(`/api/variant?${qs.toString()}`, {
        init: { cache: "no-store" },
        logContext: { action: "example", part: "example", drillId, qid: problem.id, isVariant: true },
      });
      if (!res.ok || !res.data?.variant) {
        if (res.status === 404) {
          setExampleExhausted(true);
          setExampleError(null);
          setAnnouncement("No worked examples available for this problem");
        } else {
          setExampleError(res.error || "Couldn't load worked example. Try again.");
        }
        return;
      }
      const data = res.data;

      setExampleExhausted(false);
      setExampleError(null);
      setExample(data.variant);
      const viewedTs = data.exampleViewedAt || new Date().toISOString();
      setExampleViewedAt(viewedTs);
      onExampleViewedRef.current?.(viewedTs);
      retrySimilarList();
      setShowingExample(true);
      setAnnouncement(`Worked example for Question ${questionNumber}`);
    } finally {
      setLoadingExample(false);
    }
  }, [drillId, example, flushActiveSimilarDuration, loadingExample, problem.id, questionNumber, retrySimilarList]);

  const closeWorkedExample = useCallback(() => {
    setShowingExample(false);
    selectTab("q", { selectOriginal: true });
  }, [selectTab]);

  const handleSimilarInputChange = useCallback(
    (val: string) => {
      const tok = activeTokenRef.current;
      if (!tok) return;
      updateTabProblem(tok, (cur) => ({
        ...cur,
        state: {
          ...cur.state,
          userInput: val,
        },
      }));
    },
    [updateTabProblem]
  );

  const handleSimilarCheckAnswer = useCallback(
    async (inputOverride?: string) => {
      const tok = activeTokenRef.current;
      if (!drillId || !tok || pendingVariantResets.current.has(tok)) return;
      const snapProb = tabProblemsRef.current[tok];
      if (!snapProb) return;
      if (isLockedAfterCorrect(snapProb.state, { isVariant: true })) return;
      const targetQuestionKey = questionKeyRef.current;
      const epoch = getVariantResetEpoch(tok);
      const isCurrent = () => questionKeyRef.current === targetQuestionKey && getVariantResetEpoch(tok) === epoch;
      const resolved = (
        inputOverride !== undefined ? inputOverride : snapProb.state.userInput
      ).trim();
      if (!resolved) return;

      const reportCheckError = (message = "Couldn't check that answer right now. Please try again.") => {
        if (!isCurrent()) return;
        updateTabProblem(tok, (existing) => ({
          ...existing,
          state: {
            ...existing.state,
            lastCheck: {
              verdict: "invalid input",
              message,
              components: [],
              diagnostics: [],
            },
          },
        }));
      };

      // Display clock is uncapped; the recorded attempt keeps the 10-minute cap.
      const attemptElapsed = Math.min(
        MAX_ATTEMPT_DURATION_MS,
        similarElapsedRef.current +
          (similarTickStartRef.current !== null
            ? Math.max(0, Date.now() - similarTickStartRef.current)
            : 0)
      );

      try {
        const res = await fetch("/api/check-answer", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            drillId,
            qid: problem.id,
            variantToken: tok,
            generation: variantGenerations.current[tok] ?? 0,
            input: resolved,
            durationMs: attemptElapsed,
          }),
        });
        const raw = (await res.json()) as CheckResult & { error?: string };
        if (!isCurrent()) return;
        if (!res.ok) {
          reportCheckError(res.status < 500
            ? sanitizeCheckMessage("invalid input", raw.message || raw.error)
            : undefined);
          return;
        }

        const calmMsg = sanitizeCheckMessage(raw.verdict, raw.message);
        const checked: CheckResult =
          calmMsg === raw.message ? raw : { ...raw, message: calmMsg };

        // Read post-await latest tab state so mid-check hints or set-up reveals are never lost.
        const latestProb = tabProblemsRef.current[tok];
        if (!latestProb) return;

        const nowIso = new Date().toISOString();
        const { nextProblem, nextRecord, needsSteps, needsDisplay } =
          applySimilarCheckToLatestProblem(
            latestProb,
            resolved,
            checked,
            attemptElapsed,
            nowIso,
            tabServedAtRef.current[tok]
          );
        tabServedAtRef.current[tok] = nextRecord.servedAt;

        if (checked.verdict === "correct") {
          similarTickStartRef.current = null;
        } else if (similarTickStartRef.current !== null) {
          similarTickStartRef.current = Date.now();
        }
        setSimilarBaseMs((prev) => prev + attemptElapsed);
        setSimilarElapsedMs(0);

        updateTabProblem(tok, () => nextProblem);

        const nextStatus: SimilarTabStatus = deriveVariantStatus(
          nextRecord,
          problemStateRef.current.cycleStartedAt
        );
        setTabs((prev) =>
          prev.map((t) => (t.token === tok ? { ...t, status: nextStatus } : t))
        );
        onSimilarProgressSyncRef.current?.({
          variantToken: tok,
          variantRecord: nextRecord,
        });

        // Auto-reveal steps and equation set-up after a correct answer (identical to the real question),
        // without marking the already-solved similar question as assisted.
        if (checked.verdict === "correct") {
          if (needsSteps) {
            setVariantPartState(tok, "steps", { loading: true, error: null });
            const stepsQs = new URLSearchParams({
              drillId,
              qid: problem.id,
              variantToken: tok,
              part: "steps",
              generation: String(variantGenerations.current[tok] ?? 0),
            });
            void fetchRevealJson<{
              steps?: Step[];
              answerDisplay?: string;
              answerPlain?: string;
            }>(`/api/reveal?${stepsQs.toString()}`, {
              logContext: {
                action: "reveal",
                part: "steps",
                drillId,
                qid: problem.id,
                isVariant: true,
              },
              fallbackError: "Couldn't load steps. Try again.",
            }).then((stepsRes) => {
              if (!isCurrent()) return;
              if (!stepsRes.ok || !stepsRes.data) {
                setVariantPartState(tok, "steps", {
                  loading: false,
                  error: stepsRes.error || "Couldn't load steps. Try again.",
                });
                return;
              }
              const data = stepsRes.data;
              updateTabProblem(tok, (cur) => ({
                ...cur,
                steps: Array.isArray(data.steps) ? data.steps : [],
                answerDisplay: data.answerDisplay || data.answerPlain || "",
                answerPlain: data.answerPlain || "",
              }));
              setVariantPartState(tok, "steps", { loading: false, error: null });
            });
          }
          if (needsDisplay) {
            setVariantPartState(tok, "display", { loading: true, error: null });
            const dispQs = new URLSearchParams({
              drillId,
              qid: problem.id,
              variantToken: tok,
              part: "display",
              generation: String(variantGenerations.current[tok] ?? 0),
            });
            void fetchRevealJson<{ display?: string; plainText?: string }>(
              `/api/reveal?${dispQs.toString()}`,
              {
                logContext: {
                  action: "reveal",
                  part: "display",
                  drillId,
                  qid: problem.id,
                  isVariant: true,
                },
                fallbackError: "Couldn't load equation set-up. Try again.",
              }
            ).then((dispRes) => {
              if (!isCurrent()) return;
              if (!dispRes.ok || !dispRes.data) {
                setVariantPartState(tok, "display", {
                  loading: false,
                  error: dispRes.error || "Couldn't load equation set-up. Try again.",
                });
                return;
              }
              const data = dispRes.data;
              updateTabProblem(tok, (cur) => ({
                ...cur,
                ...(typeof data.display === "string"
                  ? { display: data.display }
                  : {}),
                ...(typeof data.plainText === "string"
                  ? { plainText: data.plainText }
                  : {}),
              }));
              setVariantPartState(tok, "display", { loading: false, error: null });
            });
          }
        }
      } catch {
        reportCheckError();
      }
    },
    [drillId, getVariantResetEpoch, problem.id, setVariantPartState, updateTabProblem]
  );

  const syncSimilarHelpStatus = useCallback(
    (
      tok: string,
      baseProb: Problem,
      patch: {
        hintsRevealed?: number;
        setupRevealed?: boolean;
        stepsRevealed?: boolean;
      }
    ) => {
      const servedAt = tabServedAtRef.current[tok] || new Date().toISOString();
      tabServedAtRef.current[tok] = servedAt;
      const nextRecord: VariantSessionRecord = {
        role: "try",
        attempts: baseProb.state.attempts || [],
        hintsRevealed:
          patch.hintsRevealed !== undefined
            ? patch.hintsRevealed
            : baseProb.state.hintsRevealed || 0,
        setupRevealed:
          patch.setupRevealed !== undefined
            ? patch.setupRevealed
            : Boolean(baseProb.state.setupRevealedBeforeAnswer),
        stepsRevealed:
          patch.stepsRevealed !== undefined
            ? patch.stepsRevealed
            : Boolean(baseProb.state.solutionRevealedBeforeAnswer),
        durationMs: baseProb.state.durationMs || 0,
        servedAt,
      };
      const nextStatus = deriveVariantStatus(
        nextRecord,
        problemStateRef.current.cycleStartedAt
      );
      setTabs((prev) =>
        prev.map((t) => (t.token === tok ? { ...t, status: nextStatus } : t))
      );
      onSimilarProgressSyncRef.current?.({
        variantToken: tok,
        variantRecord: nextRecord,
      });
    },
    []
  );

  const handleSimilarHintRevealed = useCallback(async () => {
    const tok = activeTokenRef.current;
    if (!drillId || !tok || pendingVariantResets.current.has(tok)) return;
    const existing = tabProblemsRef.current[tok];
    if (!existing) return;
    if (hasCheckpointHint(existing.checkpointHint)) {
      setVariantPartState(tok, "hint", { loading: false, error: null });
      return;
    }
    if (variantRevealStateRef.current[`${tok}:hint`]?.loading) return;
    const targetQuestionKey = questionKeyRef.current;
    const startEpoch = getVariantResetEpoch(tok);
    setVariantPartState(tok, "hint", { loading: true, error: null });

    try {
      const params = new URLSearchParams({
        drill: drillId,
        q: problem.id,
        variantToken: tok,
        part: "hint",
        generation: String(variantGenerations.current[tok] ?? 0),
        opId: "hint",
      });
      const res = await fetchRevealJson<{ checkpointHint?: string }>(
        `/api/reveal?${params.toString()}`,
        {
          logContext: {
            action: "hint",
            part: "hint",
            drillId,
            qid: problem.id,
            isVariant: true,
          },
          fallbackError: "Couldn't load hint. Try again.",
        }
      );
      if (
        questionKeyRef.current !== targetQuestionKey ||
        getVariantResetEpoch(tok) !== startEpoch
      ) {
        return;
      }
      if (!res.ok || !res.data || !hasCheckpointHint(res.data.checkpointHint)) {
        setVariantPartState(tok, "hint", {
          loading: false,
          error: res.error || "Couldn't load hint. Try again.",
        });
        return;
      }

      // Re-read post-await latest problem so any concurrent check attempt is never overwritten.
      const latest = tabProblemsRef.current[tok];
      if (!latest) return;
      const nowIso = new Date().toISOString();
      const { nextProblem, nextRecord, didIncrement } = applySimilarHintToLatestProblem(
        latest,
        res.data.checkpointHint || "",
        nowIso,
        tabServedAtRef.current[tok]
      );
      tabServedAtRef.current[tok] = nextRecord.servedAt;
      updateTabProblem(tok, () => nextProblem);
      setVariantPartState(tok, "hint", { loading: false, error: null });
      if (didIncrement) {
        const nextStatus = deriveVariantStatus(
          nextRecord,
          problemStateRef.current.cycleStartedAt
        );
        setTabs((prev) =>
          prev.map((t) => (t.token === tok ? { ...t, status: nextStatus } : t))
        );
        onSimilarProgressSyncRef.current?.({
          variantToken: tok,
          variantRecord: nextRecord,
        });
      }
    } catch {
      if (
        questionKeyRef.current === targetQuestionKey &&
        getVariantResetEpoch(tok) === startEpoch
      ) {
        setVariantPartState(tok, "hint", {
          loading: false,
          error: "Couldn't load hint. Try again.",
        });
      }
    }
  }, [drillId, getVariantResetEpoch, problem.id, setVariantPartState, updateTabProblem]);

  const handleSimilarSetupRevealed = useCallback(async () => {
    const tok = activeTokenRef.current;
    if (!drillId || !tok || pendingVariantResets.current.has(tok)) return;
    const existing = tabProblemsRef.current[tok];
    if (!existing) return;
    const hasSubstantive = (existing.state.attempts || []).some((a) =>
      isSubstantiveVerdict(a.verdict)
    );
    if (existing.display || existing.plainText) {
      if (!hasSubstantive && !existing.state.setupRevealedBeforeAnswer) {
        const updated = updateTabProblem(tok, (cur) => ({
          ...cur,
          state: {
            ...cur.state,
            setupRevealedBeforeAnswer: true,
          },
        }));
        if (updated) {
          syncSimilarHelpStatus(tok, updated, { setupRevealed: true });
        }
      }
      setVariantPartState(tok, "display", { loading: false, error: null });
      return;
    }
    if (variantRevealStateRef.current[`${tok}:display`]?.loading) return;

    const targetQuestionKey = questionKeyRef.current;
    const startEpoch = getVariantResetEpoch(tok);
    setVariantPartState(tok, "display", { loading: true, error: null });

    try {
      const qs = new URLSearchParams({
        drillId,
        qid: problem.id,
        variantToken: tok,
        part: "display",
        generation: String(variantGenerations.current[tok] ?? 0),
      });
      const res = await fetchRevealJson<{ display?: string; plainText?: string }>(
        `/api/reveal?${qs.toString()}`,
        {
          logContext: {
            action: "reveal",
            part: "display",
            drillId,
            qid: problem.id,
            isVariant: true,
          },
          fallbackError: "Couldn't load equation set-up. Try again.",
        }
      );
      if (
        questionKeyRef.current !== targetQuestionKey ||
        getVariantResetEpoch(tok) !== startEpoch
      ) {
        return;
      }
      const hasContent = Boolean(
        res.data &&
          (typeof res.data.display === "string" || typeof res.data.plainText === "string") &&
          (res.data.display || res.data.plainText)
      );
      if (!res.ok || !hasContent || !res.data) {
        setVariantPartState(tok, "display", {
          loading: false,
          error: res.error || "Couldn't load equation set-up. Try again.",
        });
        return;
      }
      const data = res.data;
      const latest = tabProblemsRef.current[tok];
      if (!latest) return;
      const latestSubstantive = (latest.state.attempts || []).some((a) =>
        isSubstantiveVerdict(a.verdict)
      );
      const shouldMarkSetup = !latestSubstantive && !latest.state.setupRevealedBeforeAnswer;
      const updated = updateTabProblem(tok, (cur) => ({
        ...cur,
        ...(typeof data.display === "string" ? { display: data.display } : {}),
        ...(typeof data.plainText === "string" ? { plainText: data.plainText } : {}),
        ...(shouldMarkSetup
          ? {
              state: {
                ...cur.state,
                setupRevealedBeforeAnswer: true,
              },
            }
          : {}),
      }));
      if (updated && shouldMarkSetup) {
        syncSimilarHelpStatus(tok, updated, { setupRevealed: true });
      }
      setVariantPartState(tok, "display", { loading: false, error: null });
    } catch {
      if (
        questionKeyRef.current === targetQuestionKey &&
        getVariantResetEpoch(tok) === startEpoch
      ) {
        setVariantPartState(tok, "display", {
          loading: false,
          error: "Couldn't load equation set-up. Try again.",
        });
      }
    }
  }, [drillId, getVariantResetEpoch, problem.id, setVariantPartState, syncSimilarHelpStatus, updateTabProblem]);

  const revealSimilarSteps = useCallback(async (tok: string | null) => {
    if (!drillId || !tok || pendingVariantResets.current.has(tok)) return;
    const existing = tabProblemsRef.current[tok];
    if (!existing) return;
    const needsFetchSteps = !existing.steps || existing.steps.length === 0;
    if (variantRevealStateRef.current[`${tok}:steps`]?.loading) return;

    const targetQuestionKey = questionKeyRef.current;
    const startEpoch = getVariantResetEpoch(tok);
    setVariantPartState(tok, "steps", { loading: true, error: null });

    try {
      const { stepsPatch, error } = await executeSimilarStepsReveal({
        drillId,
        qid: problem.id,
        token: tok,
        existing,
        generation: variantGenerations.current[tok] ?? 0,
        isCurrent: () => questionKeyRef.current === targetQuestionKey &&
          getVariantResetEpoch(tok) === startEpoch,
      });
      if (
        questionKeyRef.current !== targetQuestionKey ||
        getVariantResetEpoch(tok) !== startEpoch
      ) {
        return;
      }
      if (error || (needsFetchSteps && !stepsPatch)) {
        setVariantPartState(tok, "steps", {
          loading: false,
          error: error || "Couldn't load steps. Try again.",
        });
        return;
      }
      const latest = tabProblemsRef.current[tok];
      if (!latest) return;
      const shouldPersist = shouldPersistVariantStepsReveal(latest);
      const updated = updateTabProblem(tok, (cur) => ({
        ...cur,
        ...(stepsPatch
          ? {
              steps: stepsPatch.steps,
              answerDisplay: stepsPatch.answerDisplay,
              answerPlain: stepsPatch.answerPlain,
            }
          : {}),
        ...(shouldPersist
          ? {
              state: {
                ...cur.state,
                solutionRevealedBeforeAnswer: true,
              },
            }
          : {}),
      }));
      if (updated && shouldPersist) {
        syncSimilarHelpStatus(tok, updated, { stepsRevealed: true });
      }
      setVariantPartState(tok, "steps", { loading: false, error: null });
    } catch {
      if (
        questionKeyRef.current === targetQuestionKey &&
        getVariantResetEpoch(tok) === startEpoch
      ) {
        setVariantPartState(tok, "steps", {
          loading: false,
          error: "Couldn't load steps. Try again.",
        });
      }
    }
  }, [drillId, getVariantResetEpoch, problem.id, setVariantPartState, syncSimilarHelpStatus, updateTabProblem]);

  const handleSimilarSolutionRevealed = useCallback(
    () => revealSimilarSteps(activeTokenRef.current), [revealSimilarSteps]
  );

  const handleSimilarSkip = useCallback(
    async (opts: SkipOptions = {}) => {
      const tok = activeTokenRef.current;
      if (!drillId || !tok || pendingVariantResets.current.has(tok)) return;
      const snapProb = tabProblemsRef.current[tok];
      if (!snapProb) return;
      if (isLockedAfterCorrect(snapProb.state, { isVariant: true })) return;
      const targetQuestionKey = questionKeyRef.current;
      const epoch = getVariantResetEpoch(tok);
      const isCurrent = () => questionKeyRef.current === targetQuestionKey && getVariantResetEpoch(tok) === epoch;
      // Display clock is uncapped; the recorded attempt keeps the 10-minute cap.
      const attemptElapsed = Math.min(
        MAX_ATTEMPT_DURATION_MS,
        similarElapsedRef.current +
          (similarTickStartRef.current !== null
            ? Math.max(0, Date.now() - similarTickStartRef.current)
            : 0)
      );
      const countHint = Boolean(opts.countHint);

      try {
        const res = await fetch("/api/variant", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            drillId,
            qid: problem.id,
            variantToken: tok,
            generation: variantGenerations.current[tok] ?? 0,
            action: "skip",
            input: snapProb.state.userInput,
            durationMs: attemptElapsed,
            countHint,
          }),
        });
        if (!res.ok || !isCurrent()) return;
        const data = (await res.json()) as { ts?: string };
        if (!isCurrent()) return;

        const latestProb = tabProblemsRef.current[tok];
        if (!latestProb) return;
        const nowIso = data.ts || new Date().toISOString();
        const { nextProblem, nextRecord, needsSteps, needsDisplay } =
          applySimilarSkipToLatestProblem(
            latestProb,
            latestProb.state.userInput,
            attemptElapsed,
            countHint,
            nowIso,
            tabServedAtRef.current[tok]
          );
        tabServedAtRef.current[tok] = nextRecord.servedAt;
        similarTickStartRef.current = null;
        setSimilarBaseMs((prev) => prev + attemptElapsed);
        setSimilarElapsedMs(0);

        updateTabProblem(tok, () => nextProblem);
        const nextStatus: SimilarTabStatus = deriveVariantStatus(
          nextRecord,
          problemStateRef.current.cycleStartedAt
        );
        setTabs((prev) =>
          prev.map((t) => (t.token === tok ? { ...t, status: nextStatus } : t))
        );
        onSimilarProgressSyncRef.current?.({
          variantToken: tok,
          variantRecord: nextRecord,
        });

        if (!isReviewSession) {
          if (needsSteps) void revealSimilarSteps(tok);
          if (needsDisplay) {
            setVariantPartState(tok, "display", { loading: true, error: null });
            const dispQs = new URLSearchParams({
              drillId,
              qid: problem.id,
              variantToken: tok,
              part: "display",
              generation: String(variantGenerations.current[tok] ?? 0),
            });
            void fetchRevealJson<{ display?: string; plainText?: string }>(
              `/api/reveal?${dispQs.toString()}`,
              {
                logContext: {
                  action: "reveal",
                  part: "display",
                  drillId,
                  qid: problem.id,
                  isVariant: true,
                },
                fallbackError: "Couldn't load equation set-up. Try again.",
              }
            ).then((dispRes) => {
              if (!isCurrent()) return;
              if (!dispRes.ok || !dispRes.data) {
                setVariantPartState(tok, "display", {
                  loading: false,
                  error: dispRes.error || "Couldn't load equation set-up. Try again.",
                });
                return;
              }
              const dispData = dispRes.data;
              updateTabProblem(tok, (cur) => ({
                ...cur,
                ...(typeof dispData.display === "string" ? { display: dispData.display } : {}),
                ...(typeof dispData.plainText === "string"
                  ? { plainText: dispData.plainText }
                  : {}),
              }));
              setVariantPartState(tok, "display", { loading: false, error: null });
            });
          }
        }
      } catch {
        // ignore transient error
      }
    },
    [drillId, getVariantResetEpoch, isReviewSession, problem.id, revealSimilarSteps, setVariantPartState, updateTabProblem]
  );

  const buildVariantRecordSnapshot = useCallback(
    (tok: string, prob: Problem, selfScoreOverride?: 1 | 0.5 | 0 | null): VariantSessionRecord => {
      const servedAt = tabServedAtRef.current[tok] || new Date().toISOString();
      tabServedAtRef.current[tok] = servedAt;
      const effectiveSelfScore =
        selfScoreOverride !== undefined
          ? selfScoreOverride
          : typeof prob.state.score === "number"
            ? (prob.state.score as 1 | 0.5 | 0)
            : undefined;
      return {
        role: "try",
        attempts: prob.state.attempts || [],
        hintsRevealed: prob.state.hintsRevealed || 0,
        setupRevealed: Boolean(prob.state.setupRevealedBeforeAnswer),
        stepsRevealed: Boolean(prob.state.solutionRevealedBeforeAnswer),
        durationMs: prob.state.durationMs || 0,
        servedAt,
        ...(typeof prob.state.divergedStep === "number"
          ? { divergedStep: prob.state.divergedStep }
          : {}),
        ...(typeof effectiveSelfScore === "number" ? { selfScore: effectiveSelfScore } : {}),
        ...(prob.state.mistakes.length > 0 ? { mistakes: prob.state.mistakes } : {}),
        ...(prob.state.mistakeNote ? { mistakeNote: prob.state.mistakeNote } : {}),
        ...(prob.state.revisitNote ? { revisitNote: prob.state.revisitNote } : {}),
      };
    },
    []
  );

  const handleSimilarMarkDivergedStep = useCallback(
    (stepIdx: number) => {
      const tok = activeTokenRef.current;
      if (!drillId || !tok) return;
      const updated = updateTabProblem(tok, (cur) => ({
        ...cur,
        state: applyDivergedStep(cur, stepIdx),
      }));
      if (!updated) return;
      onSimilarProgressSyncRef.current?.({
        variantToken: tok,
        variantRecord: buildVariantRecordSnapshot(tok, updated),
      });
      void fetch("/api/variant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          drillId,
          qid: problem.id,
          variantToken: tok,
          action: "diverged-step",
          generation: variantGenerations.current[tok] ?? 0,
          stepIdx,
        }),
      }).catch(() => {
        // non-blocking
      });
    },
    [buildVariantRecordSnapshot, drillId, problem.id, updateTabProblem]
  );

  const handleSimilarSetScore = useCallback(
    (score: number | null) => {
      const tok = activeTokenRef.current;
      if (!drillId || !tok) return;
      const updated = updateTabProblem(tok, (cur) => ({
        ...cur,
        state: applySelfScore(cur.state, score, { isVariant: true }),
      }));
      if (!updated) return;
      const nextSelfScore =
        typeof updated.state.score === "number" ? (updated.state.score as 1 | 0.5 | 0) : null;
      const nextRecord = buildVariantRecordSnapshot(tok, updated, nextSelfScore);
      const nextStatus = deriveVariantStatus(nextRecord, problemStateRef.current.cycleStartedAt);
      setTabs((prev) =>
        prev.map((t) => (t.token === tok ? { ...t, status: nextStatus } : t))
      );
      onSimilarProgressSyncRef.current?.({
        variantToken: tok,
        variantRecord: nextRecord,
      });
      void fetch("/api/variant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          drillId,
          qid: problem.id,
          variantToken: tok,
          action: "self-score",
          generation: variantGenerations.current[tok] ?? 0,
          score,
        }),
      }).catch(() => {
        // non-blocking
      });
    },
    [buildVariantRecordSnapshot, drillId, problem.id, updateTabProblem]
  );

  const handleSimilarToggleMistakeTag = useCallback(
    (tagId: string) => {
      const tok = activeTokenRef.current;
      if (!drillId || !tok || tagId === "concept-gap") return;
      const updated = updateTabProblem(tok, (cur) => ({
        ...cur,
        state: toggleMistakeTag(cur.state, tagId),
      }));
      if (!updated) return;
      onSimilarProgressSyncRef.current?.({
        variantToken: tok,
        variantRecord: buildVariantRecordSnapshot(tok, updated),
      });
      void fetch("/api/variant", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          drillId,
          qid: problem.id,
          variantToken: tok,
          action: "toggle-mistake",
          generation: variantGenerations.current[tok] ?? 0,
          tag: tagId,
        }),
      }).catch(() => {
        // non-blocking
      });
    },
    [buildVariantRecordSnapshot, drillId, problem.id, updateTabProblem]
  );

  const scheduleSimilarNoteSave = useCallback(
    (tok: string, field: "mistakeNote" | "revisitNote", value: string) => {
      if (!drillId) return;
      const generation = variantGenerations.current[tok] ?? 0;
      const existing = pendingNotePayloadRef.current[tok];
      // A note queued before a Reset belongs to the older generation; never merge it into a new one.
      const prev = existing && existing.generation === generation
        ? existing
        : { drillId, qid: problem.id, generation };
      pendingNotePayloadRef.current[tok] = { ...prev, [field]: value };
      const existingTimer = noteTimersRef.current[tok];
      if (existingTimer !== undefined && typeof window !== "undefined") {
        window.clearTimeout(existingTimer);
      }
      if (typeof window !== "undefined") {
        noteTimersRef.current[tok] = window.setTimeout(() => {
          delete noteTimersRef.current[tok];
          flushPendingSimilarNote(tok);
        }, 300);
      } else {
        flushPendingSimilarNote(tok);
      }
    },
    [drillId, flushPendingSimilarNote, problem.id]
  );

  const handleSimilarMistakeNoteChange = useCallback(
    (note: string) => {
      const tok = activeTokenRef.current;
      if (!drillId || !tok) return;
      const updated = updateTabProblem(tok, (cur) => ({
        ...cur,
        state: { ...cur.state, mistakeNote: note },
      }));
      if (!updated) return;
      onSimilarProgressSyncRef.current?.({
        variantToken: tok,
        variantRecord: buildVariantRecordSnapshot(tok, updated),
      });
      scheduleSimilarNoteSave(tok, "mistakeNote", note);
    },
    [buildVariantRecordSnapshot, drillId, scheduleSimilarNoteSave, updateTabProblem]
  );

  const handleSimilarRevisitNoteChange = useCallback(
    (note: string) => {
      const tok = activeTokenRef.current;
      if (!drillId || !tok) return;
      const updated = updateTabProblem(tok, (cur) => ({
        ...cur,
        state: { ...cur.state, revisitNote: note },
      }));
      if (!updated) return;
      onSimilarProgressSyncRef.current?.({
        variantToken: tok,
        variantRecord: buildVariantRecordSnapshot(tok, updated),
      });
      scheduleSimilarNoteSave(tok, "revisitNote", note);
    },
    [buildVariantRecordSnapshot, drillId, scheduleSimilarNoteSave, updateTabProblem]
  );

  const handleSimilarReset = useCallback(async () => {
    const tok = activeTokenRef.current;
    if (!drillId || !tok || pendingVariantResets.current.has(tok)) return;
    const request = Symbol();
    pendingVariantResets.current.set(tok, request);
    const question = questionKeyRef.current;
    const generation = variantGenerations.current[tok] ?? 0;
    // A retry of the same Reset (lost reply) reuses its ID, so the server replays the committed generation.
    const resetKey = `${tok}:${generation}`;
    const resetOperationId = (resetOperationIds.current[resetKey] ??= `reset-${crypto.randomUUID()}`);
    variantResetEpochRef.current[tok] = (variantResetEpochRef.current[tok] || 0) + 1;
    for (const part of ["hint", "display", "steps"] as const) {
      setVariantPartState(tok, part, { loading: false, error: null });
    }
    const result = await fetchRevealJson<{ generation?: number }>("/api/variant", {
      init: {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          drillId, qid: problem.id, variantToken: tok, action: "reset", generation, operationId: resetOperationId,
        }),
      },
    });
    if (questionKeyRef.current !== question || pendingVariantResets.current.get(tok) !== request) return;
    pendingVariantResets.current.delete(tok);
    if (!result.ok) {
      const tab = tabsRef.current.find((entry) => entry.token === tok);
      if (tab) void openTokenFromServer(tab);
      return;
    }
    delete resetOperationIds.current[resetKey];
    variantGenerations.current[tok] = result.data?.generation ?? generation + 1;
    if (noteTimersRef.current[tok] !== undefined && typeof window !== "undefined") {
      window.clearTimeout(noteTimersRef.current[tok]);
      delete noteTimersRef.current[tok];
    }
    delete pendingNotePayloadRef.current[tok];
    setSimilarBaseMs(0);
    setSimilarElapsedMs(0);
    setIsSimilarPaused(false);
    similarTickStartRef.current = Date.now();
    updateTabProblem(tok, (cur) => {
      const cleaned = { ...cur };
      delete cleaned.display;
      delete cleaned.plainText;
      delete cleaned.steps;
      delete cleaned.answerDisplay;
      delete cleaned.answerPlain;
      cleaned.checkpointHint = "";
      return {
        ...cleaned,
        state: {
          userInput: "",
          score: null,
          divergedStep: null,
          mistakes: [],
          mistakeNote: "",
          revisitNote: "",
          skipped: false,
          lastCheck: null,
          attempts: [],
          hintsRevealed: 0,
          setupRevealedBeforeAnswer: false,
          solutionRevealedBeforeAnswer: false,
          durationMs: 0,
        },
      };
    });
    setTabs((prev) =>
      prev.map((t) => (t.token === tok ? { ...t, status: "untried" } : t))
    );
    onSimilarProgressSyncRef.current?.({
      variantToken: tok,
      variantRecord: {
        role: "try",
        attempts: [],
        hintsRevealed: 0,
        setupRevealed: false,
        stepsRevealed: false,
        durationMs: 0,
        servedAt: tabServedAtRef.current[tok] || new Date().toISOString(),
      },
    });
  }, [drillId, openTokenFromServer, problem.id, setVariantPartState, updateTabProblem]);

  const resetAllVariantUi = useCallback(() => {
    clearListRetryTimer();
    autoRetryCountRef.current = 0;
    fetchedListKeyRef.current = null;
    tabProblemsRef.current = {};
    tabServedAtRef.current = {};
    setSelectedTab("q");
    setShowingExample(false);
    setExhausted(false);
    setListReady(false);
    setIsOpeningNext(false);
    setOpenNextError(null);
    openNextRequestRef.current = null;
    setListError(null);
    setIsLoadingList(false);
    setTabs([]);
    setTabProblems({});
    setTabErrors({});
    setLoadingTabToken(null);
    setExample(null);
    setExampleViewedAt(null);
    setLoadingExample(false);
    setExampleExhausted(false);
    setExampleError(null);
    setVariantRevealState({});
    variantRevealStateRef.current = {};
    variantResetEpochRef.current = {};
    variantGenerations.current = {};
    pendingVariantResets.current.clear();
    setSimilarBaseMs(0);
    setSimilarElapsedMs(0);
    setIsSimilarPaused(false);
    similarTickStartRef.current = null;
    syncTabUrlParam("q", isReviewSession);
  }, [clearListRetryTimer, isReviewSession]);

  return {
    isUnlocked,
    exhausted,
    listError,
    isLoadingList: isUnlocked && (isLoadingList || (!listReady && !listError)),
    isOpeningNext,
    openNextError,
    openNext,
    selectedTab,
    tabs,
    activeSimilarTab,
    activeSimilarToken,
    activeSimilarProblem,
    activeSimilarGeneration: activeSimilarToken ? variantGenerations.current[activeSimilarToken] : undefined,
    isLoadingActiveTab: Boolean(
      activeSimilarToken && loadingTabToken === activeSimilarToken
    ),
    activeTabError: activeSimilarToken ? tabErrors[activeSimilarToken] ?? null : null,
    showingExample,
    example,
    exampleViewedAt,
    loadingExample,
    exampleExhausted,
    exampleError,
    loadingHint: activeSimilarToken
      ? Boolean(variantRevealState[`${activeSimilarToken}:hint`]?.loading)
      : false,
    hintError: activeSimilarToken
      ? variantRevealState[`${activeSimilarToken}:hint`]?.error ?? null
      : null,
    loadingSetup: activeSimilarToken
      ? Boolean(variantRevealState[`${activeSimilarToken}:display`]?.loading)
      : false,
    setupError: activeSimilarToken
      ? variantRevealState[`${activeSimilarToken}:display`]?.error ?? null
      : null,
    loadingSteps: activeSimilarToken
      ? Boolean(variantRevealState[`${activeSimilarToken}:steps`]?.loading)
      : false,
    stepsError: activeSimilarToken
      ? variantRevealState[`${activeSimilarToken}:steps`]?.error ?? null
      : null,
    announcement,
    similarTimerMs: similarBaseMs + similarElapsedMs,
    isSimilarPaused,
    toggleSimilarPaused: () => {
      if (activeDone) return;
      setIsSimilarPaused((prev) => !prev);
    },
    selectTab,
    retrySimilarList,
    retryActiveTab,
    openWorkedExample,
    closeWorkedExample,
    handleSimilarInputChange,
    handleSimilarCheckAnswer,
    handleSimilarSkip,
    handleSimilarMarkDivergedStep,
    handleSimilarSetScore,
    handleSimilarToggleMistakeTag,
    handleSimilarMistakeNoteChange,
    handleSimilarRevisitNoteChange,
    handleSimilarHintRevealed,
    handleSimilarSetupRevealed,
    handleSimilarSolutionRevealed,
    handleSimilarReset,
    resetAllVariantUi,
  };
}
