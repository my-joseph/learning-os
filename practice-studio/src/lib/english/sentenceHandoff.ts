const HANDOFF_KEY = "learningos.english.sentences.handoff";

export interface SentenceHandoff {
  session: string;
  startedAt: number;
  wordDue: number;
}

export function saveSentenceHandoff(handoff: SentenceHandoff) {
  try {
    window.sessionStorage.setItem(HANDOFF_KEY, JSON.stringify(handoff));
  } catch {
    // The link can still open the practice page when session storage is unavailable.
  }
}

export function readSentenceHandoff(): SentenceHandoff | null {
  try {
    const raw = window.sessionStorage.getItem(HANDOFF_KEY);
    const value: Partial<SentenceHandoff> | null = raw ? JSON.parse(raw) : null;
    if (!value || typeof value.session !== "string" || typeof value.startedAt !== "number" || typeof value.wordDue !== "number") return null;
    if (!/^[A-Za-z0-9_-]{8,64}$/.test(value.session) || !Number.isSafeInteger(value.startedAt) || value.startedAt <= 0
      || !Number.isSafeInteger(value.wordDue) || value.wordDue < 0) return null;
    return { session: value.session, startedAt: value.startedAt, wordDue: value.wordDue };
  } catch {
    return null;
  }
}
