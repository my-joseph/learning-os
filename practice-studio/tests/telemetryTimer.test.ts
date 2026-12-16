/**
 * Unit tests for Telemetry Timer (11 cases)
 * Run: npx tsx practice-studio/tests/telemetryTimer.test.ts
 */

import {
  createTelemetryTimerState,
  setActiveProblem,
  setVisibility,
  pauseTimer,
  resumeTimer,
  consumeAttempt,
  resetProblemTimer,
  resetQuestionTimer,
  addDisplayOffset,
  stopProblemTimer,
  setProblemLocked,
  snapshotTimerState,
  restoreTimerSnapshot,
  getAttemptElapsedMs,
  getAttemptRawElapsedMs,
  isOverTimerCap,
  getProblemDisplayMs,
  getDrillTotalMs,
  formatTimerClock,
  MAX_ATTEMPT_DURATION_MS,
  MAX_RESTORED_OFFSET_MS,
  MAX_EDIT_TIMER_MS,
  parseTimerInput,
  reconcileServerDurationMs,
  hasPersistedTimerCycle,
  setQuestionDisplayMs,
} from "../src/lib/telemetryTimer";

function assert(condition: boolean, msg: string) {
  if (!condition) {
    throw new Error(`FAIL: ${msg}`);
  }
}

let passed = 0;

function runCase(name: string, fn: () => void) {
  try {
    fn();
    console.log(`[PASS] Case ${passed + 1}: ${name}`);
    passed++;
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : String(err);
    console.error(`[FAIL] Case ${passed + 1}: ${name} -> ${msg}`);
    process.exit(1);
  }
}

runCase("editable timer parser accepts bounded ASCII clock formats", () => {
  for (const [raw, ms] of [["00:00", 0], ["05:30", 330_000], ["1:05:09", 3_909_000], ["24:00:00", MAX_EDIT_TIMER_MS], [" 05:30 ", 330_000]] as const) {
    const result = parseTimerInput(raw);
    assert(result.ok && result.ms === ms, `Expected ${raw} to parse`);
  }
});

runCase("editable timer parser accepts whole seconds and rejects unsafe values", () => {
  for (const [raw, ms] of [["0", 0], ["45", 45_000], ["120", 120_000], ["86400", 86_400_000]] as const) {
    const result = parseTimerInput(raw);
    assert(result.ok && result.ms === ms, `Expected ${raw} to parse as ${ms}`);
  }
  for (const raw of ["-5", "1.5", "86401"]) assert(!parseTimerInput(raw).ok, `${raw} must reject`);
});

runCase("persisted timer cycle detection accepts cycle, zero duration, and attempts", () => {
  assert(hasPersistedTimerCycle({ cycleStartedAt: "2026-01-01T00:00:00Z" }), "cycle is persisted evidence");
  assert(hasPersistedTimerCycle({ durationMs: 0 }), "zero duration is persisted evidence");
  assert(hasPersistedTimerCycle({ attempts: [{ verdict: "correct" }] }), "attempts are persisted evidence");
  assert(!hasPersistedTimerCycle({}), "empty state has no persisted timer cycle");
});

runCase("server duration reconciliation resets display state and preserves lock/hints", () => {
  const state = createTelemetryTimerState("Q01", true, false, 100);
  state.problems.Q01 = { accumulatedMs: 4_000, lastActiveStart: 50, displayOffsetMs: 99, hintsRevealed: 3 };
  const active = reconcileServerDurationMs(state, "Q01", 1_800_000, 200);
  assert(active.problems.Q01.accumulatedMs === 0 && active.problems.Q01.lastActiveStart === 200, "active timer restarts");
  assert(active.problems.Q01.displayOffsetMs === undefined && active.problems.Q01.hintsRevealed === 3, "display offset clears and hints remain");
  const stopped = reconcileServerDurationMs({ ...state, problems: { Q01: { ...state.problems.Q01, stopped: true } } }, "Q01", 45_000, 300);
  assert(stopped.problems.Q01.stopped === true && stopped.problems.Q01.lastActiveStart === null, "locked timer stays stopped");

  const pausedStopped = pauseTimer({ ...state, problems: { Q01: { ...state.problems.Q01, stopped: true, lastActiveStart: null } } }, 350);
  const resumedStopped = resumeTimer(pausedStopped, 400);
  assert(resumedStopped.paused === false, "closing a locked problem edit popover unpauses the session");
  assert(resumedStopped.problems.Q01.stopped === true && resumedStopped.problems.Q01.lastActiveStart === null, "unpausing keeps locked problem stopped");
});

