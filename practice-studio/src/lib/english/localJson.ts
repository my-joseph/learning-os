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

export async function readLocalJson(request: Request, maxBytes: number): Promise<Record<string, unknown> | null> {
  const contentType = request.headers.get("content-type")?.split(";", 1)[0].trim().toLowerCase();
  if (!sameOrigin(request) || contentType !== "application/json") return null;
  if (!request.body || Number(request.headers.get("content-length")) > maxBytes) return null;
  const reader = request.body.getReader();
  const bytes = new Uint8Array(maxBytes);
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
