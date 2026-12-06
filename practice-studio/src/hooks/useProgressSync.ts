"use client";

import { useState, useRef, useCallback, useEffect } from "react";
import { DrillDocument, SessionSummary } from "@/types/drill";
import { plainTitle } from "@/lib/titleText";
import { isLabId } from "@/lib/routes";
import { createSaveQueue, type SaveQueue } from "@/lib/saveQueue";
import {
  buildSyncPayload,
  computeSessionMetrics,
  summaryFingerprint,
  type SessionMetrics,
} from "@/lib/sessionSummary";
import { PracticeStatusOverride, StatusMessage } from "./types";

export { computeSessionMetrics, type SessionMetrics };

export type SyncPhase =
  | "idle"
  | "syncing"
  | "synced"
  | "partial"
  | "degraded"
  | "error"
  | "offline"
  | "dryRun";

export interface UnitReviewResult {
  mastery: number;
  lastReviewed: string;
  nextReview: string;
  masteryCap?: { capped: boolean; reason: string } | null;
}

export interface SyncProgressInfo {
  step: number;
  total: number;
  stage: string;
  label: string;
}

export interface SyncState {
  phase: SyncPhase;
  at?: string | null;
  unitReviews?: Record<string, UnitReviewResult>;
  drillPageId?: string | null;
  message?: string | null;
  failedSteps?: string[];
  isPilot?: boolean;
  progress?: SyncProgressInfo | null;
  timedOut?: boolean;
}

export const INITIAL_SYNC_STATE: SyncState = { phase: "idle" };

/** Client-side ceiling slightly above the server's 90s subprocess timeout so `/api/sync-notion` can never hang in `syncing`. */
export const DEFAULT_SYNC_TIMEOUT_MS = 100_000;
/** Maximum client wait without any feedback/chunk from the server (matches the 90s server subprocess deadline). */
export const DEFAULT_SYNC_FEEDBACK_TIMEOUT_MS = 90_000;

interface UseProgressSyncOptions {
  setStatus: React.Dispatch<React.SetStateAction<StatusMessage | null>>;
}

interface ConfirmSyncCallbacks {
  getLatestDrill?: () => DrillDocument | null;
  onDrillUpdated: (doc: DrillDocument) => void;
  onSynced: (drillId: string) => Promise<void>;
}

/**
 * Merge a Notion sync stamp (`sessionSummary`) into the latest in-memory drill document.
 * Returns null if the learner has switched to a different drill, preserving any edits
 * made while the sync was in flight.
 */
export function mergeSyncStampIntoLatestDrill(
  latestDrill: DrillDocument | null,
  syncedDrillId: string,
  stampedSummary: SessionSummary
): DrillDocument | null {
  if (!latestDrill || latestDrill.drillId !== syncedDrillId) {
    return null;
  }
  return {
    ...latestDrill,
    sessionSummary: stampedSummary,
    notionSyncProblems: undefined,
  };
}

export interface SyncResponseLike {
  ok?: boolean;
  dryRun?: boolean;
  pilotSkipped?: boolean;
  degraded?: boolean;
  partial?: boolean;
  failedSteps?: string[];
  timedOut?: boolean;
  warning?: string;
  error?: string;
  drillPageId?: string | null;
  parentPageId?: string | null;
  syncedToNotionAt?: string | null;
  notionPageId?: string | null;
  syncedFingerprint?: string | null;
  unitReviews?: Record<string, UnitReviewResult>;
}

/** Build the status toast message after a Notion sync response (handling dry-run and pilot mode). */
export function formatSyncToast(
  data: SyncResponseLike,
  drillTitle: string,
  unitCode: string,
  liveScore: number,
  maxScore: number,
  accuracyPct: number
): StatusMessage {
  if (data.dryRun || data.pilotSkipped) {
    return {
      text: `Dry run — nothing written to Notion (${liveScore}/${maxScore} · ${accuracyPct}% saved locally).`,
      type: "warn",
    };
  }
  const cleanTitle = plainTitle(drillTitle) || unitCode;
  if (data.partial) {
    if (data.timedOut) {
      return { text: `Notion sync timed out. Retry to finish syncing ${cleanTitle}.`, type: "warn" };
    }
    return { text: `Synced with problems. Retry to finish syncing ${cleanTitle}.`, type: "warn" };
  }
  if (data.degraded) {
    // Saved locally, but Notion was unreachable (or no token): do not report it as synced.
    if (data.timedOut) {
      return {
        text: `Notion sync timed out. Saved ${cleanTitle} locally — retry when ready.`,
        type: "warn",
      };
    }
    return {
      text: `Saved ${cleanTitle} locally, but Notion was not updated: ${data.warning || "Notion unavailable"}`,
      type: "warn",
    };
  }
  if (data.warning) return { text: data.warning, type: "warn" };
  return {
    text: `Synced ${cleanTitle} (${liveScore}/${maxScore} · ${accuracyPct}%) to Notion Database & ${unitCode} Mistake Log!`,
    type: "pass",
  };
}