runCase("editable timer parser rejects malformed and oversized input", () => {
  for (const raw of ["", "-1:00", "+1:00", "1.5:00", "5:60", "1:60:00", "24:00:01", "1:2:3:4", "05:3", "١:٠٠", "NaN", "Infinity"]) {
    assert(!parseTimerInput(raw).ok, `Expected ${JSON.stringify(raw)} to reject`);
  }
});

runCase("editable timer changes display without discarding recorded time", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("Q01", true, false, t0);
  state = { ...state, problems: { Q01: { accumulatedMs: 2_000, lastActiveStart: null, hintsRevealed: 2 } } };
  const rejected = setQuestionDisplayMs(state, "Q01", 1_000, 2_000, t0);
  assert(!rejected.ok && rejected.error === "Cannot edit below recorded time (00:02).", "T<R has a clear error");
  const edited = setQuestionDisplayMs(state, "Q01", 12_000, 2_000, t0);
  assert(edited.ok && edited.state.problems.Q01.accumulatedMs === 10_000, "Target total becomes recorded baseline plus attempt time");
  assert(edited.ok && edited.state.problems.Q01.displayOffsetMs === undefined, "Editing clears display offset");
  assert(edited.ok && edited.state.problems.Q01.hintsRevealed === 2, "Editing preserves hints");
  const stoppedEdit = setQuestionDisplayMs(stopProblemTimer(state, "Q01"), "Q01", 12_000, 2_000);
  assert(stoppedEdit.ok && stoppedEdit.state.problems.Q01.stopped === true, "Locked problems allow manual edits while staying stopped");
});

runCase("editable timer floors sub-second recorded time for validation", () => {
  const state = createTelemetryTimerState("Q01", true, false, 1_000);
  const atDisplayedSecond = setQuestionDisplayMs(state, "Q01", 60_000, 60_500, 1_000);
  assert(atDisplayedSecond.ok && atDisplayedSecond.state.problems.Q01.accumulatedMs === 0, "01:00 is accepted for 60.5 seconds recorded");
  const belowDisplayedSecond = setQuestionDisplayMs(state, "Q01", 59_000, 60_500, 1_000);
  assert(!belowDisplayedSecond.ok, "00:59 is rejected for 60.5 seconds recorded");
  const extended = setQuestionDisplayMs(state, "Q01", 120_000, 60_500, 1_000);
  assert(extended.ok && extended.state.problems.Q01.accumulatedMs === 59_500, "02:00 keeps the 59.5 second attempt delta");
  assert(extended.ok && getProblemDisplayMs(60_500, extended.state, "Q01", 1_000) === 120_000, "02:00 displays exactly 120 seconds");
});

runCase("editable timer preserves pause and hidden state and keeps attempt cap", () => {
  const t0 = 1_000_000;
  const paused = pauseTimer(createTelemetryTimerState("Q01", true, false, t0), t0);
  const edited = setQuestionDisplayMs(paused, "Q01", 900_000, 0, t0);
  assert(edited.ok && edited.state.problems.Q01.lastActiveStart === null, "Paused edit stays paused");
  const hidden = setVisibility(createTelemetryTimerState("Q01", true, false, t0), false, t0);
  const hiddenEdit = setQuestionDisplayMs(hidden, "Q01", 900_000, 0, t0);
  assert(hiddenEdit.ok && hiddenEdit.state.problems.Q01.lastActiveStart === null, "Hidden edit stays stopped");
  assert(edited.ok && getAttemptElapsedMs(edited.state, "Q01", t0 + 2_000) === MAX_ATTEMPT_DURATION_MS, "Attempt remains capped");
  assert(edited.ok && consumeAttempt(edited.state, "Q01", t0 + 2_000).durationMs === MAX_ATTEMPT_DURATION_MS, "Consumed attempt remains capped");
});

// Case 1: Normal — Card active and visible for 2000 ms
runCase("Normal: counts active visible elapsed time accurately", () => {
  let state = createTelemetryTimerState("prob-1", true);
  const t0 = 1_000_000;
  state = setActiveProblem(state, "prob-1", t0);

  const t1 = t0 + 2000;
  const { durationMs } = consumeAttempt(state, "prob-1", t1);
  assert(durationMs === 2000, `Expected duration 2000 ms, got ${durationMs}`);
});

// Case 2: Tab hidden — document.hidden stops counting
runCase("Tab hidden: pauses timer during hidden tab intervals", () => {
  let state = createTelemetryTimerState("prob-1", true);
  const t0 = 1_000_000;
  state = setActiveProblem(state, "prob-1", t0);

  // Visible for 1000 ms
  const t1 = t0 + 1000;
  state = setVisibility(state, false, t1); // tab hidden

  // Hidden for 5000 ms
  const t2 = t1 + 5000;
  state = setVisibility(state, true, t2); // tab visible again

  // Visible for another 2000 ms
  const t3 = t2 + 2000;
  const { durationMs } = consumeAttempt(state, "prob-1", t3);

  // Total visible time: 1000 + 2000 = 3000 ms (5000 ms hidden not counted)
  assert(durationMs === 3000, `Expected duration 3000 ms, got ${durationMs}`);
});

