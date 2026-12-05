import { fetchRevealJson, REVEAL_TIMEOUT_MS } from "@/lib/revealClient";

type PracticeAction =
  | { action: "reset" | "reset-all" | "start-review" | "reset-review" | "hint" | "setup" | "steps" }
  | { action: "toggle-mistake"; tag: string }
  | { action: "self-score"; score: number | null }
  | { action: "skip"; input: string; durationMs: number; countHint?: boolean };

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

const pending = new Map<string, Promise<PracticeActionOutcome>>();

export async function waitForPracticeAction(drillId: string, qid: string): Promise<void> {
  await pending.get(drillId + "/" + qid);
}

/**
 * Send one serialized `/api/reveal` POST practice action with a bounded timeout so a hung
 * request never permanently wedges the per-problem queue.
 */
export function sendPracticeActionDetailed(
  drillId: string,
  qid: string,
  action: PracticeAction,
  cycleStartedAt?: string | null,
  fetchFn: typeof fetch = fetch,
  timeoutMs: number = REVEAL_TIMEOUT_MS
): Promise<PracticeActionOutcome> {
  const key = drillId + "/" + qid;
  const request = (pending.get(key) ?? Promise.resolve(null)).then(async (): Promise<PracticeActionOutcome> => {
    const res = await fetchRevealJson<PracticeActionResult>("/api/reveal", {
      init: {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ drillId, qid, cycleStartedAt, ...action }),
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
  });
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
