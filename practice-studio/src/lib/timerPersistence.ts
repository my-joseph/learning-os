import { restoreTimerSnapshot, snapshotTimerState, type TelemetryTimerState, type TimerSnapshot } from "@/lib/telemetryTimer";

/** Per-tab storage key: a refresh keeps it, a new tab or a closed browser starts clean. */
const KEY_PREFIX = "studio.timer.v1:";

function storage(): Storage | null {
  try {
    return typeof window !== "undefined" ? window.sessionStorage : null;
  } catch {
    return null;
  }
}

export function loadTimerSnapshot(drillId: string): TimerSnapshot | null {
  try {
    const raw = storage()?.getItem(KEY_PREFIX + drillId);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as TimerSnapshot;
    return parsed && parsed.v === 1 ? parsed : null;
  } catch {
    return null;
  }
}

/** Store the in-progress attempt time for a drill. Never throws; an empty snapshot clears the key. */
export function saveTimerSnapshot(
  drillId: string | null,
  state: TelemetryTimerState,
  now: number = Date.now(),
  excludeIds: ReadonlyArray<string> = [],
  extraOffsetsMs: Readonly<Record<string, number>> = {}
): void {
  if (!drillId) return;
  try {
    const store = storage();
    if (!store) return;
    const snapshot = snapshotTimerState(state, now, excludeIds, extraOffsetsMs);
    if (Object.keys(snapshot.problems).length === 0) store.removeItem(KEY_PREFIX + drillId);
    else store.setItem(KEY_PREFIX + drillId, JSON.stringify(snapshot));
  } catch {
    // Storage full or blocked: the timer simply restarts after a refresh.
  }
}

/** Fresh state plus any stored attempt time for these problems (locked ones are excluded). */
export function restoreStoredTimer(
  state: TelemetryTimerState,
  drillId: string,
  problemIds: ReadonlyArray<string>,
  lockedIds: ReadonlyArray<string>
): TelemetryTimerState {
  return restoreTimerSnapshot(state, loadTimerSnapshot(drillId), problemIds, lockedIds);
}