// Case 3: Capped — Cap per attempt at 600,000 ms (10 min)
runCase("Capped: caps attempt duration at 600,000 ms (10 minutes)", () => {
  let state = createTelemetryTimerState("prob-1", true);
  const t0 = 1_000_000;
  state = setActiveProblem(state, "prob-1", t0);

  // 700,000 ms elapsed (> 600,000 ms)
  const t1 = t0 + 700_000;
  const { durationMs } = consumeAttempt(state, "prob-1", t1);

  assert(durationMs === MAX_ATTEMPT_DURATION_MS, `Expected capped duration ${MAX_ATTEMPT_DURATION_MS}, got ${durationMs}`);
  assert(durationMs === 600_000, `Expected 600000 ms, got ${durationMs}`);
});

// Case 4: 2 attempts — Incremental time on repeated attempts
runCase("2 attempts: measures incremental duration on repeated attempts", () => {
  let state = createTelemetryTimerState("prob-1", true);
  const t0 = 1_000_000;
  state = setActiveProblem(state, "prob-1", t0);

  // Attempt 1 submitted at t0 + 4000 ms
  const t1 = t0 + 4000;
  const res1 = consumeAttempt(state, "prob-1", t1);
  assert(res1.durationMs === 4000, `Attempt 1 expected 4000 ms, got ${res1.durationMs}`);
  state = res1.nextState;

  // Attempt 2 submitted at t1 + 3000 ms
  const t2 = t1 + 3000;
  const res2 = consumeAttempt(state, "prob-1", t2);
  assert(res2.durationMs === 3000, `Attempt 2 expected 3000 ms, got ${res2.durationMs}`);
});

// Case 5: Problem switch — Independent timers per problem
runCase("Problem switch: maintains independent timers across problems", () => {
  let state = createTelemetryTimerState("prob-A", true);
  const t0 = 1_000_000;
  state = setActiveProblem(state, "prob-A", t0);

  // Prob A active for 2000 ms
  const t1 = t0 + 2000;
  state = setActiveProblem(state, "prob-B", t1);

  // Prob B active for 5000 ms
  const t2 = t1 + 5000;
  state = setActiveProblem(state, "prob-A", t2);

  // Prob A active for another 3000 ms
  const t3 = t2 + 3000;

  // Check attempt for Prob A
  const resA = consumeAttempt(state, "prob-A", t3);
  assert(resA.durationMs === 5000, `Prob A expected 5000 ms (2000 + 3000), got ${resA.durationMs}`);

  // Check attempt for Prob B
  const resB = consumeAttempt(state, "prob-B", t3);
  assert(resB.durationMs === 5000, `Prob B expected 5000 ms, got ${resB.durationMs}`);
});

// Case 6: Pause stops accrual
runCase("Pause: stops time accrual immediately and freezes elapsed duration", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("prob-1", true, false, t0);

  // Active for 3500 ms
  const t1 = t0 + 3500;
  state = pauseTimer(state, t1);
  assert(state.paused === true, "Expected state.paused to be true");

  // 20 seconds pass while paused -> must not accrue
  const t2 = t1 + 20_000;
  assert(
    getAttemptElapsedMs(state, "prob-1", t2) === 3500,
    `Expected frozen elapsed 3500 ms, got ${getAttemptElapsedMs(state, "prob-1", t2)}`
  );

  // Consuming an attempt while paused keeps the next attempt paused
  const res = consumeAttempt(state, "prob-1", t2);
  assert(res.durationMs === 3500, `Expected 3500 ms, got ${res.durationMs}`);
  assert(res.nextState.paused === true, "Expected nextState to remain paused");
  assert(
    res.nextState.problems["prob-1"].lastActiveStart === null,
    "Next attempt must stay paused until resumed"
  );
  assert(
    getAttemptElapsedMs(res.nextState, "prob-1", t2 + 10_000) === 0,
    "Next attempt must remain at 0 ms while paused"
  );
});

// Case 7: Resume continues from accumulated elapsed time
runCase("Resume: continues accruing from paused accumulated duration", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("prob-1", true, false, t0);

  const t1 = t0 + 2500;
  state = pauseTimer(state, t1);

  const t2 = t1 + 15_000;
  state = resumeTimer(state, t2);
  assert(state.paused === false, "Expected state.paused to be false");

  const t3 = t2 + 4000;
  assert(
    getAttemptElapsedMs(state, "prob-1", t3) === 6500,
    `Expected 6500 ms (2500 + 4000), got ${getAttemptElapsedMs(state, "prob-1", t3)}`
  );
  const { durationMs } = consumeAttempt(state, "prob-1", t3);
  assert(durationMs === 6500, `Expected consumed 6500 ms, got ${durationMs}`);
});