export interface ExecuteNotionSyncResult {
  syncState: SyncState;
  toast: StatusMessage | null;
  stampedDoc: DrillDocument | null;
  stampedSummary?: SessionSummary | null;
  postedPayload: DrillDocument | null;
  ignored?: boolean;
}

/**
 * Pure async coordinator for syncing a drill to `/api/sync-notion` and adopting
 * server-persisted `syncedToNotionAt`, `notionPageId`, and `syncedFingerprint`
 * ONLY on a real non-degraded, non-dry-run, non-pilot success.
 */
export async function executeNotionSync(options: {
  currentDrill: DrillDocument;
  statusOverride: PracticeStatusOverride;
  fetchFn?: typeof fetch;
  getLatestDrill?: () => DrillDocument | null;
  isOffline?: boolean;
  nowIso?: string;
  attemptDate?: string;
  timeoutMs?: number;
  onProgress?: (progress: SyncProgressInfo) => void;
}): Promise<ExecuteNotionSyncResult> {
  const {
    currentDrill,
    statusOverride,
    fetchFn = fetch,
    getLatestDrill,
    isOffline = typeof navigator !== "undefined" && navigator.onLine === false,
    nowIso = new Date().toISOString(),
    attemptDate,
    timeoutMs = DEFAULT_SYNC_TIMEOUT_MS,
    onProgress,
  } = options;

  // Hard guard: labs are submitted via `labs/common/submit_lab.py` (`npm run submit`), never drill sync.
  if (isLabId(currentDrill.drillId)) {
    return {
      syncState: {
        phase: "error",
        message: "Labs must be submitted from the terminal with `npm run submit`.",
      },
      toast: {
        text: "Labs must be submitted from the terminal with `npm run submit`.",
        type: "warn",
      },
      stampedDoc: null,
      postedPayload: null,
    };
  }

  if (isOffline) {
    return {
      syncState: {
        phase: "offline",
        message: "You're offline.",
      },
      toast: {
        text: "You're offline. Your progress is saved locally.",
        type: "fail",
      },
      stampedDoc: null,
      postedPayload: null,
    };
  }

  const fullDocToSync = buildSyncPayload(currentDrill, statusOverride, {
    attemptDate,
  });
  const { score: liveScore, maxScore, accuracyPct } = fullDocToSync.sessionSummary;
  const drillLabel =
    plainTitle(currentDrill.unitTitle) || currentDrill.unitCode || currentDrill.drillId;

  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  let timedOut = false;
  let timeoutHandle: ReturnType<typeof setTimeout> | null = null;
  let feedbackHandle: ReturnType<typeof setTimeout> | null = null;
  let rejectTimeout: ((err: Error) => void) | null = null;
  const hasTimeout = typeof timeoutMs === "number" && Number.isFinite(timeoutMs) && timeoutMs > 0;
  const feedbackTimeoutMs = hasTimeout ? Math.min(timeoutMs, DEFAULT_SYNC_FEEDBACK_TIMEOUT_MS) : 0;

  const triggerTimeout = (ms: number) => {
    timedOut = true;
    controller?.abort();
    const label = ms >= 1_000 ? `${Math.round(ms / 1_000)}s` : `${ms}ms`;
    rejectTimeout?.(new Error(`Notion sync timed out after ${label}.`));
  };

  const resetFeedbackTimer = () => {
    if (!hasTimeout || feedbackTimeoutMs <= 0) return;
    if (feedbackHandle !== null) clearTimeout(feedbackHandle);
    feedbackHandle = setTimeout(() => {
      feedbackHandle = null;
      triggerTimeout(feedbackTimeoutMs);
    }, feedbackTimeoutMs);
  };

  const timeoutPromise = hasTimeout
    ? new Promise<never>((_, reject) => {
        rejectTimeout = reject;
        timeoutHandle = setTimeout(() => {
          timeoutHandle = null;
          triggerTimeout(timeoutMs);
        }, timeoutMs);
        resetFeedbackTimer();
      })
    : null;

  const raceTimeout = <T,>(promise: Promise<T>): Promise<T> => {
    if (!timeoutPromise) return promise;
    promise.catch(() => {});
    return Promise.race([promise, timeoutPromise]);
  };

  let res: Response;
  let data: SyncResponseLike;
  let httpOk: boolean;
  let httpStatus: number;
  try {
    const fetchPromise = fetchFn("/api/sync-notion", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/x-ndjson, application/json",
      },
      body: JSON.stringify(fullDocToSync),
      ...(controller ? { signal: controller.signal } : {}),
    });

    res = await raceTimeout(fetchPromise);
    resetFeedbackTimer();
    httpOk = res.ok;
    httpStatus = res.status;

    const contentType = res.headers.get("content-type") || "";
    if (contentType.includes("application/x-ndjson") && res.body) {
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finalEvent: { status?: number; body?: SyncResponseLike } | null = null;
      const processLine = (rawLine: string) => {
        const line = rawLine.trim();
        if (!line) return;
        const parsed = JSON.parse(line) as {
          type?: string;
          step?: number;
          total?: number;
          stage?: string;
          label?: string;
          status?: number;
          body?: SyncResponseLike;
        };
        if (parsed.type === "progress") {
          onProgress?.({
            step: Number(parsed.step ?? 0),
            total: Number(parsed.total ?? 0),
            stage: String(parsed.stage ?? ""),
            label: String(parsed.label ?? ""),
          });
        } else if (parsed.type === "result") {
          finalEvent = parsed;
        }
      };

      while (true) {
        const { value, done } = await raceTimeout(reader.read());
        if (done) break;
        resetFeedbackTimer();
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split(/\r?\n/);
        buffer = lines.pop() ?? "";
        for (const line of lines) processLine(line);
      }
      buffer += decoder.decode();
      if (buffer.trim()) processLine(buffer);
      if (!finalEvent) {
        return {
          syncState: {
            phase: "error",
            message: "Sync stream ended unexpectedly.",
          },
          toast: {
            text: "Notion Sync error: Sync stream ended unexpectedly.",
            type: "fail",
          },
          stampedDoc: null,
          postedPayload: fullDocToSync,
        };
      }
      const ev = finalEvent as { status?: number; body?: SyncResponseLike };
      httpStatus = ev.status ?? res.status;
      httpOk = httpStatus >= 200 && httpStatus < 300;
      data = ev.body ?? {};
    } else {
      try {
        data = (await raceTimeout(res.json())) as SyncResponseLike;
      } catch {
        return {
          syncState: {
            phase: "error",
            message: `Sync failed (HTTP ${res.status}).`,
          },
          toast: {
            text: `Notion Sync error: HTTP ${res.status}`,
            type: "fail",
          },
          stampedDoc: null,
          postedPayload: fullDocToSync,
        };
      }
    }
  } catch (err: unknown) {
    if (timedOut) {
      const errMsg = err instanceof Error ? err.message : "Notion sync timed out.";
      return {
        syncState: {
          phase: "error",
          message: errMsg,
          timedOut: true,
        },
        toast: {
          text: `${errMsg} Your progress is saved locally — retry when ready.`,
          type: "fail",
        },
        stampedDoc: null,
        postedPayload: fullDocToSync,
      };
    }
    const isNetworkTypeError = err instanceof TypeError;
    const errMsg = err instanceof Error ? err.message : String(err);
    return {
      syncState: {
        phase: isNetworkTypeError ? "offline" : "error",
        message: isNetworkTypeError ? "You're offline." : errMsg,
      },
      toast: {
        text: isNetworkTypeError
          ? "You're offline. Your progress is saved locally."
          : `Notion Sync error: ${errMsg}`,
        type: "fail",
      },
      stampedDoc: null,
      postedPayload: fullDocToSync,
    };
  } finally {
    if (timeoutHandle !== null) {
      clearTimeout(timeoutHandle);
      timeoutHandle = null;
    }
    if (feedbackHandle !== null) {
      clearTimeout(feedbackHandle);
      feedbackHandle = null;
    }
  }

  if (!httpOk || (!data.ok && !data.partial)) {
    const errMsg = data.error || `Notion Sync failed (HTTP ${httpStatus})`;
    return {
      syncState: {
        phase: "error",
        message: errMsg,
        timedOut: Boolean(data.timedOut),
        failedSteps: data.failedSteps,
      },
      toast: {
        text: `Notion Sync error: ${errMsg}`,
        type: "fail",
      },
      stampedDoc: null,
      postedPayload: fullDocToSync,
    };
  }

  const toast = formatSyncToast(
    data,
    drillLabel,
    currentDrill.unitCode,
    liveScore,
    maxScore,
    accuracyPct
  );

  // Pilot mode or dry run: NEVER adopt or stamp syncedToNotionAt or syncedFingerprint.
  if (data.dryRun || data.pilotSkipped) {
    const isPilot = Boolean(data.pilotSkipped);
    return {
      syncState: {
        phase: "dryRun",
        isPilot,
        message: isPilot
          ? "Pilot mode: nothing was written to Notion."
          : "Dry run: nothing was written to Notion.",
      },
      toast,
      stampedDoc: null,
      postedPayload: fullDocToSync,
    };
  }

  if (data.partial) {
    return {
      syncState: {
        phase: "partial",
        failedSteps: data.failedSteps,
        ...(data.timedOut ? { timedOut: true } : {}),
      },
      toast,
      stampedDoc: null,
      postedPayload: fullDocToSync,
    };
  }

  // Degraded (saved locally, Notion unreachable): NEVER adopt or stamp syncedToNotionAt or syncedFingerprint.
  if (data.degraded) {
    return {
      syncState: {
        phase: "degraded",
        message: data.warning || "Notion unavailable.",
        ...(data.timedOut ? { timedOut: true } : {}),
      },
      toast,
      stampedDoc: null,
      postedPayload: fullDocToSync,
    };
  }

  // Real successful Notion sync: adopt server-persisted stamps into the LATEST in-memory drill doc.
  const syncedAt =
    typeof data.syncedToNotionAt === "string" && data.syncedToNotionAt.trim()
      ? data.syncedToNotionAt.trim()
      : nowIso;

  const drillPageId =
    (typeof data.notionPageId === "string" && data.notionPageId.trim()) ||
    (typeof data.drillPageId === "string" && data.drillPageId.trim()) ||
    currentDrill.sessionSummary?.notionPageId ||
    null;

  const syncedFingerprint =
    typeof data.syncedFingerprint === "string" && data.syncedFingerprint.trim()
      ? data.syncedFingerprint.trim()
      : summaryFingerprint(fullDocToSync.sessionSummary);

  const stampedSummary: SessionSummary = {
    ...fullDocToSync.sessionSummary,
    syncedToNotionAt: syncedAt,
    notionPageId: drillPageId,
    syncedFingerprint,
  };

  const unitReviews =
    data.unitReviews && typeof data.unitReviews === "object"
      ? data.unitReviews
      : undefined;

  const latestTarget = getLatestDrill
    ? mergeSyncStampIntoLatestDrill(getLatestDrill(), currentDrill.drillId, stampedSummary)
    : {
        ...fullDocToSync,
        sessionSummary: stampedSummary,
        notionSyncProblems: undefined,
      };

  // Learner switched to a different drill while the sync was in flight: ignore UI update
  // (the server already persisted the sync stamps on disk).
  if (!latestTarget) {
    return {
      syncState: {
        phase: "synced",
        at: syncedAt,
        unitReviews,
        drillPageId,
      },
      toast,
      stampedDoc: null,
      stampedSummary: null,
      postedPayload: fullDocToSync,
      ignored: true,
    };
  }

  return {
    syncState: {
      phase: "synced",
      at: syncedAt,
      unitReviews,
      drillPageId,
    },
    toast,
    stampedDoc: latestTarget,
    stampedSummary,
    postedPayload: fullDocToSync,
  };
}

