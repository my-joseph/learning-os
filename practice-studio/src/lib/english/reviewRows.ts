/**
 * What the English review panel may show: a plain archetype name, the channel, how often it was missed, and whether it keeps
 * coming back. Everything else the engine sends (trap tags, stages, dates, ids) is dropped on the server, so no answer,
 * wrong form, item text or id can reach the browser even if the engine adds a field later.
 */
export type ReviewChannel = "reading" | "writing";

export interface ReviewRow {
  name: string;
  skillChannel: ReviewChannel;
  misses: number;
  recurring: boolean;
}

export interface ReviewDue {
  dueCount: number;
  byChannel: Record<ReviewChannel, number>;
}

export interface ReviewWrong {
  total: number;
  entries: ReviewRow[];
}

const MAX_NAME = 80;
const MAX_ROWS = 20;

const count = (value: unknown): number => (typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 999 ? value : 0);

export function publicReviewRow(value: unknown): ReviewRow | null {
  if (!value || typeof value !== "object") return null;
  const row = value as Record<string, unknown>;
  const name = typeof row.name === "string" ? row.name.trim().slice(0, MAX_NAME) : "";
  if (!name || (row.skillChannel !== "reading" && row.skillChannel !== "writing")) return null;
  const misses = count(row.misses);
  return { name, skillChannel: row.skillChannel, misses, recurring: row.recurring === true && misses >= 2 };
}

export function publicDue(data: Record<string, unknown>): ReviewDue {
  const by = data.byChannel && typeof data.byChannel === "object" ? (data.byChannel as Record<string, unknown>) : {};
  return { dueCount: count(data.dueCount), byChannel: { reading: count(by.reading), writing: count(by.writing) } };
}

export function publicWrong(data: Record<string, unknown>): ReviewWrong {
  const rows = Array.isArray(data.entries) ? data.entries : [];
  const merged = new Map<string, ReviewRow>();
  for (const raw of rows) {
    const row = publicReviewRow(raw);
    if (!row) continue;
    // Several traps can sit under one archetype: show one row per name and channel.
    const key = `${row.skillChannel}|${row.name}`;
    const seen = merged.get(key);
    if (!seen) merged.set(key, row);
    else {
      const misses = Math.min(999, seen.misses + row.misses);
      merged.set(key, { ...seen, misses, recurring: misses >= 2 });
    }
  }
  const entries = Array.from(merged.values()).sort((a, b) => b.misses - a.misses).slice(0, MAX_ROWS);
  return { total: Math.max(count(data.total), entries.length), entries };
}