// Case 8: Pause + tab hidden interactions
runCase("Pause + tab hidden: paused time never accrues across visibility changes", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("prob-1", true, false, t0);

  // Visible & running for 2000 ms
  const t1 = t0 + 2000;
  state = pauseTimer(state, t1);

  // Tab hidden at t2, tab visible again at t3 while still paused
  const t2 = t1 + 5000;
  state = setVisibility(state, false, t2);
  const t3 = t2 + 8000;
  state = setVisibility(state, true, t3);

  assert(state.paused === true, "Returning visibility must keep manual pause active");
  assert(
    getAttemptElapsedMs(state, "prob-1", t3 + 4000) === 2000,
    "Time must stay frozen at 2000 ms after visibility cycle while paused"
  );

  // Also test pausing while tab is hidden, then resuming while still hidden
  const t4 = t3 + 4000;
  state = setVisibility(state, false, t4);
  state = resumeTimer(state, t4 + 1000);
  assert(
    state.problems["prob-1"].lastActiveStart === null,
    "Resuming while tab is hidden must wait until tab becomes visible"
  );
  const t5 = t4 + 5000;
  state = setVisibility(state, true, t5);
  const t6 = t5 + 3000;
  const { durationMs } = consumeAttempt(state, "prob-1", t6);
  assert(durationMs === 5000, `Expected 5000 ms (2000 + 3000), got ${durationMs}`);
});

// Case 9: Switching question while paused
runCase("Switch while paused: global pause applies to newly opened question until resumed", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("prob-A", true, false, t0);

  // Work on A for 3000 ms, then pause
  const t1 = t0 + 3000;
  state = pauseTimer(state, t1);

  // Switch to B while paused
  const t2 = t1 + 5000;
  state = setActiveProblem(state, "prob-B", t2);
  assert(state.paused === true, "Switching questions must preserve global pause");
  assert(
    state.problems["prob-B"].lastActiveStart === null,
    "Newly opened problem must stay paused"
  );

  // Wait 10s while paused on B
  const t3 = t2 + 10_000;
  assert(getAttemptElapsedMs(state, "prob-A", t3) === 3000, "Prob A stays at 3000 ms");
  assert(getAttemptElapsedMs(state, "prob-B", t3) === 0, "Prob B stays at 0 ms while paused");

  // Resume while on B
  state = resumeTimer(state, t3);
  const t4 = t3 + 4000;
  assert(getAttemptElapsedMs(state, "prob-A", t4) === 3000, "Prob A remains frozen at 3000 ms");
  assert(getAttemptElapsedMs(state, "prob-B", t4) === 4000, "Prob B accrues 4000 ms after resume");
});

// Case 10: Display helpers and formatting
runCase("Display helpers: recorded + capped running time, drill total, mm:ss and h:mm:ss", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("Q01", true, false, t0);
  const t1 = t0 + 700_000; // exceeds 10-min cap per attempt

  // Display keeps counting real time past the cap; the recording helper stays capped.
  assert(getAttemptRawElapsedMs(state, "Q01", t1) === 700_000, "Raw attempt display is uncapped");
  assert(getAttemptElapsedMs(state, "Q01", t1) === MAX_ATTEMPT_DURATION_MS, "Recording helper capped at 10 min");
  assert(isOverTimerCap(700_000) && !isOverTimerCap(MAX_ATTEMPT_DURATION_MS), "Over-cap only strictly past 10 min");

  // Recorded 45s + real 700s = 745s
  assert(getProblemDisplayMs(45_000, state, "Q01", t1) === 745_000, "Recorded + running sum");
  assert(getProblemDisplayMs(0, state, "Q01", t0 + 1_200_000) === 1_200_000, "Display passes 20:00");

  // Recorded duration stays capped when the attempt is consumed
  const consumed = consumeAttempt(state, "Q01", t0 + 1_200_000);
  assert(consumed.durationMs === MAX_ATTEMPT_DURATION_MS, "Recorded durationMs stays capped at 600000");

  // Paused time is still not counted
  const paused = pauseTimer(state, t0 + 100_000);
  assert(getAttemptRawElapsedMs(paused, "Q01", t0 + 5_000_000) === 100_000, "Paused time not counted in raw display");

  // Drill total across multiple questions
  state = createTelemetryTimerState("Q01", true, false, t0);
  const t2 = t0 + 12_000;
  const totalMs = getDrillTotalMs(
    [
      { id: "Q01", state: { durationMs: 30_000 } },
      { id: "Q02", state: { durationMs: 18_000 } },
      { id: "Q03", state: {} },
    ],
    state,
    t2
  );
  assert(totalMs === 60_000, `Expected drill total 60000 ms, got ${totalMs}`);

  // Clock formatting
  assert(formatTimerClock(0) === "00:00", "0 ms -> 00:00");
  assert(formatTimerClock(950) === "00:00", "950 ms -> 00:00");
  assert(formatTimerClock(65_000) === "01:05", "65s -> 01:05");
  assert(formatTimerClock(3_599_000) === "59:59", "3599s -> 59:59");
  assert(formatTimerClock(3_600_000) === "1:00:00", "3600s -> 1:00:00");
  assert(formatTimerClock(3_723_000) === "1:02:03", "3723s -> 1:02:03");
});

