import { runVocabAdd, VOCAB_BRIDGE_STATUS } from "@/lib/english/words/vocabBridge";

export const dynamic = "force-dynamic";

const MAX_BODY_BYTES = 8 * 1024;
const TEXT_LIMITS = { word: 120, meaningTh: 300, sentence: 500, useFor: 300, metIn: 300, originalLine: 500, note: 500 };
const FIELDS = new Set([...Object.keys(TEXT_LIMITS), "pos", "source", "status", "allowDuplicate"]);
const STATUSES = new Set(["New word", "Learning", "Pending review"]);

const json = (body: unknown, status = 200) => Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
const error = (code: keyof typeof VOCAB_BRIDGE_STATUS) => json({ error: code }, VOCAB_BRIDGE_STATUS[code]);

function sameOrigin(request: Request): boolean {
  const origin = request.headers.get("origin");
  if (origin === null) return true;
  try {
    const url = new URL(request.url);
    const sender = new URL(origin);
    return sender.protocol === url.protocol && sender.host === (request.headers.get("host") ?? url.host);
  } catch {
    return false;
  }
}

async function readBody(request: Request): Promise<Record<string, unknown> | null> {
  if (!request.body || Number(request.headers.get("content-length")) > MAX_BODY_BYTES) return null;
  const reader = request.body.getReader();
  const bytes = new Uint8Array(MAX_BODY_BYTES);
  let length = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (length + value.length > bytes.length) {
        void reader.cancel().catch(() => undefined);
        return null;
      }
      bytes.set(value, length);
      length += value.length;
    }
    const data: unknown = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, length)));
    if (data && typeof data === "object" && !Array.isArray(data)) return data as Record<string, unknown>;
  } catch {
    return null;
  } finally {
    reader.releaseLock();
  }
  return null;
}

export async function POST(request: Request) {
  const contentType = request.headers.get("content-type")?.split(";", 1)[0].trim().toLowerCase();
  if (!sameOrigin(request) || contentType !== "application/json") return error("bad_request");
  const body = await readBody(request);
  if (!body || Object.keys(body).some((key) => !FIELDS.has(key))) return error("bad_request");

  for (const [key, limit] of Object.entries(TEXT_LIMITS)) {
    const value = body[key];
    if (value === undefined) continue;
    if (typeof value !== "string" || (key === "word" ? value.trim() : value).length > limit) return error("bad_request");
  }
  const { word, pos, source, status, allowDuplicate } = body;
  if (word === undefined || (typeof word === "string" && !word.trim())) return error("empty_word");
  if (typeof word !== "string") return error("bad_request");
  if (pos !== undefined && (!Array.isArray(pos) || pos.some((value) => typeof value !== "string"))) return error("invalid_pos");
  if (source !== undefined && (typeof source !== "string" || source.length > 40 || source.includes(","))) return error("invalid_source");
  if (status !== undefined && (typeof status !== "string" || !STATUSES.has(status))) return error("invalid_status");
  if (allowDuplicate !== undefined && typeof allowDuplicate !== "boolean") return error("bad_request");

  const result = await runVocabAdd({ ...body, word: word.trim() });
  if (result.ok) return json(result);
  if (result.error === "local_save_failed") {
    return json({ error: result.error, notionSynced: result.notionSynced, localSynced: false }, 500);
  }
  return error(result.error);
}
