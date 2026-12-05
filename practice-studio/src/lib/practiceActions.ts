import type { DrillDocument } from "@/types/drill";
import { fetchRevealJson, REVEAL_TIMEOUT_MS } from "@/lib/revealClient";

type PracticeActionPayload =
  | { action: "reset" | "start-review" | "reset-review" | "hint" | "setup" | "steps" }
  | { action: "reset-all"; problemCycles?: Record<string, string | null> }
  | { action: "toggle-mistake"; tag: string }
  | { action: "self-score"; score: number | null }
  | { action: "skip"; input: string; durationMs: number; countHint?: boolean };

export type PracticeAction = PracticeActionPayload & { operationId?: string };

export interface PracticeActionResult {
  ok?: boolean;
  cycleStartedAt?: string;
  eventId?: string;
  ts?: string;
}

export interface PracticeActionOutcome {
  ok: boolean;
  data: PracticeActionResult | null;
  status: number | null;
  error: string | null;
  timedOut: boolean;
}

export function getProblemCycles(doc: DrillDocument): Record<string, string | null> {
  return Object.fromEntries(doc.problems.map((p) => [p.id, p.state?.cycleStartedAt ?? null]));
}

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
  // A disclosure is one logical operation per problem and cycle, including retries.
  const operationId = action.operationId ?? (
    action.action === "hint" || action.action === "setup" || action.action === "steps"
      ? action.action
      : undefined
  );
  const sendRequest = async (): Promise<PracticeActionOutcome> => {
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
    return {
      ok: res.ok,
      data: res.ok ? res.data : null,
      status: res.status,
      error: res.error,
      timedOut: res.timedOut,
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
