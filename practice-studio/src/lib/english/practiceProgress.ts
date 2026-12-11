const ITEM = /^i_[0-9a-f]{16}$/;

/**
 * `progress` is cut to `{itemId, answered}` pairs of well-formed opaque ids (also inside a combined reply's `sessions`),
 * so nothing else the engine might add to it can reach the page. Rows that do not fit are dropped.
 */
export function cleanProgress(value: unknown): unknown {
  if (!value || typeof value !== "object" || Array.isArray(value)) return value;
  const data = { ...(value as Record<string, unknown>) };
  if ("progress" in data) {
    const rows = Array.isArray(data.progress) ? data.progress : [];
    data.progress = rows.flatMap((row) => {
      const entry = row as { itemId?: unknown; answered?: unknown } | null;
      return entry && typeof entry.itemId === "string" && ITEM.test(entry.itemId) && typeof entry.answered === "boolean"
        ? [{ itemId: entry.itemId, answered: entry.answered }] : [];
    });
  }
  if (data.sessions && typeof data.sessions === "object") {
    data.sessions = Object.fromEntries(Object.entries(data.sessions as Record<string, unknown>).map(([key, session]) => [key, cleanProgress(session)]));
  }
  return data;
}
