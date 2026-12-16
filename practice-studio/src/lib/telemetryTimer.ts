/**
 * Telemetry Timer (Practice Studio)
 * Pure state functions for measuring learner interaction time and hint telemetry.
 *
 * Rules:
 * 1. Counts only visible time (document.hidden stops counting).
 * 2. Independent timers per problem on question switch.
 * 3. Cap per attempt at 600,000 ms (10 min).
 * 4. Measures incremental time on repeated attempts.
 * 5. A problem answered correctly is "stopped": its clock never runs again until Reset.
 * 6. A page refresh can resume the in-progress attempt from a snapshot (see snapshotTimerState);
 *    time while the page was closed or hidden is never added.
 */

export const MAX_ATTEMPT_DURATION_MS = 600_000; // 10 minutes max cap per attempt

export function hasPersistedTimerCycle(
  state?: Partial<import("@/types/drill").ProblemState> | null,
): boolean {
  return Boolean(
    state?.cycleStartedAt ||
      typeof state?.durationMs === "number" ||
      (Array.isArray(state?.attempts) && state.attempts.length > 0),
  );
}
export const isPersistedTimerEdit = hasPersistedTimerCycle;

export interface ProblemTimerState {
  accumulatedMs: number;
  lastActiveStart: number | null; // non-null if this problem is currently active and document is visible
  hintsRevealed: number;
  /** True once the problem is locked after a correct answer: the clock never starts until Reset. */
  stopped?: boolean;
  /** Recorded durationMs baseline at the time of a question-timer reset, subtracted from display only. */
  displayOffsetMs?: number;
}

export interface TelemetryTimerState {
  activeProblemId: string | null;
  isDocumentVisible: boolean;
  paused: boolean;
  problems: Record<string, ProblemTimerState>;
}

export function createTelemetryTimerState(
  initialProblemId?: string | null,
  isVisible = true,
  paused = false,
  now: number = Date.now()
): TelemetryTimerState {
  const state: TelemetryTimerState = {
    activeProblemId: initialProblemId || null,
    isDocumentVisible: isVisible,
    paused,
    problems: {},
  };
  if (initialProblemId) {
    state.problems[initialProblemId] = {
      accumulatedMs: 0,
      lastActiveStart: isVisible && !paused ? now : null,
      hintsRevealed: 0,
    };
  }
  return state;
}

/**
 * Switch active problem card.
 */
export function setActiveProblem(
  state: TelemetryTimerState,
  newProblemId: string | null,
  now: number = Date.now()
): TelemetryTimerState {
  const next: TelemetryTimerState = {
    ...state,
    problems: { ...state.problems },
  };

  // Pause previous active problem
  if (next.activeProblemId && next.problems[next.activeProblemId]) {
    const prev = { ...next.problems[next.activeProblemId] };
    if (prev.lastActiveStart !== null) {
      const elapsed = Math.max(0, now - prev.lastActiveStart);
      prev.accumulatedMs += elapsed;
      prev.lastActiveStart = null;
    }
    next.problems[next.activeProblemId] = prev;
  }

  next.activeProblemId = newProblemId;

  // Start new active problem if provided
  if (newProblemId) {
    const current = { ...(next.problems[newProblemId] || { accumulatedMs: 0, lastActiveStart: null, hintsRevealed: 0 }) };
    current.lastActiveStart = next.isDocumentVisible && !next.paused && !current.stopped ? now : null;
    next.problems[newProblemId] = current;
  }

  return next;
}

/**
 * Handle document visibility change (e.g. document.hidden / visibilitychange event).
 */
