import { readLocalJson } from "@/lib/english/localJson";
import { isPilotMode } from "@/lib/paths";
import { runEnglishNotionSync } from "@/lib/english/notionSyncRunner";

export const dynamic = "force-dynamic";
const UNIT = /^(?:ENG-T[0-9]{2}-C[0-9]{2}-U[0-9]{2}|review)$/;
const CHANNELS = new Set(["reading", "writing"]);
const active = new Set<string>();
const json = (body: unknown, status = 200) => Response.json(body, { status, headers: { "Cache-Control": "no-store" } });

export async function POST(request: Request) {
  const body = await readLocalJson(request, 4 * 1024);
  if (!body || Object.keys(body).some((key) => !["unitCode", "skillChannel", "dryRun"].includes(key)) ||
    typeof body.unitCode !== "string" || !UNIT.test(body.unitCode) || typeof body.skillChannel !== "string" || !CHANNELS.has(body.skillChannel) || (body.dryRun !== undefined && typeof body.dryRun !== "boolean")) {
    return json({ ok: false, error: "bad_request" }, 400);
  }
  const unitCode = body.unitCode;
  const skillChannel = body.skillChannel as "reading" | "writing";
  const dryRun = body.dryRun === true;
  if (isPilotMode()) return json({ ok: true, pilotSkipped: true, dryRun: true, skillChannel, totalCount: 0, createdCount: 0, updatedCount: 0, skippedCount: 0, failedCount: 0 });
  const key = `${unitCode}:${skillChannel}`;
  if (active.has(key)) return json({ ok: false, error: "already_syncing" }, 409);
  active.add(key);
  try {
    const result = await runEnglishNotionSync({ unitCode, skillChannel, isDryRun: dryRun });
    if (result.kind === "timeout") return json({ ok: false, error: "timeout" }, 504);
    if (result.kind === "unavailable") return json({ ok: false, error: "sync_failed" }, 502);
    if (result.kind === "error") {
      const status = result.error === "bad_request" ? 400 : result.error === "missing_token" ? 409 : result.error === "corrupt_store" ? 500 : 502;
      return json({ ok: false, error: result.error }, status);
    }
    if (result.totalCount === 0) return json({ ok: false, error: "nothing_to_sync" }, 409);
    if (result.failedCount > 0) return json({ ok: false, error: "sync_failed", skillChannel, dryRun: result.dryRun, totalCount: result.totalCount, createdCount: result.createdCount, updatedCount: result.updatedCount, skippedCount: result.skippedCount, failedCount: result.failedCount }, 502);
    return json({ ok: true, skillChannel, dryRun: result.dryRun, totalCount: result.totalCount, createdCount: result.createdCount, updatedCount: result.updatedCount, skippedCount: result.skippedCount, failedCount: 0 });
  } finally { active.delete(key); }
}
