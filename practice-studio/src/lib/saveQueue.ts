import type { DrillDocument } from "../types/drill";

export const DEFAULT_SAVE_TIMEOUT_MS = 15_000;

export interface SaveQueueOptions {
  fetchFn?: typeof fetch;
  debounceMs?: number;
  timeoutMs?: number;
  /** Max retries for a document after a 5xx / network failure before the error is surfaced. */
  maxRetries?: number;
  /** Base backoff for retries (doubles each attempt, capped at 30 s). */
  retryBaseMs?: number;
  /** Called when a document is given up on (permanent 4xx, or retries exhausted). */
  onError?: (info: { drillId: string; status: number; permanent: boolean }) => void;
}

export interface SaveQueue {
  /** Schedule a debounced autosave; latest document always wins. */
  enqueue(doc: DrillDocument): void;
  /**
   * Persist immediately through the serialized save queue, cancelling any pending
   * debounce timer so the same document is never posted twice. Resolves once the
   * POST containing this version (or a newer superseding document) has finished.
   */
  saveNow(doc?: DrillDocument): Promise<boolean>;
  /** Flush any pending debounced save and wait until all in-flight saves finish. */
  flush(): Promise<boolean>;
  /**
   * Synchronously send every unsent document (pending and drill-switched) with `keepalive`
   * so the request survives page hide, unload, or unmount. Never waits; safe in event handlers.
   */
  flushOnHide(): void;
  /** Cancel any pending debounce timer without firing a network request. */
  dispose(): void;
}

interface Waiter {
  targetVersion: number;
  resolve: (ok: boolean) => void;
}

/**
 * Single ordered save queue for `/api/save-state`:
 * - Serializes POST requests so an earlier slow request can never overtake a newer one.
 * - Coalesces intermediate snapshots so the latest document always wins.
 * - Flushes the previous drill immediately if a different `drillId` is enqueued.
 * - Lets callers (e.g. reveal or Notion sync) await the exact save that unlocks their next step.
 */
