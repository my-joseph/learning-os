"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { DrillDocument, Problem, CheckResult, ProblemState, TestRunReport, VariantSessionRecord } from "@/types/drill";
import { getProblemCycles, readSavedPracticeDrill, sendPracticeActionDetailed, waitForPracticeAction, type PracticeAction } from "@/lib/practiceActions";
import { fetchRevealJson, needsPracticeRecovery, REVEAL_TIMEOUT_MS, getRevealTotalTimeoutMs, withDeadline } from "@/lib/revealClient";
import { plainTitle } from "@/lib/titleText";
import {
  applyCheckResult,
  applySkip,
  applyTestReport,
  applyDivergedStep,
  resetDrillForRetry,
  resetProblemForRetry,
  toggleMistakeTag,
} from "@/lib/applyCheckResult";
import {
  hasSubstantiveAttempt,
  isSubstantiveVerdict,
  isTimestampInCycle,
  sanitizeCheckMessage,
} from "@/lib/reviewGuard";
import {
  applySelfScore,
  isLockedAfterCorrect,
} from "@/lib/scoring";
import {
  addDisplayOffset,
  createTelemetryTimerState,
  setActiveProblem,
  setVisibility,
  pauseTimer,
  resumeTimer,
  consumeAttempt,
  resetProblemTimer,
  resetQuestionTimer,
  setQuestionDisplayMs,
  setProblemLocked,
  stopProblemTimer,
  hasPersistedTimerCycle,
  reconcileServerDurationMs,
  getAttemptElapsedMs,
  getAttemptRawElapsedMs,
  TelemetryTimerState,
} from "@/lib/telemetryTimer";
import { restoreStoredTimer, saveTimerSnapshot } from "@/lib/timerPersistence";
import { labToDrillDocument, type LabDetailResponse } from "@/lib/labModel";
import { stepStudyPosition } from "@/lib/pagination";
import { findProblemIndex, isLabId } from "@/lib/routes";
import { SkipOptions, StatusMessage, ViewMode } from "./types";
import { useScreenWakeLock } from "./useScreenWakeLock";

export type RevealPart = "steps" | "display" | "solution";

export function isQuestionTimerEditBlocked(
  prob: { state: ProblemState } | undefined,
  probId: string,
  timerInFlight: ReadonlySet<string>,
  inFlightAttempts: ReadonlyMap<string, unknown>
): boolean {
  return (
    !prob ||
    timerInFlight.has(probId) ||
    inFlightAttempts.has(probId)
  );
}

/** Normalize a freshly loaded drill document with default problem state fields while preserving saved telemetry. */
export function normalizeLoadedDrillDoc(doc: DrillDocument): DrillDocument {
  return {
    ...doc,
    problems: (doc.problems || []).map((p) => ({
      ...p,
      state: {
        // Keep every saved field (attempts, hintsRevealed, durationMs, setupRevealedBeforeAnswer, ...)
        ...p.state,
        userInput: p.state?.userInput || "",
        userCode: p.state?.userCode || p.starterCode || p.codeSnippet || "",
        score: p.state?.score ?? null,
        divergedStep: p.state?.divergedStep ?? null,
        mistakes: p.state?.mistakes || [],
        mistakeNote: p.state?.mistakeNote || "",
        skipped: p.state?.skipped || false,
        lastCheck: p.state?.lastCheck || null,
        lastTestReport: p.state?.lastTestReport || null,
      },
    })),
  };
}

/** Merge a revealed problem patch (`steps`, `display`, `solutionCode`) into the active drill document if drillId (and optional cycleStartedAt) still match. */
export function mergeRevealedPatchIntoDrill(
  prev: DrillDocument | null,
  drillId: string,
  probId: string,
  patch: Partial<Problem>,
  expectedCycleStartedAt?: string | null
): DrillDocument | null {
  if (!prev || prev.drillId !== drillId || Object.keys(patch).length === 0) {
    return prev;
  }
  let changed = false;
  const problems = prev.problems.map((p) => {
    if (p.id !== probId) return p;
    if (
      expectedCycleStartedAt !== undefined &&
      (p.state.cycleStartedAt ?? null) !== expectedCycleStartedAt
    ) {
      return p;
    }
    changed = true;
    return { ...p, ...patch };
  });
  return changed ? { ...prev, problems } : prev;
}

/** Same drill -> the latest in-memory document wins over any older snapshot a caller holds. */
export function pickLatestDocForSave(latest: DrillDocument | null, doc: DrillDocument): DrillDocument {
  return latest && latest.drillId === doc.drillId ? latest : doc;
}

export interface SaveAndRevealOutcome {
  patch: Partial<Problem>;
  errors: Partial<Record<RevealPart, string>>;
  timedOut: boolean;
  cycleChanged?: boolean;
}

/** Save updated progress and fetch each requested `/api/reveal` part with a bounded timeout and structured per-part errors. */
export async function executeSaveAndRevealDetailed(
  updatedDoc: DrillDocument,
  probId: string,
  parts: RevealPart[],
  fetchFn: typeof fetch = fetch,
  saveFn?: (doc: DrillDocument) => Promise<boolean>,
  timeoutMs: number = REVEAL_TIMEOUT_MS,
  isCurrent: () => boolean = () => true,
): Promise<SaveAndRevealOutcome> {
  try {
    if (saveFn) {
      // The save queue has no overall deadline (each request is limited to 15 s, but requests queue); a slow save must not hold the spinner.
      await withDeadline(saveFn(updatedDoc), timeoutMs, false);
    } else {
      await fetchRevealJson("/api/save-state", {
        init: {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(updatedDoc),
        },
        fetchFn,
        timeoutMs,
      });
    }
  } catch {
    // ignore transient save error
  }
  const patch: Partial<Problem> = {};
  const errors: Partial<Record<RevealPart, string>> = {};
  let timedOut = false;
  let cycleChanged = false;
  const cycle = updatedDoc.problems.find((p) => p.id === probId)?.state.cycleStartedAt ?? "";
  for (const part of parts) {
    if (!isCurrent()) break;
    const res = await fetchRevealJson<{
      steps?: Problem["steps"];
      answerDisplay?: string;
      answerPlain?: string;
      display?: string;
      plainText?: string;
      solutionCode?: string;
    }>(
      `/api/reveal?drill=${encodeURIComponent(updatedDoc.drillId)}&q=${encodeURIComponent(probId)}&part=${part}&cycleStartedAt=${encodeURIComponent(cycle)}`,
      {
        fetchFn,
        timeoutMs,
        logContext: {
          action: "reveal",
          part,
          drillId: updatedDoc.drillId,
          qid: probId,
        },
        fallbackError:
          part === "display"
            ? "Couldn't load equation set-up. Try again."
            : part === "steps"
              ? "Couldn't load steps. Try again."
              : "Couldn't load solution. Try again.",
      }
    );
    if (!res.ok || !res.data) {
      errors[part] =
        res.error ||
        (part === "display"
          ? "Couldn't load equation set-up. Try again."
          : "Couldn't load steps. Try again.");
      if (res.timedOut) timedOut = true;
      if (res.cycleChanged) cycleChanged = true;
      continue;
    }
    const data = res.data;
    if (part === "steps") {
      if (Array.isArray(data.steps)) patch.steps = data.steps;
      if (typeof data.answerDisplay === "string") patch.answerDisplay = data.answerDisplay;
      if (typeof data.answerPlain === "string") patch.answerPlain = data.answerPlain;
    } else if (part === "display") {
      if (typeof data.display === "string") patch.display = data.display;
      if (typeof data.plainText === "string") patch.plainText = data.plainText;
    } else if (part === "solution") {
      if (typeof data.solutionCode === "string") patch.solutionCode = data.solutionCode;
    }
  }
  return { patch, errors, timedOut, ...(cycleChanged ? { cycleChanged } : {}) };
}

/** Save updated progress (via the ordered save queue when supplied) and fetch each requested `/api/reveal` part, returning the problem patch. */
export async function executeSaveAndReveal(
  updatedDoc: DrillDocument,
  probId: string,
  parts: RevealPart[],
  fetchFn: typeof fetch = fetch,
  saveFn?: (doc: DrillDocument) => Promise<boolean>,
  timeoutMs: number = REVEAL_TIMEOUT_MS
): Promise<Partial<Problem>> {
  const { patch } = await executeSaveAndRevealDetailed(
    updatedDoc,
    probId,
    parts,
    fetchFn,
    saveFn,
    timeoutMs
  );
  return patch;
}