export function setVisibility(
  state: TelemetryTimerState,
  isVisible: boolean,
  now: number = Date.now()
): TelemetryTimerState {
  if (state.isDocumentVisible === isVisible) {
    return state;
  }

  const next: TelemetryTimerState = {
    ...state,
    isDocumentVisible: isVisible,
    problems: { ...state.problems },
  };

  if (!next.activeProblemId) {
    return next;
  }

  const prob = { ...(next.problems[next.activeProblemId] || { accumulatedMs: 0, lastActiveStart: null, hintsRevealed: 0 }) };

  if (!isVisible) {
    // Tab became hidden: stop running clock and accumulate visible elapsed time
    if (prob.lastActiveStart !== null) {
      const elapsed = Math.max(0, now - prob.lastActiveStart);
      prob.accumulatedMs += elapsed;
      prob.lastActiveStart = null;
    }
  } else {
    // Tab became visible: resume running clock only if not manually paused
    prob.lastActiveStart = next.paused || prob.stopped ? null : now;
  }

  next.problems[next.activeProblemId] = prob;
  return next;
}

function setPaused(
  state: TelemetryTimerState,
  paused: boolean,
  now: number = Date.now()
): TelemetryTimerState {
  if (state.paused === paused) {
    return state;
  }

  const next: TelemetryTimerState = {
    ...state,
    paused,
    problems: { ...state.problems },
  };

  if (!next.activeProblemId) {
    return next;
  }

  const prob = {
    ...(next.problems[next.activeProblemId] || {
      accumulatedMs: 0,
      lastActiveStart: null,
      hintsRevealed: 0,
    }),
  };

  if (paused) {
    if (prob.lastActiveStart !== null) {
      const elapsed = Math.max(0, now - prob.lastActiveStart);
      prob.accumulatedMs += elapsed;
      prob.lastActiveStart = null;
    }
  } else if (next.isDocumentVisible && !prob.stopped) {
    prob.lastActiveStart = now;
  }

  next.problems[next.activeProblemId] = prob;
  return next;
}

/**
 * Pause the session timer; paused intervals never accrue.
 */
export function pauseTimer(
  state: TelemetryTimerState,
  now: number = Date.now()
): TelemetryTimerState {
  return setPaused(state, true, now);
}

/**
 * Resume the session timer; resumes counting on the active problem when visible.
 */
export function resumeTimer(
  state: TelemetryTimerState,
  now: number = Date.now()
): TelemetryTimerState {
  return setPaused(state, false, now);
}

/**
 * Record a hint revealed for a problem.
 */
export function recordHint(
  state: TelemetryTimerState,
  problemId: string
): TelemetryTimerState {
  const next: TelemetryTimerState = {
    ...state,
    problems: { ...state.problems },
  };
  const prob = { ...(next.problems[problemId] || { accumulatedMs: 0, lastActiveStart: null, hintsRevealed: 0 }) };
  prob.hintsRevealed += 1;
  next.problems[problemId] = prob;
  return next;
}

/**
 * Consume attempt telemetry (durationMs and hintsRevealed) and reset incremental timer for next attempt.
 */
export function consumeAttempt(
  state: TelemetryTimerState,
  problemId: string,
  now: number = Date.now()
): { durationMs: number; hintsRevealed: number; nextState: TelemetryTimerState } {
  const next: TelemetryTimerState = {
    ...state,
    problems: { ...state.problems },
  };

  const prob = { ...(next.problems[problemId] || { accumulatedMs: 0, lastActiveStart: null, hintsRevealed: 0 }) };

  let totalMs = prob.accumulatedMs;
  if (prob.lastActiveStart !== null) {
    totalMs += Math.max(0, now - prob.lastActiveStart);
  }

  // Cap at 600,000 ms (10 min), minimum 1 ms
  const cappedDuration = Math.min(MAX_ATTEMPT_DURATION_MS, Math.max(1, totalMs));
  const hints = prob.hintsRevealed;

  // Reset problem attempt timer for next attempt
  prob.accumulatedMs = 0;
  prob.hintsRevealed = 0;
  if (next.activeProblemId === problemId && next.isDocumentVisible && !next.paused && !prob.stopped) {
    prob.lastActiveStart = now;
  } else {
    prob.lastActiveStart = null;
  }

  next.problems[problemId] = prob;

  return {
    durationMs: cappedDuration,
    hintsRevealed: hints,
    nextState: next,
  };
}

