export const REVEAL_TIMEOUT_MS = 8_000;
/** Hard ceiling for one assist reveal (queue wait + action + save + fetch + recovery). */
export const REVEAL_TOTAL_TIMEOUT_MS = 25_000;
let totalTimeoutOverrideMs: number | null = null;
/** The ceiling in force (the constant unless a test shortened it). */
export function getRevealTotalTimeoutMs(): number {
  return totalTimeoutOverrideMs ?? REVEAL_TOTAL_TIMEOUT_MS;
}
/** Test hook: shorten the ceiling so a held request can be checked without a 25 s wait. Pass null to restore. */
export function setRevealTotalTimeoutMsForTests(ms: number | null): void {
  totalTimeoutOverrideMs = ms;
}

export type RevealLogReason =
  | "timeout"
  | "http_4xx"
  | "http_5xx"
  | "network"
  | "parse";

export interface RevealLogContext {
  action: string;
  part: string;
  drillId?: string;
  qid?: string;
  isVariant?: boolean;
}

export interface RevealFetchResult<T = Record<string, unknown>> {
  ok: boolean;
  status: number | null;
  data: T | null;
  error: string | null;
  timedOut: boolean;
  cycleChanged?: boolean;
}

export function needsPracticeRecovery(result: Pick<RevealFetchResult<unknown>, "timedOut" | "cycleChanged">): boolean {
  return result.timedOut || result.cycleChanged === true;
}

/**
 * Emit a non-answer diagnostic log when an assist reveal request fails, times out, or is blocked.
 * Logs fixed reason codes only; never logs prompts, hints, equations, steps, answers, or error text.
 */
export function logRevealFailure(
  ctx: RevealLogContext & { status?: number | null; reason: RevealLogReason }
): void {
  if (typeof console === "undefined" || typeof console.warn !== "function") return;
  console.warn("[assist-reveal]", {
    action: ctx.action,
    part: ctx.part,
    drillId: ctx.drillId ?? null,
    qid: ctx.qid ?? null,
    isVariant: Boolean(ctx.isVariant),
    status: ctx.status ?? null,
    reason: ctx.reason,
  });
}

function defaultErrorForStatus(status: number, fallback: string): string {
  if (status === 403) return "This isn't unlocked yet.";
  if (status === 404) return "Content is unavailable for this question.";
  if (status === 409) return "The practice cycle changed. Please try again.";
  return fallback;
}

/**
 * Execute a reveal or practice-action HTTP request with a bounded AbortController timeout
 * and structured error classification so callers never hang or swallow failures silently.
 */
export async function fetchRevealJson<T = Record<string, unknown>>(
  url: string,
  options: {
    init?: RequestInit;
    fetchFn?: typeof fetch;
    timeoutMs?: number;
    logContext?: RevealLogContext;
    fallbackError?: string;
  } = {}
): Promise<RevealFetchResult<T>> {
  const {
    init,
    fetchFn = fetch,
    timeoutMs = REVEAL_TIMEOUT_MS,
    logContext,
    fallbackError = "Couldn't load this right now. Please try again.",
  } = options;

  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  const externalSignal = init?.signal;
  let timedOut = false;
  let timeoutHandle: ReturnType<typeof setTimeout> | null = null;

  const onExternalAbort = () => {
    controller?.abort();
  };
  if (externalSignal && controller) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  const fail = (reason: RevealLogReason, status: number | null, error: string): RevealFetchResult<T> => {
    if (logContext) logRevealFailure({ ...logContext, status, reason });
    return { ok: false, status, data: null, error, timedOut };
  };

  const readResponse = async (): Promise<RevealFetchResult<T>> => {
    const res = await fetchFn(url, {
      ...init,
      ...(controller ? { signal: controller.signal } : {}),
    });
    if (timedOut) throw new Error("Reveal deadline expired");
    if (!res.ok) {
      const cycleChanged = res.status === 409 &&
        (await res.json().catch(() => null))?.error === "The practice cycle has changed";
      if (timedOut) throw new Error("Reveal deadline expired");
      const result = fail(res.status < 500 ? "http_4xx" : "http_5xx", res.status,
        defaultErrorForStatus(res.status, fallbackError));
      return cycleChanged ? { ...result, cycleChanged } : result;
    }
    const parsed: unknown = await res.json().catch(() => null);
    if (timedOut) throw new Error("Reveal deadline expired");
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return fail("parse", res.status, fallbackError);
    }
    return { ok: true, status: res.status, data: parsed as T, error: null, timedOut: false };
  };

  try {
    if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) return await readResponse();
    const deadline = new Promise<RevealFetchResult<T>>((resolve) => {
      timeoutHandle = setTimeout(() => {
        timedOut = true;
        resolve(fail("timeout", null, "Request timed out. Please try again."));
        controller?.abort();
      }, timeoutMs);
    });
    return await Promise.race([readResponse(), deadline]);
  } catch {
    const error = timedOut
      ? "Request timed out. Please try again."
      : "Couldn't reach the server. Please try again.";
    const reason: RevealLogReason = timedOut ? "timeout" : "network";
    if (logContext) {
      logRevealFailure({ ...logContext, status: null, reason });
    }
    return {
      ok: false,
      status: null,
      data: null,
      error,
      timedOut,
    };
  } finally {
    if (timeoutHandle !== null) {
      clearTimeout(timeoutHandle);
      timeoutHandle = null;
    }
    if (externalSignal) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  }
}

/**
 * Resolve with `fallback` if `work` has not settled within `ms`. The work itself is not cancelled;
 * a rejection passes through. Used so a spinner can never wait on a call that has no deadline of
 * its own (a save queue, a state recovery).
 */
export function withDeadline<T, F>(work: Promise<T>, ms: number, fallback: F): Promise<T | F> {
  let handle: ReturnType<typeof setTimeout> | null = null;
  const deadline = new Promise<F>((resolve) => {
    handle = setTimeout(() => resolve(fallback), ms);
  });
  return Promise.race([work, deadline]).finally(() => {
    if (handle !== null) clearTimeout(handle);
  });
}