/** Pure transition for recording a PRG test run report, test run history, and canonical score in one atomic update. */
export function computeTestRunTransition(
  currentDrill: DrillDocument,
  probId: string,
  report: TestRunReport,
  _score?: number | null,
  nowIso: string = new Date().toISOString()
): DrillDocument | null {
  const exists = currentDrill.problems.some((p) => p.id === probId);
  if (!exists) return null;
  return {
    ...currentDrill,
    problems: currentDrill.problems.map((p) => p.id === probId
      ? { ...p, state: applyTestReport(p.state, report, report.ts || nowIso) }
      : p),
  };
}

/** Pure transition when the learner opens a checkpoint hint before answering correctly in the current cycle. */
export function computeHintRevealTransition(
  currentDrill: DrillDocument,
  probId: string
): DrillDocument | null {
  const target = currentDrill.problems.find((p) => p.id === probId);
  if (!target) return null;
  if (isLockedAfterCorrect(target.state)) return null;
  const cycleStartedAt = target.state.cycleStartedAt;
  const nowIso = new Date().toISOString();
  const revealTs =
    cycleStartedAt && !isTimestampInCycle(nowIso, cycleStartedAt) ? cycleStartedAt : nowIso;
  return {
    ...currentDrill,
    problems: currentDrill.problems.map((p) =>
      p.id === probId
        ? {
            ...p,
            state: {
              ...p.state,
              hintsRevealed: (p.state.hintsRevealed || 0) + 1,
              ...(cycleStartedAt ? { reviewHintRevealedAt: revealTs } : {}),
            },
          }
        : p
    ),
  };
}

/** Pure transition for checking an answer: consumes attempt timer, updates problem state, and selects parts to reveal. */
export function computeCheckAnswerTransition(
  currentDrill: DrillDocument,
  probId: string,
  inputVal: string,
  rawResult: CheckResult,
  timerState: TelemetryTimerState,
  now: number,
  settledInFlightDurationMs?: number
): {
  updatedDoc: DrillDocument;
  nextTimerState: TelemetryTimerState;
  result: CheckResult;
  partsToReveal: Array<"steps" | "display">;
} | null {
  const p = currentDrill.problems.find((item) => item.id === probId);
  if (!p) return null;
  if (rawResult.verdict !== "skipped" && isLockedAfterCorrect(p.state)) return null;

  const calmMessage = sanitizeCheckMessage(rawResult.verdict, rawResult.message);
  const result: CheckResult =
    calmMessage === rawResult.message
      ? rawResult
      : { ...rawResult, message: calmMessage };

  // When a question-timer reset happened while this check was in flight, keep the post-reset clock
  // untouched and shift displayOffsetMs by the pre-reset duration the server just recorded.
  const { durationMs, hintsRevealed, nextState } =
    settledInFlightDurationMs !== undefined
      ? {
          durationMs: settledInFlightDurationMs,
          hintsRevealed: 0,
          nextState: addDisplayOffset(timerState, probId, settledInFlightDurationMs),
        }
      : consumeAttempt(timerState, probId, now);
  const hintsCount = hintsRevealed + (p.state?.hintsRevealed || 0);

  let locked = false;
  const updatedProblems = currentDrill.problems.map((prob) => {
    if (prob.id !== probId) return prob;
    const state = applyCheckResult(prob, inputVal, result, currentDrill.mistakeTags || [], {
      durationMs,
      hintsRevealed: hintsCount,
      ts: result.ts,
    });
    locked = isLockedAfterCorrect(state);
    return { ...prob, state };
  });

  const updatedDoc: DrillDocument = {
    ...currentDrill,
    problems: updatedProblems,
  };

  const partsToReveal: Array<"steps" | "display"> = [];
  if (isSubstantiveVerdict(result.verdict)) {
    partsToReveal.push("steps");
    if (p.hasSetup && !p.display && !p.plainText) {
      partsToReveal.push("display");
    }
  }

  return {
    updatedDoc,
    // A correct answer locks the problem: its clock stops at the recorded time and stays stopped.
    nextTimerState: locked ? stopProblemTimer(nextState, probId) : nextState,
    result,
    partsToReveal,
  };
}

/** Pure transition when the learner opens the equation set-up disclosure. */
export function computeSetupRevealTransition(
  currentDrill: DrillDocument,
  probId: string
): {
  updatedDoc: DrillDocument;
  shouldMarkAssisted: boolean;
  partsToReveal: Array<"display">;
} | null {
  const target = currentDrill.problems.find((p) => p.id === probId);
  if (!target) return null;
  const cycleStartedAt = target.state.cycleStartedAt;
  const alreadyRevealedInCycle = cycleStartedAt
    ? Boolean(
        target.state.reviewSetupRevealedAt &&
          isTimestampInCycle(target.state.reviewSetupRevealedAt, cycleStartedAt)
      )
    : Boolean(target.state.setupRevealedBeforeAnswer);
  const shouldMarkAssisted = !hasSubstantiveAttempt(target.state) && !alreadyRevealedInCycle;
  const nowIso = new Date().toISOString();
  const revealTs =
    cycleStartedAt && !isTimestampInCycle(nowIso, cycleStartedAt) ? cycleStartedAt : nowIso;
  const updatedDoc: DrillDocument = shouldMarkAssisted
    ? {
        ...currentDrill,
        problems: currentDrill.problems.map((p) =>
          p.id === probId
            ? {
                ...p,
                state: {
                  ...p.state,
                  setupRevealedBeforeAnswer: true,
                  ...(cycleStartedAt ? { reviewSetupRevealedAt: revealTs } : {}),
                },
              }
            : p
        ),
      }
    : currentDrill;
  const partsToReveal: Array<"display"> =
    !target.display && !target.plainText ? ["display"] : [];
  return {
    updatedDoc,
    shouldMarkAssisted,
    partsToReveal,
  };
}

/** Pure transition when the learner opens the step-by-step solution disclosure. */
export function computeSolutionRevealTransition(
  currentDrill: DrillDocument,
  probId: string
): {
  updatedDoc: DrillDocument;
  shouldMarkAssisted: boolean;
  partsToReveal: Array<"steps">;
} | null {
  const target = currentDrill.problems.find((p) => p.id === probId);
  if (!target) return null;
  const hasCorrect = isLockedAfterCorrect(target.state);
  const cycleStartedAt = target.state.cycleStartedAt;
  const alreadyRevealedInCycle = cycleStartedAt
    ? Boolean(
        target.state.reviewStepsRevealedAt &&
          isTimestampInCycle(target.state.reviewStepsRevealedAt, cycleStartedAt)
      )
    : Boolean(target.state.solutionRevealedBeforeAnswer);
  const shouldMarkAssisted = !hasCorrect && !alreadyRevealedInCycle;
  const nowIso = new Date().toISOString();
  const revealTs =
    cycleStartedAt && !isTimestampInCycle(nowIso, cycleStartedAt) ? cycleStartedAt : nowIso;
  const updatedDoc: DrillDocument = shouldMarkAssisted
    ? {
        ...currentDrill,
        problems: currentDrill.problems.map((p) =>
          p.id === probId
            ? {
                ...p,
                state: {
                  ...p.state,
                  solutionRevealedBeforeAnswer: true,
                  ...(cycleStartedAt ? { reviewStepsRevealedAt: revealTs } : {}),
                },
              }
            : p
        ),
      }
    : currentDrill;
  const partsToReveal: Array<"steps"> =
    !target.steps || target.steps.length === 0 ? ["steps"] : [];
  return {
    updatedDoc,
    shouldMarkAssisted,
    partsToReveal,
  };
}