/**
 * Stop a problem's clock for good (it is locked after a correct answer). Its recorded durationMs
 * already holds the time, so the in-memory attempt time is cleared to avoid counting it twice.
 * Only resetProblemTimer / setProblemLocked(false) start it again.
 */
export function stopProblemTimer(
  state: TelemetryTimerState,
  problemId: string
): TelemetryTimerState {
  const prob = state.problems[problemId] || { accumulatedMs: 0, lastActiveStart: null, hintsRevealed: 0 };
  return {
    ...state,
    problems: {
      ...state.problems,
      [problemId]: { ...prob, accumulatedMs: 0, lastActiveStart: null, stopped: true },
    },
  };
}

/**
 * Align a problem's clock with its lock state: locked stops it, unlocked clears a stale stop and
 * (for the active problem) starts it. Returns the same object when nothing changes.
 */
export function setProblemLocked(
  state: TelemetryTimerState,
  problemId: string,
  locked: boolean,
  now: number = Date.now()
): TelemetryTimerState {
  const prob = state.problems[problemId];
  if (locked) {
    return prob?.stopped && prob.lastActiveStart === null && prob.accumulatedMs === 0
      ? state
      : stopProblemTimer(state, problemId);
  }
  if (!prob?.stopped) return state;
  const running = state.activeProblemId === problemId && state.isDocumentVisible && !state.paused;
  return {
    ...state,
    problems: {
      ...state.problems,
      [problemId]: { ...prob, stopped: false, lastActiveStart: running ? now : null },
    },
  };
}

/** Per-problem attempt time kept across a page refresh. */
export interface TimerSnapshot {
  v: 1;
  /** Epoch ms of the last save. A snapshot without it, or older than the age limit, restores nothing. */
  savedAt?: number;
  problems: Record<string, { accumulatedMs: number; hintsRevealed: number; displayOffsetMs?: number }>;
}

/** Default age limit for a restored snapshot: 1 hour since the last save. */
export const TIMER_SNAPSHOT_MAX_AGE_MS = 3_600_000;

/** Longest elapsed time a snapshot may restore, so a corrupt value cannot show an absurd clock. */
export const MAX_RESTORED_MS = 24 * 3_600_000;
/** Manual corrections may cover at most one day; automatic attempts remain capped at 10 minutes. */
export const MAX_MANUAL_DURATION_MS = MAX_RESTORED_MS;
export const MAX_EDIT_TIMER_MS = MAX_MANUAL_DURATION_MS;

/** Longest display offset a snapshot may restore: 1 year in ms. */
export const MAX_RESTORED_OFFSET_MS = 31_536_000_000;

function normalizePositiveMs(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : 0;
}

export function parseTimerInput(raw: string): { ok: true; ms: number } | { ok: false; error: string } {
  const value = raw.replace(/^ +| +$/g, "");
  if (!value) return { ok: false, error: "Enter a time as h:mm:ss, mm:ss, or whole seconds." };
  if (/^\d+$/.test(value)) {
    const seconds = Number(value);
    if (!Number.isSafeInteger(seconds) || seconds * 1000 > MAX_EDIT_TIMER_MS) {
      return { ok: false, error: "Time must be no more than 24:00:00." };
    }
    return { ok: true, ms: seconds * 1000 };
  }
  const parts = value.split(":");
  const isMinutes = parts.length === 2 && /^\d+$/.test(parts[0]) && /^\d{2}$/.test(parts[1]);
  const isHours = parts.length === 3 && /^\d+$/.test(parts[0]) && /^\d{2}$/.test(parts[1]) && /^\d{2}$/.test(parts[2]);
  if (!isMinutes && !isHours) return { ok: false, error: "Enter a time as h:mm:ss, mm:ss, or whole seconds." };
  const seconds = Number(parts[parts.length - 1]);
  const minutes = Number(parts[parts.length - 2]);
  const hours = isHours ? Number(parts[0]) : 0;
  if (seconds >= 60) return { ok: false, error: "Seconds must be between 00 and 59." };
  if (minutes >= 60 && isHours) return { ok: false, error: "Minutes must be between 00 and 59." };
  const ms = ((hours * 60 + (isHours ? minutes : Number(parts[0]))) * 60 + seconds) * 1000;
  if (!Number.isSafeInteger(ms) || ms > MAX_EDIT_TIMER_MS) {
    return { ok: false, error: "Time must be no more than 24:00:00." };
  }
  return { ok: true, ms };
}