/** Manage ordered local progress autosave and Notion sync payloads. */
export function useProgressSync({ setStatus }: UseProgressSyncOptions) {
  const [statusOverride, setStatusOverride] = useState<PracticeStatusOverride>(null);
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncState, setSyncState] = useState<SyncState>(INITIAL_SYNC_STATE);
  const saveQueueRef = useRef<SaveQueue | null>(null);
  const setStatusRef = useRef(setStatus);
  setStatusRef.current = setStatus;
  const syncingRef = useRef(false);
  const syncGenRef = useRef(0);

  const getSaveQueue = useCallback((): SaveQueue => {
    if (!saveQueueRef.current) {
      saveQueueRef.current = createSaveQueue({
        onError: ({ drillId, permanent }) =>
          setStatusRef.current({
            text: permanent
              ? `Could not save ${drillId}: the server rejected it.`
              : `Could not save ${drillId} after several retries. Your changes are still on screen; check the server.`,
            type: "fail",
          }),
      });
    }
    return saveQueueRef.current;
  }, []);

  useEffect(() => {
    const flushOnHide = () => saveQueueRef.current?.flushOnHide();
    const onVisibility = () => {
      if (document.visibilityState === "hidden") flushOnHide();
    };
    window.addEventListener("pagehide", flushOnHide);
    window.addEventListener("beforeunload", flushOnHide);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("pagehide", flushOnHide);
      window.removeEventListener("beforeunload", flushOnHide);
      document.removeEventListener("visibilitychange", onVisibility);
      // Unmount must not drop a pending note: send it before cancelling the timer.
      saveQueueRef.current?.flushOnHide();
      saveQueueRef.current?.dispose();
    };
  }, []);

  const resetSyncState = useCallback(() => {
    syncGenRef.current += 1;
    syncingRef.current = false;
    setIsSyncing(false);
    setSyncState(INITIAL_SYNC_STATE);
  }, []);

  const flushAutoSave = useCallback(async () => {
    await getSaveQueue().flush();
  }, [getSaveQueue]);

  const saveNow = useCallback(
    (doc?: DrillDocument) => getSaveQueue().saveNow(doc),
    [getSaveQueue]
  );

  const triggerAutoSave = useCallback(
    (updatedDoc: DrillDocument) => {
      getSaveQueue().enqueue(updatedDoc);
    },
    [getSaveQueue]
  );

  const confirmSyncToNotion = useCallback(
    async (
      currentDrill: DrillDocument | null,
      { getLatestDrill, onDrillUpdated, onSynced }: ConfirmSyncCallbacks
    ) => {
      if (syncingRef.current || !currentDrill || isLabId(currentDrill.drillId)) return;

      const syncedDrillId = currentDrill.drillId;
      const syncGen = syncGenRef.current;
      const { liveScore, maxScore } = computeSessionMetrics(currentDrill, statusOverride);
      const drillLabel =
        plainTitle(currentDrill.unitTitle) || currentDrill.unitCode || currentDrill.drillId;

      syncingRef.current = true;
      setIsSyncing(true);
      setSyncState({
        phase: "syncing",
        progress: { step: 0, total: 0, stage: "saving", label: "Saving local progress…" },
      });
      setStatus({
        text: `Syncing ${drillLabel} (${liveScore}/${maxScore}) to Notion...`,
        type: "warn",
      });

      try {
        const docToSync = getLatestDrill?.() ?? currentDrill;
        const saved = await saveNow(docToSync);
        if (
          syncGenRef.current !== syncGen ||
          (getLatestDrill && getLatestDrill()?.drillId !== syncedDrillId)
        ) {
          if (syncGenRef.current === syncGen) {
            setSyncState(INITIAL_SYNC_STATE);
          }
          return;
        }
        if (!saved) {
          throw new Error("Progress could not be saved. Try syncing again.");
        }
        const result = await executeNotionSync({
          currentDrill: docToSync,
          statusOverride,
          getLatestDrill,
          onProgress: (progress) => {
            if (
              syncGenRef.current === syncGen &&
              (!getLatestDrill || getLatestDrill()?.drillId === syncedDrillId)
            ) {
              setSyncState({ phase: "syncing", progress });
            }
          },
        });

        // Ignore the result if the learner switched drills while the sync ran.
        if (
          result.ignored ||
          syncGenRef.current !== syncGen ||
          (getLatestDrill && getLatestDrill()?.drillId !== syncedDrillId)
        ) {
          if (syncGenRef.current === syncGen) {
            setSyncState(INITIAL_SYNC_STATE);
          }
          return;
        }

        setSyncState(result.syncState);
        if (result.toast) {
          setStatus(result.toast);
        }
        if (result.stampedDoc) {
          onDrillUpdated(result.stampedDoc);
        }
        if (
          result.stampedDoc ||
          result.syncState.phase === "partial" ||
          result.syncState.phase === "degraded" ||
          result.syncState.phase === "dryRun"
        ) {
          try {
            await onSynced(syncedDrillId);
          } catch {
            // Non-fatal: drill list refresh failure must not revert sync state.
          }
        }
      } catch (err: unknown) {
        if (syncGenRef.current === syncGen) {
          const errMsg = err instanceof Error ? err.message : String(err);
          setSyncState({
            phase: "error",
            message: errMsg || "Notion sync failed.",
          });
          setStatus({
            text: `Notion Sync error: ${errMsg || "Notion sync failed."}`,
            type: "fail",
          });
        }
      } finally {
        if (syncGenRef.current === syncGen) {
          syncingRef.current = false;
          setIsSyncing(false);
        }
      }
    },
    [saveNow, setStatus, statusOverride]
  );

  return {
    statusOverride,
    setStatusOverride,
    isSyncing,
    syncState,
    resetSyncState,
    triggerAutoSave,
    saveNow,
    flushAutoSave,
    confirmSyncToNotion,
  };
}
