import { bridgeErrorStatus, localToday, runWordBridge, type BridgeRequest } from "@/lib/english/words/bridge";

export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 4 * 1024;
const WORD_ID = /^w_[0-9a-f]{16}$/;
const ITEM_ID = /^i_[0-9a-f]{16}$/;
const DEVICE_ID = /^d_[0-9a-f]{16}$/;
const TOKEN = /^[A-Za-z0-9_-]{8,64}$/;
const LISTS = new Set(["slipping", "exhausted", "missing"]);
const MODES = new Set(["due", "speed", "retry"]);
// Match word_items.normalize for emptiness: NFKC, strip outer punctuation, then split on Python whitespace.
const OUTER_ANSWER_PUNCTUATION = /^[ \t\r\n.,;:!?"'()[\]{}‘’“”]+|[ \t\r\n.,;:!?"'()[\]{}‘’“”]+$/g;
const PYTHON_WHITESPACE = new RegExp(String.raw`^[\p{White_Space}\u001c-\u001f]*$`, "u");

const json = (body: unknown, status = 200) => Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
const bad = () => json({ error: "bad_request" }, 400);

async function call(request: BridgeRequest) {
  const result = await runWordBridge({ ...request, today: localToday() });
  return result.ok ? json(result.data) : json({ error: result.code }, bridgeErrorStatus(result.code));
}

/** GET ?view=plan[&device=d_...] (default) or ?view=summary. Plans and summaries hold opaque ids and counts only. */
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const view = params.get("view") ?? "plan";
  if (view === "summary") return call({ cmd: "summary" });
  if (view !== "plan") return bad();
  const device = params.get("device");
  if (device !== null && !DEVICE_ID.test(device)) return bad();
  return call({ cmd: "plan", ...(device ? { device } : {}) });
}

function sameOrigin(request: Request): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return true;
  try {
    return new URL(origin).host === (request.headers.get("host") ?? new URL(request.url).host);
  } catch {
    return false;
  }
}

const isInt = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value);

/** POST {action: start | item | hint | meet | answer | calibrate | words, ...}. Only known fields are forwarded. */
export async function POST(request: Request) {
  if (!sameOrigin(request) || !(request.headers.get("content-type") ?? "").toLowerCase().startsWith("application/json")) {
    return json({ error: "bad_request" }, 400);
  }
  if (Number(request.headers.get("content-length") ?? 0) > MAX_BODY_BYTES) return bad();
  let raw: string;
  try {
    raw = await request.text();
  } catch {
    return bad();
  }
  if (new TextEncoder().encode(raw).byteLength > MAX_BODY_BYTES) return bad();
  let body: Record<string, unknown>;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return bad();
    body = parsed as Record<string, unknown>;
  } catch {
    return bad();
  }
  const { action, wordId, itemId } = body;
  if (action === "start") return call({ cmd: "start" });
  const wordOk = typeof wordId === "string" && WORD_ID.test(wordId);

  if (action === "item") {
    const { mode, stage } = body;
    if (!wordOk) return bad();
    if (itemId !== undefined && !(typeof itemId === "string" && ITEM_ID.test(itemId))) return bad();
    if (stage !== undefined && stage !== 1) return bad();
    if (mode !== undefined && mode !== "due" && mode !== "speed") return bad();
    if (itemId === undefined && (stage === undefined || mode === "speed")) return bad();
    return call({ cmd: "item", wordId, ...(itemId ? { itemId } : { stage: 1 }), ...(mode ? { mode } : {}) });
  }
  if (action === "hint") {
    if (!wordOk || typeof itemId !== "string" || !ITEM_ID.test(itemId)) return bad();
    if (typeof body.session !== "string" || !TOKEN.test(body.session)) return bad();
    return call({ cmd: "hint", wordId, itemId, session: body.session });
  }
  if (action === "meet") {
    if (!wordOk || typeof body.session !== "string" || !TOKEN.test(body.session)) return bad();
    if (typeof body.attemptKey !== "string" || !TOKEN.test(body.attemptKey)) return bad();
    return call({ cmd: "meet", wordId, session: body.session, attemptKey: body.attemptKey });
  }
  if (action === "answer") {
    const { answer, session, attemptKey, mode, latencyMs, device } = body;
    if (!wordOk || typeof itemId !== "string" || !ITEM_ID.test(itemId)) return bad();
    if (typeof answer !== "string" || answer.length > 200) return bad();
    if (PYTHON_WHITESPACE.test(answer.normalize("NFKC").replace(OUTER_ANSWER_PUNCTUATION, ""))) {
      return json({ error: "empty_answer" }, 400);
    }
    if (typeof session !== "string" || !TOKEN.test(session) || typeof attemptKey !== "string" || !TOKEN.test(attemptKey)) return bad();
    if (typeof mode !== "string" || !MODES.has(mode)) return bad();
    if (latencyMs !== undefined && latencyMs !== null && !(isInt(latencyMs) && latencyMs >= 0 && latencyMs <= 600_000)) return bad();
    if (device !== undefined && !(typeof device === "string" && DEVICE_ID.test(device))) return bad();
    // "help" is never read from the client: the server remembers hints per session and item.
    for (const flag of ["firstTry", "idle", "tabSwitch"] as const) {
      if (body[flag] !== undefined && typeof body[flag] !== "boolean") return bad();
    }
    return call({
      cmd: "answer", wordId, itemId, answer, session, attemptKey, mode,
      ...(isInt(latencyMs) ? { latencyMs } : {}),
      firstTry: body.firstTry !== false, idle: body.idle === true, tabSwitch: body.tabSwitch === true,
      ...(device ? { device } : {}),
    });
  }
  if (action === "calibrate") {
    const { device, latencyMs } = body;
    if (typeof device !== "string" || !DEVICE_ID.test(device) || !isInt(latencyMs) || latencyMs <= 0 || latencyMs > 30_000) return bad();
    return call({ cmd: "calibrate", device, latencyMs });
  }
  if (action === "words") {
    if (typeof body.which !== "string" || !LISTS.has(body.which)) return bad();
    return call({ cmd: "words", which: body.which });
  }
  return bad();
}