// Case 11: resetProblemTimer resets active problem properly
runCase("resetProblemTimer: resets active problem and respects pause state", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("Q01", true, false, t0);
  state = resetProblemTimer(state, "Q01", t0 + 5000);
  assert(
    getAttemptElapsedMs(state, "Q01", t0 + 7000) === 2000,
    "Running active problem restarts from reset timestamp"
  );

  state = pauseTimer(state, t0 + 7000);
  state = resetProblemTimer(state, "Q01", t0 + 8000);
  assert(
    getAttemptElapsedMs(state, "Q01", t0 + 15_000) === 0,
    "Paused active problem stays at 0 after reset"
  );
});


// Case 12: a stopped (locked-correct) problem never restarts its clock
runCase("stopProblemTimer: stays stopped through consume, switch, visibility and resume", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("Q01", true, false, t0);
  const { nextState } = consumeAttempt(state, "Q01", t0 + 4000);
  state = stopProblemTimer(nextState, "Q01");
  const frozen = getProblemDisplayMs(4000, state, "Q01", t0 + 4000);
  assert(frozen === 4000, `Locked problem shows its recorded time, got ${frozen}`);
  assert(getProblemDisplayMs(4000, state, "Q01", t0 + 60_000) === 4000, "Clock does not move after correct");

  state = setActiveProblem(state, "Q02", t0 + 5000);
  state = setActiveProblem(state, "Q01", t0 + 9000);
  assert(getProblemDisplayMs(4000, state, "Q01", t0 + 30_000) === 4000, "Switching away and back does not restart it");
  state = setVisibility(state, false, t0 + 31_000);
  state = setVisibility(state, true, t0 + 32_000);
  state = pauseTimer(state, t0 + 33_000);
  state = resumeTimer(state, t0 + 34_000);
  assert(getProblemDisplayMs(4000, state, "Q01", t0 + 90_000) === 4000, "Hide/show and pause/resume keep it stopped");
  const again = consumeAttempt(state, "Q01", t0 + 95_000);
  assert(again.nextState.problems.Q01.lastActiveStart === null, "consumeAttempt does not restart a stopped problem");

  state = resetProblemTimer(state, "Q01", t0 + 100_000);
  assert(getAttemptElapsedMs(state, "Q01", t0 + 103_000) === 3000, "Reset starts the clock again");
});

// Case 13: setProblemLocked aligns the clock with the lock and is idempotent
runCase("setProblemLocked: locks, unlocks and returns the same state when unchanged", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("Q01", true, false, t0);
  assert(setProblemLocked(state, "Q01", false, t0 + 1000) === state, "Unlocked problem: no change");
  const locked = setProblemLocked(state, "Q01", true, t0 + 2000);
  assert(locked.problems.Q01.stopped === true && locked.problems.Q01.lastActiveStart === null, "Locks the clock");
  assert(setProblemLocked(locked, "Q01", true, t0 + 3000) === locked, "Locked twice: no change");
  state = setProblemLocked(locked, "Q01", false, t0 + 4000);
  assert(getAttemptElapsedMs(state, "Q01", t0 + 6000) === 2000, "Unlocking restarts the active clock");
});

