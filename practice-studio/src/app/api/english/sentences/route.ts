import { readLocalJson } from "@/lib/english/localJson";
import { bridgeErrorStatus, localToday, runSentenceBridge, type BridgeRequest } from "@/lib/english/words/bridge";

export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 4 * 1024;
const ITEM_ID = /^i_[0-9a-f]{16}$/;
const SESSION = /^[A-Za-z0-9_-]{8,64}$/;
const ERRORS = new Set(["bad_request", "stale_item", "timeout", "unavailable"]);

const json = (body: unknown, status = 200) => Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
const bad = () => json({ error: "bad_request" }, 400);

async function call(request: BridgeRequest) {
  const result = await runSentenceBridge({ ...request, today: localToday() });
  if (result.ok) return json(result.data);
  const code = ERRORS.has(result.code) ? result.code : "internal";
  return json({ error: code }, bridgeErrorStatus(code));
}

export function GET() {
  return call({ cmd: "plan" });
}

export async function POST(request: Request) {
  const body = await readLocalJson(request, MAX_BODY_BYTES);
  if (!body) return bad();
  const { action, session, itemId } = body;
  if (typeof session !== "string" || !SESSION.test(session)) return bad();
  if (action === "start") {
    const { startedAt, wordDue } = body;
    if (startedAt === undefined && wordDue === undefined) return call({ cmd: action, session });
    if (typeof startedAt !== "number" || !Number.isSafeInteger(startedAt) || startedAt <= 0) return bad();
    if (typeof wordDue !== "number" || !Number.isSafeInteger(wordDue) || wordDue < 0) return bad();
    return call({ cmd: action, session, startedAt, wordDue });
  }
  if (action === "next") return call({ cmd: action, session });
  if (typeof itemId !== "string" || !ITEM_ID.test(itemId)) return bad();
  if (action === "confirm" && (body.choice === "confirm" || body.choice === "skip")) {
    return call({ cmd: action, session, itemId, choice: body.choice });
  }
  if (action === "order" && Array.isArray(body.order) && body.order.every(Number.isInteger)) {
    return call({ cmd: action, session, itemId, order: body.order });
  }
  if (action === "write" && typeof body.text === "string") {
    return call({ cmd: action, session, itemId, text: body.text });
  }
  return bad();
}
