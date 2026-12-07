import { createHash } from "node:crypto";
import fs from "node:fs";
import { NextRequest, NextResponse } from "next/server";
import {
  findCanonicalDrillFilePath,
  getDrillsDataDir,
  getPythonBin,
  getWorkspaceRoot,
  isPilotMode,
  isSafeId,
} from "@/lib/paths";
import {
  runNotionDrillSync,
  type NotionDrillSyncProcessResult,
  type NotionSyncProgressEvent,
  type NotionSyncRetry,
} from "@/lib/notionSyncRunner";
import {
  applyProgress,
  readPendingNotionSync,
  readProgress,
  stampSyncMetadata,
  writePendingNotionSync,
  writeProgress,
} from "@/lib/progress";
import { getNotionAttemptEvidence } from "@/lib/reviewGuard";
import { isLabId } from "@/lib/routes";
import { buildSessionSummary, getPersistedStatusOverride, summaryFingerprint } from "@/lib/sessionSummary";
import type { DrillDocument } from "@/types/drill";

const activeDrillSyncs = new Set<string>();

const STREAM_HEARTBEAT_MS = 15_000;

const DUPLICATE_PAGE_WARNING_RE =
  /^Found \d+ active Notion rows for [A-Za-z0-9_-]+\. Selected page [A-Za-z0-9_-]+\.$/;