export function reconcileServerDurationMs(
  state: TelemetryTimerState,
  problemId: string,
  committedMs: number,
  now: number = Date.now(),
): TelemetryTimerState {
  if (!Number.isInteger(committedMs) || committedMs < 0 || committedMs > MAX_MANUAL_DURATION_MS) {
    return state;
  }
  const prev = state.problems[problemId];
  const isRunning = state.activeProblemId === problemId && state.isDocumentVisible && !state.paused && !prev?.stopped;
  return {
    ...state,
    problems: {
      ...state.problems,
      [problemId]: {
        accumulatedMs: 0,
        lastActiveStart: isRunning ? now : null,
        hintsRevealed: prev?.hintsRevealed ?? 0,
        ...(prev?.stopped ? { stopped: true } : {}),
      },
    },
  };
}

export function setQuestionDisplayMs(
  state: TelemetryTimerState,
  problemId: string,
  targetTotalMs: number,
  recordedDurationMs?: number | null,
  now: number = Date.now()
): { ok: true; state: TelemetryTimerState } | { ok: false; error: string } {
  if (!Number.isFinite(targetTotalMs) || !Number.isInteger(targetTotalMs) || targetTotalMs < 0 || targetTotalMs > MAX_EDIT_TIMER_MS) {
    return { ok: false, error: "Time must be a non-negative whole number no more than 24:00:00." };
  }
  const prev = state.problems[problemId];
  const recorded = normalizePositiveMs(recordedDurationMs);
  const recordedFloorSecMs = Math.floor(recorded / 1000) * 1000;
  if (targetTotalMs < recordedFloorSecMs) {
    return { ok: false, error: `Cannot edit below recorded time (${formatTimerClock(recorded)}).` };
  }
  const isRunning = state.activeProblemId === problemId && state.isDocumentVisible && !state.paused && !prev?.stopped;
  return {
    ok: true,
    state: {
      ...state,
      problems: {
        ...state.problems,
        [problemId]: {
          accumulatedMs: Math.max(0, targetTotalMs - recorded),
          lastActiveStart: isRunning ? now : null,
          hintsRevealed: prev?.hintsRevealed ?? 0,
          ...(prev?.stopped ? { stopped: true } : {}),
        },
      },
    },
  };
}

function normalizeRestoredOffsetMs(value: unknown): number {
  return typeof value === "number" &&
    Number.isFinite(value) &&
    value > 0 &&
    value <= MAX_RESTORED_OFFSET_MS
    ? value
    : 0;
}

/**
 * Capture the in-progress attempt time per problem (running time up to `now` included).
 * Stopped and excluded (in-flight) problems keep their display offset while dropping attempt time
 * and hints; empty entries are left out.
 */
export function snapshotTimerState(
  state: TelemetryTimerState,
  now: number = Date.now(),
  excludeIds: ReadonlyArray<string> = [],
  extraOffsetsMs: Readonly<Record<string, number>> = {}
): TimerSnapshot {
  const problems: TimerSnapshot["problems"] = {};
  const excluded = new Set(excludeIds);
  const ids = Array.from(new Set([...Object.keys(state.problems), ...Object.keys(extraOffsetsMs)]));
  for (const id of ids) {
    const prob = state.problems[id];
    const excludeAttempt = Boolean(prob?.stopped) || excluded.has(id);
    const accumulatedMs =
      excludeAttempt || !prob ? 0 : Math.round(getAttemptRawElapsedMs(state, id, now));
    const hintsRevealed = excludeAttempt || !prob ? 0 : prob.hintsRevealed;
    const displayOffsetMs = Math.round(
      normalizePositiveMs(prob?.displayOffsetMs) + normalizePositiveMs(extraOffsetsMs[id])
    );
    if (accumulatedMs <= 0 && hintsRevealed <= 0 && displayOffsetMs <= 0) continue;
    problems[id] = {
      accumulatedMs,
      hintsRevealed,
      ...(displayOffsetMs > 0 ? { displayOffsetMs } : {}),
    };
  }
  return { v: 1, savedAt: now, problems };
}

