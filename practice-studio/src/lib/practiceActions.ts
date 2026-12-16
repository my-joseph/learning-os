import type { DrillDocument } from "@/types/drill";
import { fetchRevealJson, REVEAL_TIMEOUT_MS } from "@/lib/revealClient";
import { labToDrillDocument, type LabDetailResponse } from "@/lib/labModel";
import { isLabId } from "@/lib/routes";

type PracticeActionPayload =
  | { action: "reset" | "start-review" | "reset-review" | "hint" | "setup" | "steps" }
  | { action: "reset-all"; problemCycles?: Record<string, string | null> }
  | { action: "toggle-mistake"; tag: string }
  | { action: "self-score"; score: number | null }
  | { action: "skip"; input: string; durationMs: number; countHint?: boolean }
  | { action: "set-duration"; durationMs: number; version: 1 };

export type PracticeAction = PracticeActionPayload & { operationId?: string };

export interface PracticeActionResult {
  ok?: boolean;
  cycleStartedAt?: string | null;
  replayed?: boolean;
  eventId?: string;
  ts?: string;
  durationMs?: number;
}

export interface PracticeActionOutcome {
  ok: boolean;
  data: PracticeActionResult | null;
  status: number | null;
  error: string | null;
  timedOut: boolean;
  cycleChanged?: boolean;
}

export function getProblemCycles(doc: DrillDocument): Record<string, string | null> {
  return Object.fromEntries(doc.problems.map((p) => [p.id, p.state?.cycleStartedAt ?? null]));
}

/** Load the redacted saved state, without flushing the draft from a stale cycle. */
export async function readSavedPracticeDrill(drillId: string, reviewQid?: string): Promise<{
  doc: DrillDocument;
  reviewCycle?: string | null;
} | null> {
  const isLab = isLabId(drillId);
  const endpoint = isLab ? "/api/lab" : "/api/drill";
  const query = new URLSearchParams({ id: drillId, ...(reviewQid ? { reviewQid } : {}) });
  const result = await fetchRevealJson<(DrillDocument | LabDetailResponse) & { reviewCycle?: string | null }>(
    `${endpoint}?${query}`, { init: { cache: "no-store" } },
  );
  if (!result.ok || !result.data) return null;
  const doc = isLab ? labToDrillDocument(result.data as LabDetailResponse) : result.data as DrillDocument;
  return doc.drillId === drillId && Array.isArray(doc.problems)
    ? { doc, reviewCycle: result.data.reviewCycle }
    : null;
}

const resetRetries = new Map<string, { cycleKey: string; operationId: string }>();

const pending = new Map<string, Promise<PracticeActionOutcome>>();
const pendingDrillAll = new Map<string, Promise<PracticeActionOutcome>>();

export async function waitForPracticeAction(drillId: string, qid: string): Promise<void> {
  await Promise.all([
    pending.get(drillId + "/" + qid),
    pendingDrillAll.get(drillId),
  ]);
}

/**
 * Send one serialized `/api/reveal` POST practice action with a bounded timeout so a hung
 * request never permanently wedges the per-problem queue. `reset-all` coordinates across every
 * per-problem queue on the same drill.
 */
export function sendPracticeActionDetailed(
  drillId: string,
  qid: string,
  action: PracticeAction,
  cycleStartedAt?: string | null,
  fetchFn: typeof fetch = fetch,
  timeoutMs: number = REVEAL_TIMEOUT_MS
): Promise<PracticeActionOutcome> {
  const isReset = action.action === "reset" || action.action === "reset-all" || action.action === "reset-review";
  const retryKey = `${drillId}/${qid}/${action.action}`;
  const cycleKey = action.action === "reset-all"
    ? JSON.stringify(Object.entries(action.problemCycles ?? {}).sort())
    : cycleStartedAt ?? "";
  const sendRequest = async (): Promise<PracticeActionOutcome> => {
    const retry = isReset ? resetRetries.get(retryKey) : undefined;
    // A help control records once per cycle. Separate resets use separate IDs.
    const operationId = action.operationId ?? (
      isReset ? (retry?.cycleKey === cycleKey ? retry.operationId : crypto.randomUUID())
        : action.action === "hint" || action.action === "setup" || action.action === "steps"
          ? action.action
          : undefined
    );
    const res = await fetchRevealJson<PracticeActionResult>("/api/reveal", {
      init: {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ drillId, qid, cycleStartedAt, ...action, operationId }),
      },
      fetchFn,
      timeoutMs,
      logContext: {
        action: action.action,
        part: action.action,
        drillId,
        qid,
      },
      fallbackError: "Couldn't record this action right now. Please try again.",
    });
    if (isReset && operationId) {
      resetRetries.delete(retryKey);
      if (res.timedOut) {
        resetRetries.set(retryKey, { cycleKey, operationId });
        if (resetRetries.size > 64) {
          const oldest = resetRetries.keys().next().value;
          if (oldest !== undefined) resetRetries.delete(oldest);
        }
      }
    }
    return {
      ok: res.ok,
      data: res.ok ? res.data : null,
      status: res.status,
      error: res.error,
      timedOut: res.timedOut,
      cycleChanged: res.cycleChanged,
    };
  };

  if (action.action === "reset-all") {
    const prefix = drillId + "/";
    const related = Array.from(pending.entries())
      .filter(([k]) => k.startsWith(prefix))
      .map(([, p]) => p);
    const prevDrillAll = pendingDrillAll.get(drillId);
    const barriers = prevDrillAll ? [...related, prevDrillAll] : related;
    const request = (barriers.length > 0 ? Promise.all(barriers) : Promise.resolve()).then(
      () => sendRequest()
    );
    pendingDrillAll.set(drillId, request);
    void request.then(() => {
      if (pendingDrillAll.get(drillId) === request) pendingDrillAll.delete(drillId);
    });
    return request;
  }

  const key = drillId + "/" + qid;
  const prevProblem = pending.get(key);
  const prevDrillAll = pendingDrillAll.get(drillId);
  const barriers = [prevProblem, prevDrillAll].filter(
    (p): p is Promise<PracticeActionOutcome> => Boolean(p)
  );
  const request = (barriers.length > 0 ? Promise.all(barriers) : Promise.resolve()).then(
    () => sendRequest()
  );
  pending.set(key, request);
  void request.then(() => {
    if (pending.get(key) === request) pending.delete(key);
  });
  return request;
}

export async function sendPracticeAction(
  drillId: string,
  qid: string,
  action: PracticeAction,
  cycleStartedAt?: string | null,
  fetchFn: typeof fetch = fetch,
  timeoutMs: number = REVEAL_TIMEOUT_MS
): Promise<PracticeActionResult | null> {
  const outcome = await sendPracticeActionDetailed(
    drillId,
    qid,
    action,
    cycleStartedAt,
    fetchFn,
    timeoutMs
  );
  return outcome.ok ? outcome.data : null;
}
