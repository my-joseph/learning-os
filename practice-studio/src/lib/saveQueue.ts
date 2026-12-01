import type { DrillDocument } from "../types/drill";

export const DEFAULT_SAVE_TIMEOUT_MS = 15_000;

export interface SaveQueueOptions {
  fetchFn?: typeof fetch;
  debounceMs?: number;
  timeoutMs?: number;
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
    if (switchedDocs.length === 0 && pendingDoc === null) return;
    hideMode = true;
    void startDrain();
  };

  const postDoc = async (doc: DrillDocument): Promise<boolean> => {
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
        return res.ok;
      }
      const res = await fetchPromise;
      return res.ok;
    } catch {
      return false;
    } finally {
      if (timeoutHandle !== null) {
        clearTimeout(timeoutHandle);
        timeoutHandle = null;
      }
    }
  };

  const scheduleRetry = () => {
    if (timer !== null) return;
    timer = setTimeout(() => {
      timer = null;
      void startDrain();
    }, Math.max(1000, debounceMs));
  };

  const startDrain = (): Promise<void> => {
    if (draining) return draining;
    draining = (async () => {
      try {
        while (switchedDocs.length > 0 || pendingDoc !== null) {
          if (switchedDocs.length > 0) {
            const prevDrillDoc = switchedDocs.shift()!;
            const okPrev = await postDoc(prevDrillDoc);
            if (!okPrev) {
              // Keep the unsaved doc; retry later instead of losing it.
              switchedDocs.unshift(prevDrillDoc);
              lastOk = false;
              resolveAllWaiters(false);
              scheduleRetry();
              break;
            }
            continue;
          }
          const docToSave = pendingDoc!;
          const docVersion = version;
          pendingDoc = null;
          const ok = await postDoc(docToSave);
          if (!ok) {
            lastOk = false;
            if (pendingDoc === null) {
              pendingDoc = docToSave;
            } else if ((pendingDoc as DrillDocument).drillId !== docToSave.drillId) {
              switchedDocs.unshift(docToSave);
            }
            resolveAllWaiters(false);
            scheduleRetry();
            break;
          }
          completedVersion = Math.max(completedVersion, docVersion);
          lastOk = true;
          resolveReadyWaiters();
        }
      } finally {
        draining = null;
        if (switchedDocs.length === 0 && pendingDoc === null) hideMode = false;
        else if (switchedDocs.length > 0 && timer === null) {
          void startDrain();
        }
      }
    })();
    return draining;
  };

  const queueDoc = (doc: DrillDocument) => {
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
  };

  return {
    enqueue,
    saveNow,
    flush,
    flushOnHide,
    dispose,
  };
}
