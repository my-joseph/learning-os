import type { WordPlan, WordResult } from "./types";

/** One step of a session. `id` is unique per queue entry; a retest repeats an item the learner got wrong. */
export interface QueueEntry {
  id: string;
  mode: "due" | "new" | "speed";
  wordId: string;
  itemId?: string;
  retest?: boolean;
}

/** How many entries later a missed item comes back (it must not be the very next question). */
export const REQUEUE_GAP = 3;

export function buildQueue(plan: WordPlan): { retrieval: QueueEntry[]; speed: QueueEntry[] } {
  const due = plan.due.slice(0, plan.caps.maxDueItems).map<QueueEntry>((entry, n) => ({ id: `due-${n}`, mode: "due", ...entry }));
  const room = Math.max(0, plan.caps.maxNewPerDay - plan.caps.newToday);
  const fresh = plan.new.slice(0, room).map<QueueEntry>((entry, n) => ({ id: `new-${n}`, mode: "new", wordId: entry.wordId }));
  const speed = (plan.speed?.ready ?? []).map<QueueEntry>((entry, n) => ({ id: `speed-${n}`, mode: "speed", ...entry }));
  return { retrieval: [...due, ...fresh], speed };
}

/** A wrong due answer comes back once, later in the same session. Slips, alternatives and speed trials never do. */
export function requeueMissed(queue: QueueEntry[], index: number): QueueEntry[] {
  const entry = queue[index];
  if (!entry || entry.mode !== "due" || entry.retest) return queue;
  const at = Math.min(queue.length, index + 1 + REQUEUE_GAP);
  const retest: QueueEntry = { ...entry, id: `${entry.id}-retest`, retest: true };
  return [...queue.slice(0, at), retest, ...queue.slice(at)];
}

export function timeUp(startedAt: number, now: number, minutes: number): boolean {
  return now - startedAt >= minutes * 60_000;
}

export type FeedbackTone = "correct" | "almost" | "alternative" | "wrong" | "neutral";

export interface Feedback {
  tone: FeedbackTone;
  label: string;
  message: string;
}

/** Feedback copy. The message itself names the status (with an icon), so status is never shown by colour alone. */
export function feedbackFor(result: WordResult, expected: string | undefined, mode: "due" | "speed" | "retry", willReturn: boolean): Feedback {
  if (mode === "speed") {
    return result === "correct"
      ? { tone: "correct", label: "Done", message: "Done. Good." }
      : { tone: "neutral", label: "Next time", message: expected ? `Next time. The word was “${expected}”. No problem: this round only measures speed.` : "Next time. No problem: this round only measures speed." };
  }
  if (result === "correct") return { tone: "correct", label: "Correct", message: "Correct." };
  if (result === "spelling_slip") return { tone: "almost", label: "Almost", message: "Almost: check the spelling. Nothing is lost; try again." };
  if (result === "valid_alternative") {
    return { tone: "alternative", label: "Works too", message: `That works too. The word to practise is “${expected ?? ""}”.` };
  }
  const answer = expected ? ` The answer is “${expected}”.` : "";
  return {
    tone: "wrong",
    label: "Not this time",
    message: `Not this time.${answer} ${willReturn ? "It will come back later in this session." : "It stays on your list for another day."}`,
  };
}

export const SPEED_INTRO = "A short, optional round on words you know well. It measures how quickly you start typing against your own baseline. There is no pass or fail.";