const MISSING_DRILL_FIELDS_ERROR_RE =
  /^Drill is missing fields needed for the Notion page: [A-Za-z0-9_, .#()[\]+-]+$/;
const SAFE_SYNC_ERRORS = new Set([
  "Save an attempt or skip before syncing to Notion.",
]);

function safeSyncErrorMeta(err: unknown): { name: string; code?: string } {
  if (err && typeof err === "object") {
    const e = err as { name?: unknown; code?: unknown };
    return {
      name: typeof e.name === "string" ? e.name : "Error",
      ...(typeof e.code === "string" ? { code: e.code } : {}),
    };
  }
  return { name: "Error" };
}

function sanitizeSyncHelperResult(
  raw: Record<string, unknown>,
  drillId: string
): Record<string, unknown> {
  const { retry: _retry, localFilePath: _localFilePath, ...res } = raw;
  void _retry;
  void _localFilePath;

  if (typeof res.warning === "string" && !DUPLICATE_PAGE_WARNING_RE.test(res.warning)) {
    console.error("[sync-notion] sanitized helper warning", {
      drillId,
      degraded: Boolean(res.degraded),
      partial: Boolean(res.partial),
      failedSteps: res.failedSteps,
    });
    res.warning = res.degraded ? "Notion unavailable" : "Notion sync completed with a warning.";
  }
  if (
    typeof res.error === "string" &&
    !SAFE_SYNC_ERRORS.has(res.error) &&
    !MISSING_DRILL_FIELDS_ERROR_RE.test(res.error)
  ) {
    console.error("[sync-notion] sanitized helper error", {
      drillId,
      degraded: Boolean(res.degraded),
      partial: Boolean(res.partial),
      failedSteps: res.failedSteps,
    });
    res.error = "Notion sync failed. Please try again.";
  }
  return res;
}

function finalizeSyncProcessResult(params: {
  procResult: NotionDrillSyncProcessResult;
  drillId: string;
  unitCode: string;
  isDryRun: boolean;
  fingerprint: string;
  checkpointFingerprint: string;
  attemptDate?: string;
  hasPending: boolean;
}): { status: number; body: Record<string, unknown> } {
  const {
    procResult: { code, stdout, timedOut },
    drillId,
    unitCode,
    isDryRun,
    fingerprint,
    checkpointFingerprint,
    attemptDate,
    hasPending,
  } = params;

  if (timedOut) {
    console.error("[sync-notion] timed out", { drillId });
    return {
      status: 504,
      body: {
        ok: false,
        timedOut: true,
        error: "Notion sync timed out.",
      },
    };
  }

  if (code !== 0) {
    console.error("[sync-notion] helper exited non-zero", { drillId, code });
    return {
      status: 500,
      body: { ok: false, error: "Notion sync failed. Please try again." },
    };
  }

  try {
    const outputLines = stdout
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    const lastOutputLine = outputLines[outputLines.length - 1];
    if (!lastOutputLine) throw new Error("Sync helper produced no JSON output");
    const parsed = JSON.parse(lastOutputLine) as Record<string, unknown>;
    const retry = parsed.retry;
    const res = sanitizeSyncHelperResult(parsed, drillId);

    const isRealSync = !isDryRun && !res.dryRun && !res.pilotSkipped && !res.degraded;
    if (isRealSync && res.partial === true) {
      if (!retry || typeof retry !== "object") throw new Error("Partial sync result has no retry plan");
      writePendingNotionSync(drillId, {
        fingerprint: checkpointFingerprint,
        attemptDate,
        retry: retry as NotionSyncRetry,
      });
    }

    if (isRealSync && res.ok === true && !res.partial) {
      const rawPageId =
        (typeof res.drillPageId === "string" && res.drillPageId.trim()) ||
        (typeof res.notionPageId === "string" && res.notionPageId.trim()) ||
        null;
      const stamped = stampSyncMetadata(drillId, {
        notionPageId: rawPageId,
        syncedFingerprint: fingerprint,
        unitCode,
      });
      if (hasPending) writePendingNotionSync(drillId, null);
      return {
        status: 200,
        body: {
          ...res,
          syncedToNotionAt: stamped.syncedToNotionAt,
          notionPageId: stamped.notionPageId,
          syncedFingerprint: stamped.syncedFingerprint,
        },
      };
    }

    return { status: 200, body: res };
  } catch {
    return {
      status: 500,
      body: { ok: false, error: "Invalid response from sync helper." },
    };
  }
}

export async function POST(req: NextRequest) {
  let activeDrillId: string | undefined;
  let streamOwnsLock = false;
  try {
    const body = await req.json();
    const drillId = body?.drillId;

    if (!drillId) {
      return NextResponse.json({ ok: false, error: "Missing drillId" }, { status: 400 });
    }
    if (!isSafeId(drillId) || (body.unitCode && !isSafeId(body.unitCode))) {
      return NextResponse.json({ ok: false, error: "Invalid drillId or unitCode" }, { status: 400 });
    }
    if (isLabId(drillId)) {
      return NextResponse.json(
        {
          ok: false,
          error: "Labs must be submitted from the terminal with `npm run submit`, not drill sync.",
        },
        { status: 400 }
      );
    }

    const canonicalPath = findCanonicalDrillFilePath(drillId);
    if (!canonicalPath) {
      return NextResponse.json({ ok: false, error: "Drill not found" }, { status: 404 });
    }
    const canonical = JSON.parse(fs.readFileSync(canonicalPath, "utf-8")) as DrillDocument;
    const { unitCode } = canonical;
    const problemIds = Array.isArray(canonical.problems) ? canonical.problems.map((p) => p?.id) : [];
    if (
      canonical.drillId !== drillId || !isSafeId(unitCode) ||
      problemIds.length === 0 || !problemIds.every(isSafeId) ||
      new Set(problemIds).size !== problemIds.length
    ) {
      return NextResponse.json({ ok: false, error: "Drill content is incomplete" }, { status: 422 });
    }
    if (isPilotMode()) {
      return NextResponse.json({ ok: true, pilotSkipped: true });
    }
    if (activeDrillSyncs.has(drillId)) {
      return NextResponse.json({ ok: false, error: "This drill is already syncing." }, { status: 409 });
    }
    activeDrillSyncs.add(drillId);
    activeDrillId = drillId;

    // Only previously saved progress can supply evidence. Ignore embedded state in
    // content files and leave problem-state writes to the ordered autosave path.
    const progress = readProgress(drillId);
    const mergedDoc = applyProgress<DrillDocument>({
      ...canonical,
      problems: canonical.problems.map((problem) => ({
        ...problem,
        state: { userInput: "", score: null, divergedStep: null, mistakes: [] },
      })),
    }, progress?.drillId === drillId ? progress : null);
    const isPrg = mergedDoc.subject === "PRG";
    if (!mergedDoc.problems.some(({ state }) => {
      const { attempted, skipped } = getNotionAttemptEvidence(state, isPrg);
      return attempted || skipped;
    })) {
      return NextResponse.json(
        { ok: false, error: "Save an attempt or skip before syncing to Notion." },
        { status: 409 }
      );
    }

    const requestedDate = body.sessionSummary?.attemptDate;
    const attemptDate = typeof requestedDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(requestedDate)
      ? requestedDate
      : undefined;
    const sessionSummary = buildSessionSummary(
      mergedDoc, getPersistedStatusOverride(body.sessionSummary), { attemptDate }
    );
    const isDryRun =
      body.dryRun === true ||
      ["1", "true", "yes"].includes(process.env.NOTION_DRY_RUN?.toLowerCase() ?? "");
    const fingerprint = summaryFingerprint(sessionSummary);
    // Resume a checkpoint only for the same content and saved attempt evidence.
    const checkpointFingerprint = createHash("sha256")
      .update(JSON.stringify({ ...mergedDoc, sessionSummary: fingerprint }))
      .digest("hex");
    const pending = isDryRun ? null : readPendingNotionSync(drillId);
    const retrying = pending?.fingerprint === checkpointFingerprint ? pending : null;
    if (retrying?.attemptDate) sessionSummary.attemptDate = retrying.attemptDate;
    writeProgress({ drillId, unitCode, sessionSummary }, { allowSyncStampUpdate: false });
    const rootDir = getWorkspaceRoot();
    const wantsStream = req.headers.get("accept")?.includes("application/x-ndjson") ?? false;
    const syncOptions = {
      mergedDoc: { ...mergedDoc, sessionSummary },
      rootDir,
      pythonBin: getPythonBin(rootDir),
      dataDir: getDrillsDataDir(),
      isDryRun,
      retry: retrying?.retry,
    };
    const finalizeParams = {
      drillId,
      unitCode,
      isDryRun,
      fingerprint,
      checkpointFingerprint,
      attemptDate: sessionSummary.attemptDate ?? undefined,
      hasPending: Boolean(pending),
    };

    if (wantsStream) {
      streamOwnsLock = true;
      const lockedDrillId = drillId;
      const encoder = new TextEncoder();
      let streamClosed = false;
      let heartbeat: ReturnType<typeof setInterval> | null = null;
      const stopStream = () => {
        streamClosed = true;
        if (heartbeat !== null) {
          clearInterval(heartbeat);
          heartbeat = null;
        }
      };
      const stream = new ReadableStream<Uint8Array>({
        async start(controller) {
          let lastProgress: NotionSyncProgressEvent = {
            type: "progress",
            step: 1,
            total: 4,
            stage: "preparing",
            label: "Preparing Notion sync…",
          };
          const sendEvent = (obj: Record<string, unknown>) => {
            if (streamClosed) return;
            try {
              controller.enqueue(encoder.encode(`${JSON.stringify(obj)}\n`));
            } catch {
              stopStream();
            }
          };
          try {
            sendEvent(lastProgress as unknown as Record<string, unknown>);
            if (!streamClosed) {
              heartbeat = setInterval(() => {
                sendEvent({
                  ...lastProgress,
                  label: lastProgress.label || "Waiting for Notion…",
                });
              }, STREAM_HEARTBEAT_MS);
            }
            const procResult = await runNotionDrillSync({
              ...syncOptions,
              onProgress: (ev) => {
                lastProgress = ev;
                sendEvent(ev as unknown as Record<string, unknown>);
              },
            });
            const outcome = finalizeSyncProcessResult({ procResult, ...finalizeParams });
            sendEvent({ type: "result", status: outcome.status, body: outcome.body });
          } catch (err: unknown) {
            console.error("[sync-notion] stream error", {
              drillId: lockedDrillId,
              ...safeSyncErrorMeta(err),
            });
            sendEvent({
              type: "result",
              status: 500,
              body: { ok: false, error: "Notion sync failed. Please try again." },
            });
          } finally {
            const shouldClose = !streamClosed;
            stopStream();
            activeDrillSyncs.delete(lockedDrillId);
            if (shouldClose) {
              try {
                controller.close();
              } catch {
                // Stream was already cancelled or closed by the client.
              }
            }
          }
        },
        cancel() {
          // Keep lock ownership until the sync helper settles; only stop stream writes.
          stopStream();
        },
      });
      return new Response(stream, {
        status: 200,
        headers: {
          "Content-Type": "application/x-ndjson; charset=utf-8",
          "Cache-Control": "no-store",
        },
      });
    }

    const procResult = await runNotionDrillSync(syncOptions);
    const outcome = finalizeSyncProcessResult({ procResult, ...finalizeParams });
    return NextResponse.json(outcome.body, { status: outcome.status });
  } catch (err: unknown) {
    console.error("[sync-notion] unexpected error", {
      drillId: activeDrillId,
      ...safeSyncErrorMeta(err),
    });
    return NextResponse.json(
      { ok: false, error: "Notion sync failed. Please try again." },
      { status: 500 }
    );
  } finally {
    if (activeDrillId && !streamOwnsLock) activeDrillSyncs.delete(activeDrillId);
  }
}
