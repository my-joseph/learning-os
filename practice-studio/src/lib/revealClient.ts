export const REVEAL_TIMEOUT_MS = 8_000;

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
}

/**
 * Emit a non-answer diagnostic log when an assist reveal request fails, times out, or is blocked.
 * Never logs prompts, hints, equations, steps, or answers.
 */
export function logRevealFailure(
  ctx: RevealLogContext & { status?: number | null; reason: string }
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

  try {
    const requestPromise = fetchFn(url, {
      ...init,
      ...(controller ? { signal: controller.signal } : {}),
    });

    let res: Response;
    if (typeof timeoutMs === "number" && Number.isFinite(timeoutMs) && timeoutMs > 0) {
      const timeoutPromise = new Promise<never>((_, reject) => {
        timeoutHandle = setTimeout(() => {
          timeoutHandle = null;
          timedOut = true;
          controller?.abort();
          reject(new Error("Reveal request timed out"));
        }, timeoutMs);
      });
      requestPromise.catch(() => {});
      res = await Promise.race([requestPromise, timeoutPromise]);
    } else {
      res = await requestPromise;
    }

    const parsed = (await res.json().catch(() => null)) as
      | (T & { error?: string })
      | null;

    if (!res.ok) {
      const serverMsg =
        parsed && typeof parsed.error === "string" && parsed.error.trim()
          ? parsed.error.trim()
          : null;
      const error = serverMsg || defaultErrorForStatus(res.status, fallbackError);
      if (logContext) {
        logRevealFailure({ ...logContext, status: res.status, reason: error });
      }
      return {
        ok: false,
        status: res.status,
        data: parsed,
        error,
        timedOut: false,
      };
    }

    return {
      ok: true,
      status: res.status,
      data: parsed,
      error: null,
      timedOut: false,
    };
  } catch (err: unknown) {
    const error = timedOut
      ? "Request timed out. Please try again."
      : "Couldn't reach the server. Please try again.";
    const reason = timedOut
      ? "timeout"
      : err instanceof Error
        ? err.message
        : String(err);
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