// Case 14: a refresh snapshot resumes the attempt and never adds closed time
runCase("snapshot/restore: resumes elapsed time, skips locked and unknown problems, ignores bad values", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("Q01", true, false, t0);
  state = setActiveProblem(state, "Q02", t0 + 3000);
  state = setActiveProblem(state, "Q03", t0 + 5000);
  const snap = snapshotTimerState(state, t0 + 9000);
  assert(snap.problems.Q01.accumulatedMs === 3000, "Q01 keeps its 3 s");
  assert(snap.problems.Q02.accumulatedMs === 2000, "Q02 keeps its 2 s");
  assert(snap.problems.Q03.accumulatedMs === 4000, "Running Q03 is counted up to the snapshot");

  // Page was closed for an hour, then reloaded: a fresh clock starts and only the stored time is added.
  const reload = t0 + 9000 + 60_000; // page closed for a minute
  const fresh = createTelemetryTimerState("Q03", true, false, reload);
  const restored = restoreTimerSnapshot(fresh, snap, ["Q01", "Q02", "Q03"], ["Q01"], t0 + 9000 + 60_000);
  assert(getAttemptRawElapsedMs(restored, "Q03", reload + 1000) === 5000, "Q03 resumes at 4 s plus 1 s since reload");
  assert(getAttemptRawElapsedMs(restored, "Q02", reload + 1000) === 2000, "Inactive Q02 keeps 2 s");
  assert(getAttemptRawElapsedMs(restored, "Q01", reload + 1000) === 0, "Locked Q01 gets nothing back");

  const bad = restoreTimerSnapshot(
    createTelemetryTimerState("Q01", true, false, reload),
    { v: 1, savedAt: reload, problems: { Q01: { accumulatedMs: -5, hintsRevealed: 0 }, Zzz: { accumulatedMs: 9000, hintsRevealed: 0 }, Q02: { accumulatedMs: Number.NaN, hintsRevealed: 0 } } },
    ["Q01", "Q02"],
    [],
    reload
  );
  assert(getAttemptRawElapsedMs(bad, "Q01", reload) === 0 && !bad.problems.Zzz && !bad.problems.Q02, "Bad values are ignored");
  assert(restoreTimerSnapshot(fresh, null, ["Q01"]) === fresh, "No snapshot: unchanged");

  // Age limit: older than 1 hour since the last save (or no save time at all) restores nothing.
  const late = restoreTimerSnapshot(fresh, snap, ["Q01", "Q02", "Q03"], [], t0 + 9000 + 3_600_001);
  assert(late === fresh, "A snapshot older than 1 hour restores 0");
  const edge = restoreTimerSnapshot(fresh, snap, ["Q01", "Q02", "Q03"], [], t0 + 9000 + 3_600_000);
  assert(getAttemptRawElapsedMs(edge, "Q02", edge.activeStartedAt ?? reload) >= 2000, "Exactly 1 hour still restores");
  assert(restoreTimerSnapshot(fresh, { v: 1, problems: snap.problems }, ["Q02"], [], t0) === fresh, "No save time: restores 0");
  const inFlight = snapshotTimerState(state, t0 + 9000, ["Q02"]);
  assert(!inFlight.problems.Q02 && inFlight.problems.Q03, "An excluded (in-flight) problem is left out");

  const stoppedSnap = snapshotTimerState(stopProblemTimer(state, "Q03"), t0 + 9000);
  assert(!stoppedSnap.problems.Q03, "A stopped problem is never stored");
});