/** Pure transition for skipping a problem: consumes attempt timer, applies skip state, and selects parts to reveal. */
export function computeSkipProblemTransition(
  currentDrill: DrillDocument,
  probId: string,
  timerState: TelemetryTimerState,
  now: number,
  opts: SkipOptions = {},
  settledInFlightDurationMs?: number
): {
  updatedDoc: DrillDocument;
  nextTimerState: TelemetryTimerState;
  partsToReveal: Array<"steps" | "display">;
} | null {
  const p = currentDrill.problems.find((item) => item.id === probId);
  if (!p) return null;

  const { durationMs, hintsRevealed, nextState } =
    settledInFlightDurationMs !== undefined
      ? {
          durationMs: settledInFlightDurationMs,
          hintsRevealed: 0,
          nextState: addDisplayOffset(timerState, probId, settledInFlightDurationMs),
        }
      : consumeAttempt(timerState, probId, now);
  const hintsCount =
    hintsRevealed + (p.state?.hintsRevealed || 0) + (opts.countHint ? 1 : 0);
  const cycleStartedAt = p.state?.cycleStartedAt;
  const nowIso = new Date(now).toISOString();
  const hintRevealTs =
    opts.countHint && cycleStartedAt
      ? !isTimestampInCycle(nowIso, cycleStartedAt)
        ? cycleStartedAt
        : nowIso
      : null;

  const updatedDoc: DrillDocument = {
    ...currentDrill,
    problems: currentDrill.problems.map((prob) =>
      prob.id === probId
        ? {
            ...prob,
            state: {
              ...applySkip(prob, {
                durationMs,
                hintsRevealed: hintsCount,
              }),
              ...(hintRevealTs ? { reviewHintRevealedAt: hintRevealTs } : {}),
            },
          }
        : prob
    ),
  };

  const partsToReveal: Array<"steps" | "display"> = ["steps"];
  if (p.hasSetup && !p.display && !p.plainText) {
    partsToReveal.push("display");
  }

  return {
    updatedDoc,
    nextTimerState: nextState,
    partsToReveal,
  };
}

/** Pure transition for resetting a single problem's state, revealed fields, and timer. */
export function computeResetProblemTransition(
  currentDrill: DrillDocument,
  probId: string,
  timerState: TelemetryTimerState,
  now: number
): {
  updatedDoc: DrillDocument;
  nextTimerState: TelemetryTimerState;
} {
  const nextTimerState = resetProblemTimer(timerState, probId, now);
  const nowIso = new Date(now).toISOString();
  const updatedDoc: DrillDocument = {
    ...currentDrill,
    problems: currentDrill.problems.map((p) =>
      p.id === probId ? resetProblemForRetry(p, nowIso) : p
    ),
  };
  return { updatedDoc, nextTimerState };
}

/** Pure transition for resetting the entire drill, timer state, and status banner. */
export function computeResetAllTransition(
  currentDrill: DrillDocument,
  timerState: TelemetryTimerState,
  isVisible: boolean,
  now: number
): {
  updatedDoc: DrillDocument;
  nextTimerState: TelemetryTimerState;
  firstProblemId: string | null;
  statusMessage: StatusMessage;
} {
  const nowIso = new Date(now).toISOString();
  const updatedDoc = resetDrillForRetry(currentDrill, nowIso);
  const firstProblemId = updatedDoc.problems[0]?.id ?? null;
  const nextTimerState = createTelemetryTimerState(
    firstProblemId,
    isVisible,
    timerState.paused,
    now
  );
  const drillLabel =
    plainTitle(currentDrill.unitTitle) || currentDrill.unitCode || currentDrill.drillId;
  return {
    updatedDoc,
    nextTimerState,
    firstProblemId,
    statusMessage: {
      text: `Reset ${drillLabel} to initial state.`,
      type: "pass",
    },
  };
}

interface UseDrillOptions {
  triggerAutoSave: (doc: DrillDocument) => void;
  saveNow?: (doc?: DrillDocument) => Promise<boolean>;
  setStatus: React.Dispatch<React.SetStateAction<StatusMessage | null>>;
  onDrillLoaded?: (doc: DrillDocument) => void;
  onQuestionChange?: (drillId: string, problemId: string) => void;
}