/**
 * Apply a snapshot to a freshly created state. Unknown problems and invalid numbers are ignored;
 * stopped or excluded problems keep only their display offset (dropping attempt time and hints).
 * The running clock of the active problem keeps its own start, so only the stored attempt time is added.
 */
export function restoreTimerSnapshot(
  state: TelemetryTimerState,
  snapshot: TimerSnapshot | null | undefined,
  validIds: ReadonlyArray<string>,
  excludeIds: ReadonlyArray<string> = [],
  now: number = Date.now(),
  maxAgeMs: number = TIMER_SNAPSHOT_MAX_AGE_MS
): TelemetryTimerState {
  if (!snapshot || snapshot.v !== 1 || typeof snapshot.problems !== "object" || !snapshot.problems) {
    return state;
  }
  const savedAt = Number(snapshot.savedAt);
  if (!Number.isFinite(savedAt) || now - savedAt > maxAgeMs) return state;
  const valid = new Set(validIds);
  const excluded = new Set(excludeIds);
  const problems = { ...state.problems };
  for (const [id, saved] of Object.entries(snapshot.problems)) {
    if (!valid.has(id) || !saved) continue;
    const excludeAttempt = excluded.has(id) || Boolean(problems[id]?.stopped);
    const ms = Number(saved.accumulatedMs);
    const hints = Number(saved.hintsRevealed);
    const accumulatedMs =
      !excludeAttempt && Number.isFinite(ms) && ms > 0 ? Math.min(MAX_RESTORED_MS, ms) : 0;
    const hintsRevealed = !excludeAttempt && Number.isInteger(hints) && hints > 0 ? hints : 0;
    const displayOffsetMs = normalizeRestoredOffsetMs(saved.displayOffsetMs);
    if (accumulatedMs === 0 && hintsRevealed === 0 && displayOffsetMs === 0) continue;
    const base = problems[id] || { accumulatedMs: 0, lastActiveStart: null, hintsRevealed: 0 };
    const nextOffset = normalizePositiveMs(base.displayOffsetMs) + displayOffsetMs;
    problems[id] = {
      ...base,
      accumulatedMs: base.accumulatedMs + accumulatedMs,
      hintsRevealed: base.hintsRevealed + hintsRevealed,
      ...(nextOffset > 0 ? { displayOffsetMs: nextOffset } : {}),
    };
  }
  return { ...state, problems };
}

/**
 * Reset only this question's visible clock to 00:00 while preserving recorded progress, hints,
 * pause state, and stopped lock state. Unsent attempt time is discarded and previously recorded
 * durationMs becomes the display offset so the clock counts up from 00:00.
 */
export function resetQuestionTimer(
  state: TelemetryTimerState,
  problemId: string,
  recordedDurationMs: number | undefined | null = 0,
  now: number = Date.now()
): TelemetryTimerState {
  const prev = state.problems[problemId];
  const isRunning =
    state.activeProblemId === problemId &&
    state.isDocumentVisible &&
    !state.paused &&
    !prev?.stopped;
  const offset = normalizePositiveMs(recordedDurationMs);
  return {
    ...state,
    problems: {
      ...state.problems,
      [problemId]: {
        accumulatedMs: 0,
        lastActiveStart: isRunning ? now : null,
        hintsRevealed: prev?.hintsRevealed ?? 0,
        ...(prev?.stopped ? { stopped: true } : {}),
        ...(offset > 0 ? { displayOffsetMs: offset } : {}),
      },
    },
  };
}

/**
 * Shift a problem's display baseline without disturbing its running attempt clock.
 * Keeps post-reset display at 00:00 + post-reset time when an earlier in-flight check settles.
 */