export function createSaveQueue(options: SaveQueueOptions = {}): SaveQueue {
  const fetchFn = options.fetchFn ?? fetch;
  const debounceMs = options.debounceMs ?? 400;
  const timeoutMs = options.timeoutMs ?? DEFAULT_SAVE_TIMEOUT_MS;
  const maxRetries = options.maxRetries ?? 5;
  const retryBaseMs = options.retryBaseMs ?? 1000;

  let timer: ReturnType<typeof setTimeout> | null = null;
  let pendingDoc: DrillDocument | null = null;
  const switchedDocs: DrillDocument[] = [];
  let version = 0;
  let completedVersion = 0;
  let lastOk = true;
  let draining: Promise<void> | null = null;
  const waiters: Waiter[] = [];

  const clearTimer = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };

  const resolveReadyWaiters = () => {
    for (let i = waiters.length - 1; i >= 0; i -= 1) {
      if (waiters[i].targetVersion <= completedVersion) {
        const w = waiters[i];
        waiters.splice(i, 1);
        w.resolve(lastOk);
      }
    }
  };

  /** Browsers cap keepalive request bodies at ~64 KB; stay safely under it (bytes, not chars). */
  const KEEPALIVE_MAX_BYTES = 60_000;
  let hideMode = false;

  const resolveAllWaiters = (ok: boolean) => {
    while (waiters.length > 0) waiters.shift()!.resolve(ok);
  };

  /**
   * Page hide / unload / unmount: never POST outside the serialized drain (an older doc could land
   * last). Mark hide mode and drain now; in-flight POST finishes first, then the newest doc is sent
   * with keepalive when it fits, otherwise as a normal POST. The doc stays queued until it succeeds.
   */
  const flushOnHide = () => {
    clearTimer();
    if (switchedDocs.length === 0 && pendingDoc === null && retryHold.size === 0) return;
    hideMode = true;
    if (retryHold.size > 0) {
      // A held doc in backoff must be re-sent now, through the same serialized drain.
      if (retryTimer !== null) {
        clearTimeout(retryTimer);
        retryTimer = null;
      }
      fireRetry();
    } else {
      void startDrain();
    }
  };

  /** Resolves the HTTP status, or 0 for a network error / timeout. */
  const postDoc = async (doc: DrillDocument): Promise<number> => {
    const body = JSON.stringify(doc);
    const keepalive =
      hideMode &&
      (typeof TextEncoder === "undefined" || new TextEncoder().encode(body).length < KEEPALIVE_MAX_BYTES);
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    let timeoutHandle: ReturnType<typeof setTimeout> | null = null;
    try {
      const fetchPromise = fetchFn("/api/save-state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        ...(keepalive ? { keepalive: true } : {}),
        ...(controller ? { signal: controller.signal } : {}),
      });
      if (typeof timeoutMs === "number" && Number.isFinite(timeoutMs) && timeoutMs > 0) {
        const timeoutPromise = new Promise<never>((_, reject) => {
          timeoutHandle = setTimeout(() => {
            timeoutHandle = null;
            controller?.abort();
            reject(new Error("Save timed out"));
          }, timeoutMs);
        });
        fetchPromise.catch(() => {});
        const res = await Promise.race([fetchPromise, timeoutPromise]);
        return res.ok ? 200 : res.status || 500;
      }
      const res = await fetchPromise;
      return res.ok ? 200 : res.status || 500;
    } catch {
      return 0;
    } finally {
      if (timeoutHandle !== null) {
        clearTimeout(timeoutHandle);
        timeoutHandle = null;
      }
    }
  };

  // Unsaved docs that failed with a retryable error, per drill, so one failing drill never blocks another.
  const retryHold = new Map<string, DrillDocument>();
  // Per-drill sequence: an older document must never be posted after a newer one.
  let seqCounter = 0;
  const docSeq = new WeakMap<DrillDocument, number>();
  const latestSeq = new Map<string, number>();
  const isStale = (doc: DrillDocument) => (docSeq.get(doc) ?? 0) < (latestSeq.get(doc.drillId) ?? 0);
  const attempts = new Map<string, number>();
  let retryTimer: ReturnType<typeof setTimeout> | null = null;

  const giveUp = (doc: DrillDocument, status: number, permanent: boolean) => {
    attempts.delete(doc.drillId);
    console.warn(
      `[saveQueue] giving up on ${doc.drillId}: ${permanent ? "permanent" : "retries exhausted"} (status ${status})`
    );
    options.onError?.({ drillId: doc.drillId, status, permanent });
  };

  const fireRetry = () => {
    retryTimer = null;
    for (const [drillId, doc] of Array.from(retryHold.entries())) {
      retryHold.delete(drillId);
      if (isStale(doc) || (pendingDoc && pendingDoc.drillId === drillId)) continue; // newer doc supersedes
      if (!pendingDoc) pendingDoc = doc;
      else switchedDocs.push(doc);
    }
    void startDrain();
  };

  const holdForRetry = (doc: DrillDocument, status: number): boolean => {
    const n = (attempts.get(doc.drillId) ?? 0) + 1;
    if (n > maxRetries) {
      giveUp(doc, status, false);
      return false;
    }
    attempts.set(doc.drillId, n);
    retryHold.set(doc.drillId, doc);
    if (retryTimer === null) {
      retryTimer = setTimeout(fireRetry, Math.min(30_000, retryBaseMs * 2 ** (n - 1)));
    }
    return true;
  };

  const startDrain = (): Promise<void> => {
    if (draining) return draining;
    draining = (async () => {
      try {
        while (switchedDocs.length > 0 || pendingDoc !== null) {
          if (switchedDocs.length > 0) {
            const prevDrillDoc = switchedDocs.shift()!;
            if (isStale(prevDrillDoc)) continue; // a newer doc for this drill exists; never post the older one
            const status = await postDoc(prevDrillDoc);
            if (status === 200) {
              attempts.delete(prevDrillDoc.drillId);
              retryHold.delete(prevDrillDoc.drillId);
            } else if (status >= 400 && status < 500 && status !== 408 && status !== 429) {
              giveUp(prevDrillDoc, status, true);
            } else if (!isStale(prevDrillDoc)) {
              holdForRetry(prevDrillDoc, status);
            }
            continue;
          }
          const docToSave = pendingDoc!;
          const docVersion = version;
          pendingDoc = null;
          const status = await postDoc(docToSave);
          if (status === 200) {
            attempts.delete(docToSave.drillId);
            retryHold.delete(docToSave.drillId);
            completedVersion = Math.max(completedVersion, docVersion);
            lastOk = true;
          } else {
            lastOk = false;
            const permanent = status >= 400 && status < 500 && status !== 408 && status !== 429;
            if (permanent) {
              giveUp(docToSave, status, true);
              completedVersion = Math.max(completedVersion, docVersion);
            } else if (!isStale(docToSave)) {
              if (!holdForRetry(docToSave, status)) {
                completedVersion = Math.max(completedVersion, docVersion);
              } else {
                resolveAllWaiters(false); // reported now; the held doc is retried in the background
              }
            } else {
              completedVersion = Math.max(completedVersion, docVersion); // superseded by a newer doc
            }
          }
          resolveReadyWaiters();
        }
      } finally {
        draining = null;
        hideMode = false; // later retries use a normal POST
        if (switchedDocs.length > 0 || pendingDoc !== null) void startDrain();
      }
    })();
    return draining;
  };

  const queueDoc = (doc: DrillDocument) => {
    retryHold.delete(doc.drillId); // a newer snapshot supersedes a held retry
    seqCounter += 1;
    docSeq.set(doc, seqCounter);
    latestSeq.set(doc.drillId, seqCounter);
    if (pendingDoc && pendingDoc.drillId !== doc.drillId) {
      switchedDocs.push(pendingDoc);
      pendingDoc = null;
      clearTimer();
      void startDrain();
    }
    pendingDoc = doc;
    version += 1;
  };

  const enqueue = (doc: DrillDocument) => {
    queueDoc(doc);
    clearTimer();
    timer = setTimeout(() => {
      timer = null;
      void startDrain();
    }, debounceMs);
  };

  const saveNow = (doc?: DrillDocument): Promise<boolean> => {
    if (doc) {
      queueDoc(doc);
    }
    clearTimer();
    if (retryHold.size > 0) {
      // An explicit save/flush retries held documents right away instead of waiting for the backoff.
      if (retryTimer !== null) {
        clearTimeout(retryTimer);
        retryTimer = null;
      }
      fireRetry();
    }
    const targetVersion = version;
    if (
      targetVersion <= completedVersion &&
      !draining &&
      switchedDocs.length === 0 &&
      pendingDoc === null
    ) {
      return Promise.resolve(lastOk);
    }
    return new Promise<boolean>((resolve) => {
      waiters.push({ targetVersion, resolve });
      void startDrain();
    });
  };

  const flush = (): Promise<boolean> => saveNow();

  const dispose = () => {
    clearTimer();
    if (retryTimer !== null) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
  };

  return {
    enqueue,
    saveNow,
    flush,
    flushOnHide,
    dispose,
  };
}