// Case 15: resetQuestionTimer resets visible clock without deleting recorded time or hints
runCase("resetQuestionTimer: running, paused, hidden, stopped, hints kept, display offset & clamp", () => {
  const t0 = 1_000_000;
  // Running active problem with 15s attempt + 2 hints + 30s previously recorded
  let state = createTelemetryTimerState("Q01", true, false, t0);
  state = {
    ...state,
    problems: {
      ...state.problems,
      Q01: { ...state.problems.Q01, hintsRevealed: 2 },
    },
  };
  const t1 = t0 + 15_000;
  assert(getProblemDisplayMs(30_000, state, "Q01", t1) === 45_000, "Before reset: 30s + 15s = 45s");

  state = resetQuestionTimer(state, "Q01", 30_000, t1);
  assert(state.problems.Q01.accumulatedMs === 0, "Unsent attempt time discarded");
  assert(state.problems.Q01.lastActiveStart === t1, "Running clock keeps running from reset timestamp");
  assert(state.problems.Q01.hintsRevealed === 2, "hintsRevealed preserved");
  assert(state.problems.Q01.displayOffsetMs === 30_000, "displayOffsetMs records baseline");
  assert(getProblemDisplayMs(30_000, state, "Q01", t1) === 0, "Display immediately shows 00:00");
  assert(getProblemDisplayMs(30_000, state, "Q01", t1 + 4000) === 4000, "Counts up from 00:00");

  // Drill total reflects the reset
  const total = getDrillTotalMs(
    [
      { id: "Q01", state: { durationMs: 30_000 } },
      { id: "Q02", state: { durationMs: 12_000 } },
    ],
    state,
    t1 + 4000
  );
  assert(total === 16_000, `Drill total includes post-reset Q01 (4s) + Q02 (12s), got ${total}`);

  // Clamp at 0 when displayOffsetMs exceeds recordedDurationMs
  assert(getProblemDisplayMs(10_000, state, "Q01", t1) === 0, "Display clamps recorded - offset at 0");
  assert(getProblemDisplayMs(10_000, state, "Q01", t1 + 2500) === 2500, "Clamped baseline + running attempt");

  // Paused state stays paused at 0
  let paused = pauseTimer(state, t1 + 4000);
  paused = resetQuestionTimer(paused, "Q01", 30_000, t1 + 5000);
  assert(paused.paused === true, "Paused flag preserved");
  assert(paused.problems.Q01.lastActiveStart === null, "Paused problem has null lastActiveStart");
  assert(getProblemDisplayMs(30_000, paused, "Q01", t1 + 20_000) === 0, "Paused stays at 00:00");

  // Hidden tab stays hidden (not counting) until visible again
  let hidden = setVisibility(state, false, t1 + 4000);
  hidden = resetQuestionTimer(hidden, "Q01", 30_000, t1 + 5000);
  assert(hidden.problems.Q01.lastActiveStart === null, "Hidden tab has null lastActiveStart");
  assert(getProblemDisplayMs(30_000, hidden, "Q01", t1 + 15_000) === 0, "Hidden stays at 00:00");
  hidden = setVisibility(hidden, true, t1 + 15_000);
  assert(getProblemDisplayMs(30_000, hidden, "Q01", t1 + 18_000) === 3000, "Visible again counts from 0");

  // Stopped (locked) problem stays stopped
  const stopped = stopProblemTimer(state, "Q01");
  const resetStopped = resetQuestionTimer(stopped, "Q01", 30_000, t1 + 6000);
  assert(resetStopped.problems.Q01.stopped === true, "Stopped flag preserved");
  assert(resetStopped.problems.Q01.lastActiveStart === null, "Stopped problem never restarts");
  assert(getProblemDisplayMs(30_000, resetStopped, "Q01", t1 + 20_000) === 0, "Stopped display stays 0");

  // Next consumeAttempt sends only post-reset time
  const nextCheck = consumeAttempt(state, "Q01", t1 + 7000);
  assert(nextCheck.durationMs === 7000, `Next check sends only post-reset 7000 ms, got ${nextCheck.durationMs}`);

  // Full problem reset clears displayOffsetMs
  const fullReset = resetProblemTimer(state, "Q01", t1 + 8000);
  assert(!fullReset.problems.Q01.displayOffsetMs, "resetProblemTimer clears displayOffsetMs");

  // addDisplayOffset shifts baseline without disturbing running attempt
  const shifted = addDisplayOffset(state, "Q01", 5000);
  assert(shifted.problems.Q01.displayOffsetMs === 35_000, "addDisplayOffset adds to baseline");
  assert(getProblemDisplayMs(35_000, shifted, "Q01", t1 + 4000) === 4000, "Running time unaffected");
});