export function addDisplayOffset(
  state: TelemetryTimerState,
  problemId: string,
  deltaMs: number
): TelemetryTimerState {
  const delta = normalizePositiveMs(deltaMs);
  if (delta <= 0) return state;
  const prev = state.problems[problemId] || {
    accumulatedMs: 0,
    lastActiveStart: null,
    hintsRevealed: 0,
  };
  return {
    ...state,
    problems: {
      ...state.problems,
      [problemId]: {
        ...prev,
        displayOffsetMs: normalizePositiveMs(prev.displayOffsetMs) + delta,
      },
    },
  };
}

/**
 * Reset a problem's timer and hint state (e.g. on manual problem reset).
 */
export function resetProblemTimer(
  state: TelemetryTimerState,
  problemId: string,
  now: number = Date.now()
): TelemetryTimerState {
  const next: TelemetryTimerState = {
    ...state,
    problems: { ...state.problems },
  };
  if (next.activeProblemId === problemId) {
    next.problems[problemId] = {
      accumulatedMs: 0,
      lastActiveStart: next.isDocumentVisible && !next.paused ? now : null,
      hintsRevealed: 0,
    };
  } else {
    delete next.problems[problemId];
  }
  return next;
}

/**
 * Real (uncapped) elapsed time of the current attempt in ms. DISPLAY ONLY:
 * pause and hidden-tab time are still excluded, but there is no 10-minute cap.
 */
export function getAttemptRawElapsedMs(
  state: TelemetryTimerState,
  problemId: string,
  now: number = Date.now()
): number {
  const prob = state.problems[problemId];
  if (!prob) return 0;
  let total = prob.accumulatedMs;
  if (prob.lastActiveStart !== null) {
    total += Math.max(0, now - prob.lastActiveStart);
  }
  return Math.max(0, total);
}

/**
 * Current attempt's elapsed time in ms, capped at MAX_ATTEMPT_DURATION_MS.
 * Used for RECORDING durationMs (stats protection); the clock uses the raw value.
 */
export function getAttemptElapsedMs(
  state: TelemetryTimerState,
  problemId: string,
  now: number = Date.now()
): number {
  return Math.min(MAX_ATTEMPT_DURATION_MS, getAttemptRawElapsedMs(state, problemId, now));
}

/** True when a displayed time is past the per-attempt recording cap. */
export function isOverTimerCap(ms: number): boolean {
  return Number.isFinite(ms) && ms > MAX_ATTEMPT_DURATION_MS;
}

/**
 * Return a problem's recorded durationMs plus the current attempt's real (uncapped) running time.
 */
export function getProblemDisplayMs(
  recordedDurationMs: number | undefined | null,
  state: TelemetryTimerState,
  problemId: string,
  now: number = Date.now()
): number {
  const recorded = normalizePositiveMs(recordedDurationMs);
  const offset = normalizePositiveMs(state.problems[problemId]?.displayOffsetMs);
  return Math.max(0, recorded - offset) + getAttemptRawElapsedMs(state, problemId, now);
}

/**
 * Sum recorded durationMs + current attempt running time across all problems in a drill or lab.
 */
export function getDrillTotalMs(
  problems: ReadonlyArray<{ id: string; state?: { durationMs?: number } | null }>,
  state: TelemetryTimerState,
  now: number = Date.now()
): number {
  let total = 0;
  for (const prob of problems) {
    total += getProblemDisplayMs(prob.state?.durationMs, state, prob.id, now);
  }
  return total;
}

/**
 * Format milliseconds as mm:ss, or h:mm:ss when 1 hour or longer.
 */
export function formatTimerClock(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) return "00:00";
  const totalSec = Math.floor(ms / 1000);
  const secs = totalSec % 60;
  const totalMins = Math.floor(totalSec / 60);
  const mins = totalMins % 60;
  const hrs = Math.floor(totalMins / 60);
  const ss = String(secs).padStart(2, "0");
  const mm = String(mins).padStart(2, "0");
  if (hrs > 0) {
    return `${hrs}:${mm}:${ss}`;
  }
  return `${mm}:${ss}`;
}
