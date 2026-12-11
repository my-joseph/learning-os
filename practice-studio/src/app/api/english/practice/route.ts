import { cleanProgress } from "@/lib/english/practiceProgress";
import { readLocalJson } from "@/lib/english/localJson";
import { publicDue, publicWrong } from "@/lib/english/reviewRows";
import { bridgeErrorStatus, runPracticeBridge, type BridgeRequest } from "@/lib/english/words/bridge";

export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 8 * 1024;
const UNIT = /^ENG-T[0-9]{2}-C[0-9]{2}-U[0-9]{2}$/;
const SESSION = /^s_[0-9a-f]{16}$/;
const ITEM = /^i_[0-9a-f]{16}$/;
const MAX_TEXT = 200;
const MAX_LIST = 12;
const CHANNELS = new Set(["reading", "writing"]);
const ERRORS = new Set([
  "bad_request", "empty_answer", "unknown_unit", "unknown_session", "session_expired", "stale_item",
  "channel_unavailable", "channel_not_ready", "nothing_to_review", "corrupt_store", "timeout", "unavailable",
]);

const json = (body: unknown, status = 200) => Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
const bad = () => json({ error: "bad_request" }, 400);

/** The date is never sent: the engine reads the server clock, and it refuses a `today` key. */
async function call(request: BridgeRequest) {
  const result = await runPracticeBridge(request);
  if (result.ok) return json(cleanProgress(result.data));
  const code = ERRORS.has(result.code) ? result.code : "internal";
  return json({ error: code }, bridgeErrorStatus(code));
}

/** The review panel gets only plain names and counts: the engine reply is cut down to those fields before it is sent. */
async function callReview(request: BridgeRequest, shape: (data: Record<string, unknown>) => unknown) {
  const result = await runPracticeBridge(request);
  if (result.ok) return json(shape(result.data));
  const code = ERRORS.has(result.code) ? result.code : "internal";
  return json({ error: code }, bridgeErrorStatus(code));
}

const onlyKeys = (body: Record<string, unknown>, keys: string[]) => Object.keys(body).every((key) => keys.includes(key));
const isText = (value: unknown): value is string => typeof value === "string" && value.length <= MAX_TEXT;
const isIndexList = (value: unknown): value is number[] =>
  Array.isArray(value) && value.length <= MAX_LIST && value.every((n) => Number.isInteger(n) && n >= 0 && n < MAX_LIST);

function isAnswer(value: unknown): boolean {
  if (typeof value === "number") return Number.isInteger(value) && value >= 0 && value < MAX_LIST;
  if (isText(value) || isIndexList(value)) return true;
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const fields = Object.entries(value);
  return fields.length > 0 && fields.length <= MAX_LIST && fields.every(([key, text]) => key.length <= 40 && isText(text));
}

export function GET() {
  return call({ cmd: "units" });
}

export async function POST(request: Request) {
  const body = await readLocalJson(request, MAX_BODY_BYTES);
  if (!body) return bad();
  const { cmd, unitCode, sessionId, itemId } = body;
  if (cmd === "start" && onlyKeys(body, ["cmd", "unitCode", "skillChannel"])) {
    if (typeof unitCode !== "string" || !UNIT.test(unitCode)) return bad();
    if (typeof body.skillChannel !== "string" || !CHANNELS.has(body.skillChannel)) return bad();
    return call({ cmd, unitCode, skillChannel: body.skillChannel });
  }
  if (cmd === "review_due" && onlyKeys(body, ["cmd"])) return callReview({ cmd }, publicDue);
  if (cmd === "wrong_list" && onlyKeys(body, ["cmd"])) return callReview({ cmd }, publicWrong);
  if (cmd === "review_practice" && onlyKeys(body, ["cmd", "skillChannel"])) {
    if (typeof body.skillChannel !== "string" || !CHANNELS.has(body.skillChannel)) return bad();
    return call({ cmd, skillChannel: body.skillChannel });
  }
  if (cmd === "start_combined" && onlyKeys(body, ["cmd", "unitCode"])) {
    if (typeof unitCode !== "string" || !UNIT.test(unitCode)) return bad();
    return call({ cmd, unitCode });
  }
  if (cmd === "item" && onlyKeys(body, ["cmd", "sessionId", "itemId"])) {
    if (typeof sessionId !== "string" || !SESSION.test(sessionId)) return bad();
    if (itemId === undefined) return call({ cmd, sessionId });
    if (typeof itemId !== "string" || !ITEM.test(itemId)) return bad();
    return call({ cmd, sessionId, itemId });
  }
  if (cmd === "summary" && onlyKeys(body, ["cmd", "sessionId"])) {
    if (sessionId === undefined) return call({ cmd });
    if (typeof sessionId !== "string" || !SESSION.test(sessionId)) return bad();
    return call({ cmd, sessionId });
  }
  if (cmd === "combined_summary" && onlyKeys(body, ["cmd", "readingSessionId", "writingSessionId"])) {
    const { readingSessionId, writingSessionId } = body;
    if (typeof readingSessionId !== "string" || !SESSION.test(readingSessionId)) return bad();
    if (typeof writingSessionId !== "string" || !SESSION.test(writingSessionId)) return bad();
    return call({ cmd, readingSessionId, writingSessionId });
  }
  if (cmd === "answer" && onlyKeys(body, ["cmd", "sessionId", "itemId", "answer", "checks"])) {
    if (typeof sessionId !== "string" || !SESSION.test(sessionId)) return bad();
    if (typeof itemId !== "string" || !ITEM.test(itemId)) return bad();
    const hasAnswer = "answer" in body;
    const hasChecks = "checks" in body;
    if (hasAnswer === hasChecks) return bad();
    if (hasChecks) {
      const { checks } = body;
      if (!Array.isArray(checks) || checks.length > MAX_LIST || !checks.every((c) => typeof c === "boolean")) return bad();
      return call({ cmd, sessionId, itemId, checks });
    }
    if (!isAnswer(body.answer)) return bad();
    return call({ cmd, sessionId, itemId, answer: body.answer });
  }
  return bad();
}