// Case 16: snapshot round-trip with displayOffsetMs, legacy v1 snapshots, and invalid offsets
runCase("snapshot/restore: persists displayOffsetMs, supports legacy v1, ignores invalid offsets", () => {
  const t0 = 1_000_000;
  let state = createTelemetryTimerState("Q01", true, false, t0);
  state = pauseTimer(state, t0); // paused so accumulatedMs is 0
  state = resetQuestionTimer(state, "Q01", 25_000, t0);

  // Even with accumulatedMs === 0, a positive displayOffsetMs must survive snapshot/restore
  const snap = snapshotTimerState(state, t0 + 1000);
  assert(snap.problems.Q01?.displayOffsetMs === 25_000, "Snapshot stores displayOffsetMs even at 00:00");

  const reload = t0 + 60_000;
  const fresh = createTelemetryTimerState("Q01", true, false, reload);
  const restored = restoreTimerSnapshot(fresh, snap, ["Q01"], [], reload);
  assert(restored.problems.Q01.displayOffsetMs === 25_000, "Restores displayOffsetMs");
  assert(getProblemDisplayMs(25_000, restored, "Q01", reload + 3000) === 3000, "Clock resumes from 00:00 + 3s");

  // Legacy v1 snapshot without displayOffsetMs loads unchanged
  const legacySnap = { v: 1 as const, savedAt: t0, problems: { Q01: { accumulatedMs: 4200, hintsRevealed: 1 } } };
  const fromLegacy = restoreTimerSnapshot(createTelemetryTimerState("Q01", true, false, reload), legacySnap, ["Q01"], [], reload);
  assert(fromLegacy.problems.Q01.accumulatedMs === 4200, "Legacy snapshot restores accumulatedMs");
  assert(fromLegacy.problems.Q01.hintsRevealed === 1, "Legacy snapshot restores hintsRevealed");
  assert(fromLegacy.problems.Q01.displayOffsetMs === undefined, "Legacy snapshot leaves displayOffsetMs unset");

  // Invalid / negative offsets are ignored
  const badOffsets = restoreTimerSnapshot(
    createTelemetryTimerState("Q01", true, false, reload),
    {
      v: 1,
      savedAt: reload,
      problems: {
        Q01: { accumulatedMs: 0, hintsRevealed: 0, displayOffsetMs: -500 },
        Q02: { accumulatedMs: 1000, hintsRevealed: 0, displayOffsetMs: Number.NaN },
        Q03: { accumulatedMs: 0, hintsRevealed: 0, displayOffsetMs: Number.POSITIVE_INFINITY },
      },
    },
    ["Q01", "Q02", "Q03"],
    [],
    reload
  );
  assert(!badOffsets.problems.Q01?.displayOffsetMs && getAttemptRawElapsedMs(badOffsets, "Q01", reload) === 0, "Negative offset is ignored");
  assert(badOffsets.problems.Q02?.accumulatedMs === 1000 && !badOffsets.problems.Q02.displayOffsetMs, "NaN offset is ignored");
  assert(!badOffsets.problems.Q03, "Infinite offset is ignored");

  // Cap at 1 year (MAX_RESTORED_OFFSET_MS) and reject numeric strings
  const cappedOffsets = restoreTimerSnapshot(
    createTelemetryTimerState("Q01", true, false, reload),
    {
      v: 1,
      savedAt: reload,
      problems: {
        Q01: { accumulatedMs: 0, hintsRevealed: 0, displayOffsetMs: MAX_RESTORED_OFFSET_MS },
        Q02: { accumulatedMs: 0, hintsRevealed: 0, displayOffsetMs: MAX_RESTORED_OFFSET_MS + 1 },
        Q03: { accumulatedMs: 0, hintsRevealed: 0, displayOffsetMs: "5000" as unknown as number },
      },
    },
    ["Q01", "Q02", "Q03"],
    [],
    reload
  );
  assert(cappedOffsets.problems.Q01?.displayOffsetMs === MAX_RESTORED_OFFSET_MS, "1-year boundary offset is accepted");
  assert(!cappedOffsets.problems.Q02, "Offset above 1 year is ignored");
  assert(!cappedOffsets.problems.Q03, "Numeric string offset is ignored");

  // Stopped (locked) and excluded (in-flight) problems keep displayOffsetMs while excluding attempt time/hints
  let lockedAndInFlight = createTelemetryTimerState("Q01", true, false, t0);
  lockedAndInFlight = {
    ...lockedAndInFlight,
    problems: {
      Q01: { accumulatedMs: 4000, lastActiveStart: null, hintsRevealed: 2, stopped: true, displayOffsetMs: 10_000 },
      Q02: { accumulatedMs: 3000, lastActiveStart: null, hintsRevealed: 1, displayOffsetMs: 12_000 },
    },
  };
  const separateSnap = snapshotTimerState(lockedAndInFlight, t0 + 1000, ["Q02"], { Q02: 5000 });
  assert(separateSnap.problems.Q01?.accumulatedMs === 0 && separateSnap.problems.Q01?.hintsRevealed === 0, "Stopped problem excludes attempt time and hints");
  assert(separateSnap.problems.Q01?.displayOffsetMs === 10_000, "Stopped problem keeps displayOffsetMs");
  assert(separateSnap.problems.Q02?.accumulatedMs === 0 && separateSnap.problems.Q02?.hintsRevealed === 0, "In-flight problem excludes attempt time and hints");
  assert(separateSnap.problems.Q02?.displayOffsetMs === 17_000, "In-flight reset stores offset + sentDurationMs");

  const restoredLocked = restoreTimerSnapshot(
    stopProblemTimer(createTelemetryTimerState("Q01", true, false, reload), "Q01"),
    {
      v: 1,
      savedAt: reload,
      problems: {
        Q01: { accumulatedMs: 4000, hintsRevealed: 2, displayOffsetMs: 10_000 },
      },
    },
    ["Q01"],
    ["Q01"],
    reload
  );
  assert(restoredLocked.problems.Q01?.stopped === true, "Locked problem stays stopped");
  assert(restoredLocked.problems.Q01?.accumulatedMs === 0 && restoredLocked.problems.Q01?.hintsRevealed === 0, "Locked problem excludes attempt time and hints");
  assert(restoredLocked.problems.Q01?.displayOffsetMs === 10_000, "Locked problem restores displayOffsetMs");
});

console.log(`\nAll ${passed} Telemetry Timer test cases PASSED.`);