/** Manage active drill loading, problem navigation, telemetry timer, and problem state updates. */
export function useDrill({
  triggerAutoSave,
  saveNow,
  setStatus,
  onDrillLoaded,
  onQuestionChange,
}: UseDrillOptions) {
  const [currentDrill, setCurrentDrillState] = useState<DrillDocument | null>(null);
  const drillRef = useRef<DrillDocument | null>(null);
  const loadSeqRef = useRef<number>(0);
  const [currentProblemIndex, setCurrentProblemIndex] = useState<number>(0);
  const [viewMode, setViewMode] = useState<ViewMode>("quiz");
  const [isLoadingDrill, setIsLoadingDrill] = useState<boolean>(true);
  const [drillNotFound, setDrillNotFound] = useState<boolean>(false);
  const [revealStatus, setRevealStatus] = useState<
    Record<string, { loading: boolean; error: string | null }>
  >({});
  const revealStatusRef = useRef(revealStatus);

  const makeRevealKey = useCallback(
    (drillId: string, probId: string, cycleStartedAt: string | null | undefined, part: RevealPart) =>
      `${drillId}:${probId}:${cycleStartedAt ?? ""}:${part}`,
    []
  );

  const setPartRevealStatus = useCallback(
    (key: string, next: { loading: boolean; error: string | null }) => {
      const prev = revealStatusRef.current;
      const cur = prev[key];
      if (cur && cur.loading === next.loading && cur.error === next.error) return;
      const updated = { ...prev, [key]: next };
      revealStatusRef.current = updated;
      setRevealStatus(updated);
    },
    []
  );

  const setCurrentDrill: React.Dispatch<React.SetStateAction<DrillDocument | null>> = useCallback(
    (action) => {
      if (typeof action === "function") {
        const next = action(drillRef.current);
        drillRef.current = next;
        setCurrentDrillState(() => next);
      } else {
        drillRef.current = action;
        setCurrentDrillState(action);
      }
    },
    []
  );

  const getLatestDrill = useCallback(() => drillRef.current, []);

  const persistNow = useCallback(
    async (doc: DrillDocument): Promise<boolean> => {
      // Never let an older snapshot overwrite newer typed text: same drill -> save the latest in-memory doc.
      const toSave = pickLatestDocForSave(drillRef.current, doc);
      if (saveNow) return saveNow(toSave);
      try {
        const res = await fetch("/api/save-state", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(toSave),
        });
        return res.ok;
      } catch {
        return false;
      }
    },
    [saveNow]
  );

  /**
   * Apply a problem/drill transition against the latest in-memory document (`drillRef.current`),
   * update React state functionally with zero side effects inside the updater, and enqueue at
   * most one save outside the updater.
   */
  const commitDrillUpdate = useCallback(
    (
      expectedDrillId: string | null,
      compute: (latest: DrillDocument) => DrillDocument | null,
      saveMode: "debounce" | "immediate" | "none" = "debounce"
    ): DrillDocument | null => {
      const latest = drillRef.current;
      if (!latest) return null;
      if (expectedDrillId && latest.drillId !== expectedDrillId) return null;
      const next = compute(latest);
      if (!next || next === latest) return null;
      drillRef.current = next;
      setCurrentDrillState((prev) => {
        if (!prev || prev.drillId !== next.drillId) return prev;
        return next;
      });
      if (saveMode === "debounce") {
        triggerAutoSave(next);
      } else if (saveMode === "immediate") {
        void persistNow(next);
      }
      return next;
    },
    [persistNow, triggerAutoSave]
  );

  // Minimal telemetry: robust timer measuring visible active problem time & hint telemetry
  const timerStateRef = useRef<TelemetryTimerState>(createTelemetryTimerState());
  const [timerState, setTimerState] = useState<TelemetryTimerState>(() => timerStateRef.current);
  const [timerNow, setTimerNow] = useState<number>(() => Date.now());
  const pausedBeforeTimerEditRef = useRef<boolean | null>(null);
  // Drill whose in-progress attempt time is mirrored to sessionStorage so a refresh can resume it.
  const timerDrillIdRef = useRef<string | null>(null);
  // Problems whose check or skip is on its way to the server. The server records the attempt time, so
  // a refresh in that window must not also restore it (it would count twice). Dropped from the stored
  // snapshot while in flight; if the request fails the in-memory time is written back.
  const timerInFlightRef = useRef<Set<string>>(new Set());
  const [inFlightTimerIds, setInFlightTimerIds] = useState<Set<string>>(new Set());
  const inFlightAttemptRef = useRef<Map<string, { sentDurationMs: number; resetDuringFlight: boolean }>>(new Map());
  const [inFlightAttemptProbIds, setInFlightAttemptProbIds] = useState<Set<string>>(new Set());
  const getInFlightResetOffsets = useCallback((): Record<string, number> => {
    const offsets: Record<string, number> = {};
    inFlightAttemptRef.current.forEach((entry, probId) => {
      if (entry.resetDuringFlight && entry.sentDurationMs > 0) {
        offsets[probId] = entry.sentDurationMs;
      }
    });
    return offsets;
  }, []);

  const persistTimerSnapshot = useCallback(
    (state: TelemetryTimerState, now: number = Date.now()) => {
      saveTimerSnapshot(
        timerDrillIdRef.current,
        state,
        now,
        Array.from(timerInFlightRef.current),
        getInFlightResetOffsets()
      );
    },
    [getInFlightResetOffsets]
  );

  const setTimerInFlight = useCallback(
    (probId: string, inFlight: boolean) => {
      if (inFlight) timerInFlightRef.current.add(probId);
      else timerInFlightRef.current.delete(probId);
      setInFlightTimerIds(new Set(timerInFlightRef.current));
      persistTimerSnapshot(timerStateRef.current, Date.now());
    },
    [persistTimerSnapshot]
  );

  const commitTimerState = useCallback(
    (next: TelemetryTimerState, now: number = Date.now()) => {
      timerStateRef.current = next;
      setTimerState(next);
      setTimerNow(now);
      persistTimerSnapshot(next, now);
    },
    [persistTimerSnapshot]
  );

  const activeProbId =
    viewMode === "quiz" && currentDrill && currentDrill.problems.length > 0
      ? currentDrill.problems[currentProblemIndex]?.id ?? null
      : null;

  useEffect(() => {
    if (!currentDrill || !currentDrill.problems.length) return;
    if (timerStateRef.current.activeProblemId === activeProbId) return;
    const now = Date.now();
    let nextTimerState = setActiveProblem(timerStateRef.current, activeProbId, now);
    if (pausedBeforeTimerEditRef.current !== null) {
      const wasPaused = pausedBeforeTimerEditRef.current;
      pausedBeforeTimerEditRef.current = null;
      const nextProb = currentDrill.problems.find((p) => p.id === activeProbId);
      if (!wasPaused && nextProb && !isLockedAfterCorrect(nextProb.state)) {
        nextTimerState = resumeTimer(nextTimerState, now);
      }
    }
    commitTimerState(nextTimerState, now);
  }, [currentDrill, activeProbId, commitTimerState]);

  // Keep the clock in step with the lock: a problem locked after a correct answer never counts again
  // (switching away and back included); Reset unlocks it and the clock starts again.
  const activeLocked = Boolean(
    activeProbId &&
      isLockedAfterCorrect(currentDrill?.problems.find((p) => p.id === activeProbId)?.state)
  );
  useEffect(() => {
    if (!activeProbId) return;
    const now = Date.now();
    const next = setProblemLocked(timerStateRef.current, activeProbId, activeLocked, now);
    if (next !== timerStateRef.current) commitTimerState(next, now);
  }, [activeProbId, activeLocked, commitTimerState]);

  useEffect(() => {
    const handleVisibilityChange = () => {
      const isVisible = !document.hidden;
      const now = Date.now();
      commitTimerState(setVisibility(timerStateRef.current, isVisible, now), now);
    };
    // A refresh or close: store the attempt time so far (visible time only) for the reload to resume.
    const handlePageHide = () => persistTimerSnapshot(timerStateRef.current, Date.now());
    document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("pagehide", handlePageHide);
    return () => {
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      window.removeEventListener("pagehide", handlePageHide);
    };
  }, [commitTimerState, persistTimerSnapshot]);

  const isTimerRunning =
    Boolean(currentDrill) &&
    viewMode === "quiz" &&
    timerState.activeProblemId !== null &&
    timerState.isDocumentVisible &&
    !timerState.paused;

  // Keep the display awake only while the clock runs (pause, a locked question or leaving quiz releases it).
  useScreenWakeLock(isTimerRunning);

  useEffect(() => {
    if (!isTimerRunning || !activeProbId) return;
    let lastWholeSec = Math.floor(
      getAttemptRawElapsedMs(timerStateRef.current, activeProbId, Date.now()) / 1000
    );
    const id = window.setInterval(() => {
      const now = Date.now();
      const wholeSec = Math.floor(
        getAttemptRawElapsedMs(timerStateRef.current, activeProbId, now) / 1000
      );
      if (wholeSec !== lastWholeSec) {
        lastWholeSec = wholeSec;
        setTimerNow(now);
        persistTimerSnapshot(timerStateRef.current, now);
      }
    }, 250);
    return () => window.clearInterval(id);
  }, [isTimerRunning, activeProbId, persistTimerSnapshot]);

  const pausedBeforeVariantRef = useRef<boolean | null>(null);
  const handleToggleTimerPause = useCallback(() => {
    const now = Date.now();
    const next = timerStateRef.current.paused
      ? resumeTimer(timerStateRef.current, now)
      : pauseTimer(timerStateRef.current, now);
    commitTimerState(next, now);
  }, [commitTimerState]);

  const handleResetQuestionTimer = useCallback(
    (probId: string) => {
      const doc = drillRef.current;
      const prob = doc?.problems.find((p) => p.id === probId);
      if (!doc || !prob || isLockedAfterCorrect(prob.state)) return;
      const now = Date.now();
      const inFlight = inFlightAttemptRef.current.get(probId);
      if (inFlight) {
        inFlight.resetDuringFlight = true;
      }
      commitTimerState(
        resetQuestionTimer(timerStateRef.current, probId, prob.state.durationMs, now),
        now
      );
    },
    [commitTimerState]
  );

  const handleTimerEditOpenChange = useCallback((open: boolean) => {
    const now = Date.now();
    if (open) {
      if (pausedBeforeTimerEditRef.current === null) {
        pausedBeforeTimerEditRef.current = timerStateRef.current.paused;
      }
      if (!timerStateRef.current.paused) commitTimerState(pauseTimer(timerStateRef.current, now), now);
      return;
    }
    if (pausedBeforeTimerEditRef.current !== null) {
      const wasPaused = pausedBeforeTimerEditRef.current;
      pausedBeforeTimerEditRef.current = null;
      const activeId = timerStateRef.current.activeProblemId;
      const activeProblem = drillRef.current?.problems.find((p) => p.id === activeId);
      if (!wasPaused && timerStateRef.current.paused && activeProblem && !isLockedAfterCorrect(activeProblem.state)) {
        commitTimerState(resumeTimer(timerStateRef.current, now), now);
      }
    }
  }, [commitTimerState]);

  const handleEditQuestionTimer = useCallback(
    async (probId: string, targetMs: number): Promise<{ ok: true } | { ok: false; error: string }> => {
      const doc = drillRef.current;
      const prob = doc?.problems.find((p) => p.id === probId);
      if (!doc || isQuestionTimerEditBlocked(prob, probId, timerInFlightRef.current, inFlightAttemptRef.current)) {
        return { ok: false, error: "Timer editing is unavailable while this question is saving or checking." };
      }
      if (!prob) {
        return { ok: false, error: "Timer editing is unavailable while this question is saving or checking." };
      }
      if (!hasPersistedTimerCycle(prob.state)) {
        const result = setQuestionDisplayMs(timerStateRef.current, probId, targetMs, prob.state.durationMs, Date.now());
        if (!result.ok) return result;
        commitTimerState(result.state);
        return { ok: true };
      }
      const cycle = prob.state.cycleStartedAt ?? null;
      const operationId = crypto.randomUUID();
      setTimerInFlight(probId, true);
      setInFlightAttemptProbIds(new Set(inFlightAttemptRef.current.keys()));
      try {
        const outcome = await sendPracticeActionDetailed(doc.drillId, probId, {
          action: "set-duration", durationMs: targetMs, version: 1, operationId,
        }, cycle);
        const latest = drillRef.current?.problems.find((item) => item.id === probId);
        if (!latest || (latest.state.cycleStartedAt ?? null) !== cycle) return { ok: false, error: "The practice cycle has changed." };
        if (outcome.ok && outcome.data?.cycleStartedAt === cycle && typeof outcome.data.durationMs === "number") {
            const committedMs = outcome.data.durationMs;
            commitDrillUpdate(doc.drillId, (current) => ({
              ...current,
              problems: current.problems.map((item) => item.id === probId
                ? { ...item, state: { ...item.state, durationMs: committedMs } } : item),
            }), "none");
            commitTimerState(reconcileServerDurationMs(timerStateRef.current, probId, committedMs, Date.now()));
            return { ok: true };
          } else if (outcome.status === 409 || outcome.timedOut) {
            const saved = await readSavedPracticeDrill(doc.drillId);
            const fresh = saved?.doc.problems.find((item) => item.id === probId);
            const current = drillRef.current?.problems.find((item) => item.id === probId);
            if (fresh && current && (current.state.cycleStartedAt ?? null) === cycle) {
              commitDrillUpdate(doc.drillId, (latest) => ({
                ...latest,
                problems: latest.problems.map((item) => item.id === probId
                  ? (() => {
                    if ((item.state.cycleStartedAt ?? null) !== cycle) return item;
                    const freshCycle = fresh.state.cycleStartedAt ?? null;
                    const nextState = freshCycle === cycle
                      ? { ...fresh.state, userInput: item.state.userInput, userCode: item.state.userCode }
                      : { ...fresh.state };
                    return { ...fresh, state: nextState };
                  })()
                  : item),
              }), "none");
              commitTimerState(reconcileServerDurationMs(timerStateRef.current, probId, fresh.state.durationMs ?? 0, Date.now()));
            }
            return { ok: false, error: outcome.status === 409 ? "The practice cycle has changed; restored saved time." : "Saving manual time correction timed out." };
          }
        return { ok: false, error: outcome.error || "Could not save manual time correction." };
      } catch {
        return { ok: false, error: "Could not save manual time correction." };
      } finally {
        setTimerInFlight(probId, false);
        setInFlightAttemptProbIds(new Set(inFlightAttemptRef.current.keys()));
      }
    },
    [commitDrillUpdate, commitTimerState, setTimerInFlight]
  );

  const handleVariantModeChange = useCallback(
    (inVariantMode: boolean) => {
      const now = Date.now();
      if (inVariantMode) {
        if (pausedBeforeVariantRef.current === null) {
          pausedBeforeVariantRef.current = timerStateRef.current.paused;
        }
        if (!timerStateRef.current.paused) {
          commitTimerState(pauseTimer(timerStateRef.current, now), now);
        }
      } else if (pausedBeforeVariantRef.current !== null) {
        const wasPaused = pausedBeforeVariantRef.current;
        pausedBeforeVariantRef.current = null;
        if (!wasPaused && timerStateRef.current.paused) {
          commitTimerState(resumeTimer(timerStateRef.current, now), now);
        }
      }
    },
    [commitTimerState]
  );

  const handleExampleViewed = useCallback(
    (probId: string, viewedAt: string) => {
      commitDrillUpdate(
        null,
        (prev) => ({
          ...prev,
          problems: prev.problems.map((p) =>
            p.id === probId
              ? {
                  ...p,
                  state: {
                    ...p.state,
                    exampleViewedAt:
                      p.state.exampleViewedAt &&
                      isTimestampInCycle(p.state.exampleViewedAt, p.state.cycleStartedAt)
                        ? p.state.exampleViewedAt
                        : viewedAt,
                  },
                }
              : p
          ),
        }),
        "none"
      );
    },
    [commitDrillUpdate]
  );

  const handleSimilarProgressSync = useCallback(
    (
      probId: string,
      patch: {
        similarSlots?: string[];
        variantToken?: string;
        variantRecord?: VariantSessionRecord;
      }
    ) => {
      commitDrillUpdate(
        null,
        (prev) => ({
          ...prev,
          problems: prev.problems.map((p) => {
            if (p.id !== probId) return p;
            const nextState = { ...p.state };
            if (Array.isArray(patch.similarSlots)) {
              nextState.similarSlots = patch.similarSlots;
            }
            if (patch.variantToken && patch.variantRecord) {
              nextState.variants = {
                ...(nextState.variants || {}),
                [patch.variantToken]: patch.variantRecord,
              };
            }
            return { ...p, state: nextState };
          }),
        }),
        "none"
      );
    },
    [commitDrillUpdate]
  );

  const recoverPracticeState = useCallback(async (
    drillId: string, expectedCycles: Record<string, string | null>,
  ): Promise<boolean> => {
    const before = drillRef.current;
    const loadSeq = loadSeqRef.current;
    if (before?.drillId !== drillId) return false;
    const raw = await readSavedPracticeDrill(drillId);
    if (!raw || loadSeq !== loadSeqRef.current) return false;
    const saved = normalizeLoadedDrillDoc(raw.doc);
    const updatedCycles: string[] = [];
    const updated = commitDrillUpdate(drillId, (latest) => {
      const restored = new Map<string, Problem>();
      for (const p of latest.problems) {
        if (!(p.id in expectedCycles) || (p.state.cycleStartedAt ?? null) !== expectedCycles[p.id]) continue;
        const fresh = saved.problems.find((item) => item.id === p.id);
        if (!fresh) continue;
        if ((fresh.state.cycleStartedAt ?? null) !== expectedCycles[p.id]) {
          updatedCycles.push(p.id);
          // Reset keeps notes, so keep any note typed before or during the timed-out Reset.
          const { mistakeNote, revisitNote } = p.state;
          const state = { ...fresh.state, mistakeNote: mistakeNote || "" };
          if (revisitNote) state.revisitNote = revisitNote;
          else delete state.revisitNote;
          restored.set(p.id, { ...fresh, state });
        } else if (p === before.problems.find((item) => item.id === p.id)) {
          // Keep unsaved drafts when the server is still on the same cycle.
          const { userInput, userCode, mistakeNote, revisitNote } = p.state;
          restored.set(p.id, { ...fresh, state: { ...fresh.state, userInput, userCode, mistakeNote, revisitNote } });
        }
      }
      if (!restored.size) return null;
      return {
        ...latest,
        sessionSummary: saved.sessionSummary,
        problems: latest.problems.map((p) => restored.get(p.id) ?? p),
      };
    }, "none");
    if (updatedCycles.length) {
      const now = Date.now();
      let timer = timerStateRef.current;
      for (const qid of updatedCycles) timer = resetProblemTimer(timer, qid, now);
      commitTimerState(timer, now);
    }
    return Boolean(updated);
  }, [commitDrillUpdate, commitTimerState]);

  const recoverProblemState = useCallback((drillId: string, qid: string, cycle: string | null) =>
    recoverPracticeState(drillId, { [qid]: cycle }), [recoverPracticeState]);

  const runPracticeAction = useCallback(async (
    drillId: string, qid: string, action: PracticeAction, cycle?: string | null,
  ) => {
    const result = await sendPracticeActionDetailed(drillId, qid, action, cycle);
    if (needsPracticeRecovery(result)) {
      await recoverPracticeState(drillId, action.action === "reset-all"
        ? action.problemCycles ?? {}
        : { [qid]: cycle ?? null });
    }
    return result;
  }, [recoverPracticeState]);

  const handleHintRevealed = useCallback(
    (probId: string) => {
      const doc = drillRef.current;
      const target = doc?.problems.find((p) => p.id === probId);
      if (!doc || !target) return;
      void runPracticeAction(doc.drillId, probId, { action: "hint" }, target.state.cycleStartedAt ?? null);
      commitDrillUpdate(
        doc.drillId,
        (latest) => target.state.hintsRevealed ? null : computeHintRevealTransition(latest, probId),
        "debounce"
      );
    },
    [commitDrillUpdate, runPracticeAction]
  );

  const loadDrill = useCallback(
    async (id: string, initialQuestionId?: string | null) => {
      const seq = ++loadSeqRef.current;
      setIsLoadingDrill(true);
      setDrillNotFound(false);
      try {
        // Flush unsent notes/answers before reading from disk so a switch-back never loads a stale copy.
        if (saveNow && drillRef.current) await saveNow();
        if (seq !== loadSeqRef.current) return;
        const endpoint = isLabId(id)
          ? `/api/lab?id=${encodeURIComponent(id)}`
          : `/api/drill?id=${encodeURIComponent(id)}`;
        const res = await fetch(endpoint);
        if (seq !== loadSeqRef.current) return;
        if (res.status === 404 || res.status === 400) {
          setCurrentDrill(null);
          setDrillNotFound(true);
          return;
        }
        if (!res.ok) throw new Error(isLabId(id) ? "Could not load lab" : "Could not load drill");
        const rawPayload = await res.json();
        if (seq !== loadSeqRef.current) return;
        const doc: DrillDocument = isLabId(id)
          ? labToDrillDocument(rawPayload as LabDetailResponse)
          : (rawPayload as DrillDocument);
        const normalizedDoc = normalizeLoadedDrillDoc(doc);
        const targetIndex = findProblemIndex(normalizedDoc.problems, initialQuestionId);
        const initialProbId = normalizedDoc.problems[targetIndex]?.id ?? null;
        const now = Date.now();
        const isVisible = typeof document !== "undefined" ? !document.hidden : true;
        timerDrillIdRef.current = normalizedDoc.drillId;
        inFlightAttemptRef.current.clear();
        setInFlightAttemptProbIds(new Set());
        timerInFlightRef.current.clear();
        setInFlightTimerIds(new Set());
        pausedBeforeTimerEditRef.current = null;
        const lockedIds = normalizedDoc.problems
          .filter((p) => isLockedAfterCorrect(p.state))
          .map((p) => p.id);
        let loadedTimer = restoreStoredTimer(
          createTelemetryTimerState(initialProbId, isVisible, timerStateRef.current.paused, now),
          normalizedDoc.drillId,
          normalizedDoc.problems.map((p) => p.id),
          lockedIds
        );
        for (const lockedId of lockedIds) {
          loadedTimer = stopProblemTimer(loadedTimer, lockedId);
        }
        commitTimerState(loadedTimer, now);
        setCurrentDrill(normalizedDoc);
        setCurrentProblemIndex(targetIndex);
        setViewMode("quiz");
        onDrillLoaded?.(normalizedDoc);
      } catch (err: unknown) {
        if (seq !== loadSeqRef.current) return;
        const errMsg = err instanceof Error ? err.message : String(err);
        setStatus({ text: `Failed to load ${id}: ${errMsg}`, type: "fail" });
      } finally {
        if (seq === loadSeqRef.current) {
          setIsLoadingDrill(false);
        }
      }
    },
    [commitTimerState, onDrillLoaded, saveNow, setCurrentDrill, setStatus]
  );

  const updateProblem = useCallback(
    (probId: string, updater: (prob: Problem) => Problem) => {
      commitDrillUpdate(
        null,
        (latest) => ({
          ...latest,
          problems: latest.problems.map((p) => (p.id === probId ? updater(p) : p)),
        }),
        "debounce"
      );
    },
    [commitDrillUpdate]
  );

  const saveAndReveal = useCallback(
    async (
      updatedDoc: DrillDocument,
      probId: string,
      parts: RevealPart[],
      claimedPart?: RevealPart,
      abandoned: () => boolean = () => false,
    ) => {
      const targetProb = updatedDoc.problems.find((p) => p.id === probId);
      const expectedCycle = targetProb?.state.cycleStartedAt ?? null;
      const isCurrent = () => drillRef.current?.drillId === updatedDoc.drillId &&
        (drillRef.current.problems.find((p) => p.id === probId)?.state.cycleStartedAt ?? null) === expectedCycle;
      if (!isCurrent()) return;
      const requested = parts.filter((part) => part === claimedPart ||
        !revealStatusRef.current[makeRevealKey(updatedDoc.drillId, probId, expectedCycle, part)]?.loading);
      if (!requested.length) return;
      for (const part of requested) {
        setPartRevealStatus(
          makeRevealKey(updatedDoc.drillId, probId, expectedCycle, part),
          { loading: true, error: null }
        );
      }
      const outcome = await executeSaveAndRevealDetailed(
        updatedDoc, probId, requested, fetch, persistNow, REVEAL_TIMEOUT_MS, isCurrent
      );
      if (needsPracticeRecovery(outcome)) {
        await withDeadline(
          recoverProblemState(updatedDoc.drillId, probId, expectedCycle).catch(() => false),
          REVEAL_TIMEOUT_MS,
          false
        );
      }
      const { patch, errors } = outcome;
      // A reveal that already hit its ceiling has handed the status to the learner (error + Retry,
      // possibly a newer Retry in flight); it may still merge the steps but must not touch status.
      if (!abandoned()) {
        for (const part of requested) {
          const key = makeRevealKey(updatedDoc.drillId, probId, expectedCycle, part);
          const err = errors[part] ?? null;
          setPartRevealStatus(key, { loading: false, error: err });
        }
      }
      if (Object.keys(patch).length > 0) {
        commitDrillUpdate(
          updatedDoc.drillId,
          (latest) =>
            mergeRevealedPatchIntoDrill(latest, updatedDoc.drillId, probId, patch, expectedCycle),
          "none"
        );
      }
    },
    [commitDrillUpdate, makeRevealKey, persistNow, recoverProblemState, setPartRevealStatus]
  );

  const handleCheckAnswer = useCallback(
    async (probId: string, inputOverride?: string) => {
      const snap = drillRef.current;
      if (!snap) return;
      const p = snap.problems.find((item) => item.id === probId);
      if (!p) return;
      if (isLockedAfterCorrect(p.state)) return;

      const targetDrillId = snap.drillId;
      const targetSubject = snap.subject;
      const inputVal = (
        inputOverride !== undefined ? inputOverride : p.state.userInput
      ).trim();
      if (!inputVal) return;

      setTimerInFlight(probId, true);
      let inFlightEntry: { sentDurationMs: number; resetDuringFlight: boolean } | null = null;
      try {
        await waitForPracticeAction(targetDrillId, probId);
        const sentDurationMs = getAttemptElapsedMs(timerStateRef.current, probId, Date.now());
        inFlightEntry = { sentDurationMs, resetDuringFlight: false };
        inFlightAttemptRef.current.set(probId, inFlightEntry);
        setInFlightAttemptProbIds(new Set(inFlightAttemptRef.current.keys()));
        const res = await fetchRevealJson<CheckResult>("/api/check-answer", { init: {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            drillId: targetDrillId,
            problemId: p.id,
            subject: targetSubject,
            input: inputVal,
            cycleStartedAt: p.state.cycleStartedAt ?? null,
            durationMs: sentDurationMs,
          }),
        } });

        if (needsPracticeRecovery(res)) {
          await recoverProblemState(targetDrillId, probId, p.state.cycleStartedAt ?? null);
          return;
        }
        if (!res.ok || !res.data) throw new Error("Could not record the answer check");
        const rawResult = res.data;
        if ((drillRef.current?.problems.find((item) => item.id === probId)?.state.cycleStartedAt ?? null)
            !== (p.state.cycleStartedAt ?? null)) return;
        const now = Date.now();
        let computedTransition: ReturnType<typeof computeCheckAnswerTransition> = null;
        const settledDuration = inFlightEntry.resetDuringFlight ? inFlightEntry.sentDurationMs : undefined;
        const nextDoc = commitDrillUpdate(
          targetDrillId,
          (latest) => {
            const transition = computeCheckAnswerTransition(
              latest,
              probId,
              inputVal,
              rawResult,
              timerStateRef.current,
              now,
              settledDuration
            );
            computedTransition = transition;
            return transition ? transition.updatedDoc : null;
          },
          "none"
        );
        const applied = computedTransition as ReturnType<typeof computeCheckAnswerTransition>;
        if (!applied || !nextDoc) return;
        if (applied.result.message !== rawResult.message) {
          console.error("[check-answer] raw error:", rawResult.message);
        }

        if (inFlightEntry && inFlightAttemptRef.current.get(probId) === inFlightEntry) {
          inFlightAttemptRef.current.delete(probId);
          setInFlightAttemptProbIds(new Set(inFlightAttemptRef.current.keys()));
        }
        timerInFlightRef.current.delete(probId);
        commitTimerState(applied.nextTimerState, now);
        if (applied.partsToReveal.length > 0) {
          void saveAndReveal(nextDoc, probId, applied.partsToReveal);
        } else {
          triggerAutoSave(nextDoc);
        }
      } catch (err: unknown) {
        const errMsg = err instanceof Error ? err.message : String(err);
        setStatus({ text: `SymPy Check error: ${errMsg}`, type: "fail" });
      } finally {
        if (inFlightEntry && inFlightAttemptRef.current.get(probId) === inFlightEntry) {
          inFlightAttemptRef.current.delete(probId);
          setInFlightAttemptProbIds(new Set(inFlightAttemptRef.current.keys()));
        }
        setTimerInFlight(probId, false);
      }
    },
    [commitDrillUpdate, commitTimerState, recoverProblemState, saveAndReveal, setStatus, setTimerInFlight, triggerAutoSave]
  );

  const handleInputChange = useCallback(
    (probId: string, val: string) => {
      updateProblem(probId, (p) => ({ ...p, state: { ...p.state, userInput: val } }));
    },
    [updateProblem]
  );

  const handleMistakeNoteChange = useCallback(
    (probId: string, note: string) => {
      updateProblem(probId, (p) => ({ ...p, state: { ...p.state, mistakeNote: note } }));
    },
    [updateProblem]
  );

  const handleRevisitNoteChange = useCallback(
    (probId: string, note: string) => {
      updateProblem(probId, (p) => ({ ...p, state: { ...p.state, revisitNote: note } }));
    },
    [updateProblem]
  );

  const handleAssistReveal = useCallback(async (probId: string, part: "display" | "steps") => {
    const initial = drillRef.current;
    const problem = initial?.problems.find((p) => p.id === probId);
    if (!initial || !problem) return;
    const cycle = problem.state.cycleStartedAt ?? null;
    const key = makeRevealKey(initial.drillId, probId, cycle, part);
    if (revealStatusRef.current[key]?.loading) return;
    setPartRevealStatus(key, { loading: true, error: null });
    const isCurrent = () => {
      const latest = drillRef.current;
      return latest?.drillId === initial.drillId &&
        (latest.problems.find((p) => p.id === probId)?.state.cycleStartedAt ?? null) === cycle;
    };
    const compute = part === "display" ? computeSetupRevealTransition : computeSolutionRevealTransition;
    const fallback = part === "display"
      ? "Couldn't load equation set-up. Try again."
      : "Couldn't load steps. Try again.";
    let error: string | null = null;
    // Set once the ceiling has fired and the status was released; a late run must not write status.
    let settled = false;
    const run = async () => {
      await waitForPracticeAction(initial.drillId, probId);
      if (settled || !isCurrent()) return;
      const latest = drillRef.current!;
      const transition = compute(latest, probId);
      if (!transition) return;

      let docForSave = latest;
      if (transition.shouldMarkAssisted) {
        const outcome = await runPracticeAction(
          initial.drillId, probId, { action: part === "display" ? "setup" : "steps" }, cycle
        );
        if (settled || !isCurrent()) return;
        if (!outcome.ok) {
          error = outcome.error || fallback;
          return;
        }
        const updated = commitDrillUpdate(
          initial.drillId,
          (current) => compute(current, probId)?.updatedDoc ?? null,
          transition.partsToReveal.length ? "none" : "debounce"
        );
        if (updated) docForSave = updated;
      }
      if (transition.partsToReveal.length) {
        await saveAndReveal(docForSave, probId, transition.partsToReveal, part, () => settled);
      }
    };
    try {
      // Hard ceiling over every step (queue wait, practice action, save, fetch, recovery) so the
      // control always ends in shown content or an error with Retry.
      const outcome = await withDeadline(run().then(() => "done" as const), getRevealTotalTimeoutMs(), "late" as const);
      if (outcome === "late" && isCurrent()) error = fallback;
    } catch {
      error = fallback;
    } finally {
      settled = true;
      // saveAndReveal owns status once it has released the claim.
      if (revealStatusRef.current[key]?.loading) {
        setPartRevealStatus(key, { loading: false, error });
      }
    }
  }, [commitDrillUpdate, makeRevealKey, runPracticeAction, saveAndReveal, setPartRevealStatus]);

  const handleSetupRevealed = useCallback(
    (probId: string) => handleAssistReveal(probId, "display"), [handleAssistReveal]
  );
  const handleSolutionRevealed = useCallback(
    (probId: string) => handleAssistReveal(probId, "steps"), [handleAssistReveal]
  );

  const handleMarkDivergedStep = useCallback(
    (probId: string, stepIdx: number) => {
      updateProblem(probId, (p) => ({ ...p, state: applyDivergedStep(p, stepIdx) }));
    },
    [updateProblem]
  );

  const handleSetScore = useCallback(
    (probId: string, score: number | null) => {
      const doc = drillRef.current;
      const target = doc?.problems.find((p) => p.id === probId);
      if (!doc || !target) return;
      void runPracticeAction(doc.drillId, probId, { action: "self-score", score }, target.state.cycleStartedAt ?? null);
      updateProblem(probId, (p) => ({
        ...p,
        state: applySelfScore(p.state, score),
      }));
    },
    [runPracticeAction, updateProblem]
  );

  const handleTestReportChange = useCallback(
    (probId: string, report: TestRunReport, score?: number | null) => {
      commitDrillUpdate(
        null,
        (latest) => computeTestRunTransition(latest, probId, report, score),
        "debounce"
      );
    },
    [commitDrillUpdate]
  );

  const handleToggleMistakeTag = useCallback(
    (probId: string, tagId: string) => {
      const doc = drillRef.current;
      const target = doc?.problems.find((p) => p.id === probId);
      if (!doc || !target || tagId === "concept-gap") return;
      void runPracticeAction(doc.drillId, probId, { action: "toggle-mistake", tag: tagId }, target.state.cycleStartedAt ?? null);
      updateProblem(probId, (p) => ({ ...p, state: toggleMistakeTag(p.state, tagId) }));
    },
    [runPracticeAction, updateProblem]
  );

  const handleSkipProblem = useCallback(
    async (probId: string, opts: SkipOptions = {}) => {
      const doc = drillRef.current;
      const target = doc?.problems.find((p) => p.id === probId);
      if (!doc || !target) return;
      const now = Date.now();
      setTimerInFlight(probId, true);
      const sentDurationMs = getAttemptElapsedMs(timerStateRef.current, probId, now);
      const inFlightEntry = { sentDurationMs, resetDuringFlight: false };
      inFlightAttemptRef.current.set(probId, inFlightEntry);
      setInFlightAttemptProbIds(new Set(inFlightAttemptRef.current.keys()));
      let event: Awaited<ReturnType<typeof runPracticeAction>>["data"];
      try {
        ({ data: event } = await runPracticeAction(doc.drillId, probId, {
          action: "skip",
          input: target.state.userInput,
          durationMs: sentDurationMs,
          ...opts,
        }, target.state.cycleStartedAt ?? null));
      } finally {
        if (inFlightAttemptRef.current.get(probId) === inFlightEntry) {
          inFlightAttemptRef.current.delete(probId);
          setInFlightAttemptProbIds(new Set(inFlightAttemptRef.current.keys()));
        }
        setTimerInFlight(probId, false);
      }
      if (!event?.eventId ||
          drillRef.current?.drillId !== doc.drillId ||
          (drillRef.current.problems.find((p) => p.id === probId)?.state.cycleStartedAt ?? null)
            !== (target.state.cycleStartedAt ?? null)) return;
      let computed: ReturnType<typeof computeSkipProblemTransition> = null;
      const settledDuration = inFlightEntry.resetDuringFlight ? inFlightEntry.sentDurationMs : undefined;
      const nextDoc = commitDrillUpdate(
        doc.drillId,
        (latest) => {
          const transition = computeSkipProblemTransition(
            latest,
            probId,
            timerStateRef.current,
            now,
            opts,
            settledDuration
          );
          computed = transition;
          return transition ? transition.updatedDoc : null;
        },
        "none"
      );
      const applied = computed as ReturnType<typeof computeSkipProblemTransition>;
      if (!applied || !nextDoc) return;
      commitTimerState(applied.nextTimerState, now);
      void saveAndReveal(nextDoc, probId, applied.partsToReveal);
    },
    [commitDrillUpdate, commitTimerState, runPracticeAction, saveAndReveal, setTimerInFlight]
  );

  const handleResetProblem = useCallback(
    async (probId: string) => {
      const doc = drillRef.current;
      const target = doc?.problems.find((p) => p.id === probId);
      if (!doc || !target) return false;
      const cycle = target.state.cycleStartedAt ?? null;
      const { data: reset } = await runPracticeAction(doc.drillId, probId, { action: "reset" }, cycle);
      if (reset?.replayed) {
        const recovered = await recoverProblemState(doc.drillId, probId, cycle);
        if (recovered) setStatus(null);
        return recovered;
      }
      if (!reset?.cycleStartedAt) {
        setStatus({ text: "Reset could not be saved. Try again.", type: "fail" });
        return false;
      }
      if (drillRef.current?.drillId !== doc.drillId ||
          (drillRef.current.problems.find((p) => p.id === probId)?.state.cycleStartedAt ?? null) !== cycle) return false;
      const now = Date.parse(reset.cycleStartedAt);
      let computed: ReturnType<typeof computeResetProblemTransition> | null = null;
      const nextDoc = commitDrillUpdate(
        doc.drillId,
        (latest) => {
          const transition = computeResetProblemTransition(
            latest,
            probId,
            timerStateRef.current,
            now
          );
          computed = transition;
          return transition.updatedDoc;
        },
        "immediate"
      );
      const applied = computed as ReturnType<typeof computeResetProblemTransition> | null;
      if (!applied || !nextDoc) return false;
      commitTimerState(applied.nextTimerState, now);
      setStatus(null);
      return true;
    },
    [commitDrillUpdate, commitTimerState, recoverProblemState, runPracticeAction, setStatus]
  );

  const handleResetAll = useCallback(async () => {
    const doc = drillRef.current;
    if (!doc) return;
    const problemCycles = getProblemCycles(doc);
    const { data: reset } = await runPracticeAction(doc.drillId, "", { action: "reset-all", problemCycles });
    if (reset?.replayed) {
      const recovered = await recoverPracticeState(doc.drillId, problemCycles);
      if (recovered) setStatus({ text: "Drill reset was saved.", type: "pass" });
      return recovered;
    }
    if (!reset?.cycleStartedAt) {
      setStatus({ text: "Reset could not be saved. Try again.", type: "fail" });
      return false;
    }
    if (drillRef.current?.drillId !== doc.drillId ||
        drillRef.current.problems.some((p) => (p.state.cycleStartedAt ?? null) !== problemCycles[p.id])) return false;
    const now = Date.parse(reset.cycleStartedAt);
    const isVisible = typeof document !== "undefined" ? !document.hidden : true;
    let computed: ReturnType<typeof computeResetAllTransition> | null = null;
    const nextDoc = commitDrillUpdate(
      doc.drillId,
      (latest) => {
        const transition = computeResetAllTransition(
          latest,
          timerStateRef.current,
          isVisible,
          now
        );
        computed = transition;
        return transition.updatedDoc;
      },
      "none"
    );
    const applied = computed as ReturnType<typeof computeResetAllTransition> | null;
    if (!applied || !nextDoc) return;

    commitTimerState(
      createTelemetryTimerState(
        applied.firstProblemId,
        isVisible,
        timerStateRef.current.paused,
        now
      ),
      now
    );
    setCurrentProblemIndex(0);
    setViewMode("quiz");
    if (applied.firstProblemId) {
      onQuestionChange?.(nextDoc.drillId, applied.firstProblemId);
    }
    setStatus(applied.statusMessage);
    await persistNow(nextDoc);
    return true;
  }, [commitDrillUpdate, commitTimerState, onQuestionChange, persistNow, recoverPracticeState, runPracticeAction, setStatus]);

  const selectQuestionIndex = useCallback(
    (nextIdx: number) => {
      if (!currentDrill) return;
      const clamped = Math.max(0, Math.min(nextIdx, currentDrill.problems.length - 1));
      if (saveNow) void saveNow();
      setCurrentProblemIndex(clamped);
      const prob = currentDrill.problems[clamped];
      if (prob) {
        onQuestionChange?.(currentDrill.drillId, prob.id);
      }
    },
    [currentDrill, onQuestionChange, saveNow]
  );

  const handlePrevQuestion = useCallback(() => {
    if (!currentDrill || currentDrill.problems.length === 0) return;
    const nextPos = stepStudyPosition(
      { viewMode, index: currentProblemIndex },
      currentDrill.problems.length,
      "prev"
    );
    if (nextPos.viewMode === viewMode && nextPos.index === currentProblemIndex) return;
    setViewMode(nextPos.viewMode);
    if (nextPos.viewMode === "quiz") {
      selectQuestionIndex(nextPos.index);
    }
  }, [currentDrill, viewMode, currentProblemIndex, selectQuestionIndex]);

  const handleNextQuestion = useCallback(() => {
    if (!currentDrill || currentDrill.problems.length === 0) return;
    const nextPos = stepStudyPosition(
      { viewMode, index: currentProblemIndex },
      currentDrill.problems.length,
      "next"
    );
    if (nextPos.viewMode === viewMode && nextPos.index === currentProblemIndex) return;
    setViewMode(nextPos.viewMode);
    if (nextPos.viewMode === "quiz") {
      selectQuestionIndex(nextPos.index);
    }
  }, [currentDrill, viewMode, currentProblemIndex, selectQuestionIndex]);

  const handleSelectQuestion = useCallback(
    (idx: number) => {
      selectQuestionIndex(idx);
      if (viewMode !== "quiz") {
        setViewMode("quiz");
      }
    },
    [selectQuestionIndex, viewMode]
  );

  // Keyboard navigation across questions/milestones and the trailing Review step
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.tagName === "MATH-FIELD" ||
          target.isContentEditable ||
          Boolean(
            target.closest('[role="alertdialog"], [role="dialog"], [role="tablist"]')
          ))
      ) {
        return;
      }
      if (document.querySelector('[role="alertdialog"], [role="dialog"]')) {
        return;
      }
      if (e.key === "ArrowLeft") {
        handlePrevQuestion();
      } else if (e.key === "ArrowRight") {
        handleNextQuestion();
      } else if (
        !e.repeat &&
        e.key.toLowerCase() === "p" &&
        viewMode === "quiz" &&
        Boolean(currentDrill)
      ) {
        e.preventDefault();
        handleToggleTimerPause();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [handlePrevQuestion, handleNextQuestion, handleToggleTimerPause, viewMode, currentDrill]);

  const getRevealEntry = useCallback(
    (probId: string, part: RevealPart) => {
      const doc = currentDrill ?? drillRef.current;
      if (!doc) return undefined;
      const cycle = doc.problems.find((p) => p.id === probId)?.state.cycleStartedAt ?? null;
      return revealStatus[makeRevealKey(doc.drillId, probId, cycle, part)];
    },
    [currentDrill, makeRevealKey, revealStatus]
  );

  const isSetupLoading = useCallback(
    (probId: string) => Boolean(getRevealEntry(probId, "display")?.loading),
    [getRevealEntry]
  );

  const isStepsLoading = useCallback(
    (probId: string) => Boolean(getRevealEntry(probId, "steps")?.loading),
    [getRevealEntry]
  );

  const getRevealError = useCallback(
    (probId: string, part: RevealPart) => getRevealEntry(probId, part)?.error ?? null,
    [getRevealEntry]
  );

  const retryReveal = useCallback(
    (probId: string, part: RevealPart) => {
      if (part === "display") return handleSetupRevealed(probId);
      if (part === "steps") return handleSolutionRevealed(probId);
      return Promise.resolve();
    },
    [handleSetupRevealed, handleSolutionRevealed]
  );

  return {
    currentDrill,
    setCurrentDrill,
    getLatestDrill,
    currentProblemIndex,
    setCurrentProblemIndex,
    viewMode,
    setViewMode,
    isLoadingDrill,
    setIsLoadingDrill,
    drillNotFound,
    loadDrill,
    timerState,
    timerNow,
    handleToggleTimerPause,
    handleResetQuestionTimer,
    handleEditQuestionTimer,
    handleTimerEditOpenChange,
    inFlightTimerIds,
    inFlightAttemptProbIds,
    handleVariantModeChange,
    handleExampleViewed,
    handleSimilarProgressSync,
    handleHintRevealed,
    handleCheckAnswer,
    handleInputChange,
    handleMistakeNoteChange,
    handleRevisitNoteChange,
    handleSetupRevealed,
    handleSolutionRevealed,
    handleMarkDivergedStep,
    handleSetScore,
    handleTestReportChange,
    handleToggleMistakeTag,
    handleSkipProblem,
    recoverProblemState,
    handleResetProblem,
    handleResetAll,
    handlePrevQuestion,
    handleNextQuestion,
    handleSelectQuestion,
    isSetupLoading,
    isStepsLoading,
    getRevealError,
    retryReveal,
  };
}
