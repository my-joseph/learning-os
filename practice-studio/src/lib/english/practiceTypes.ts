/** Shapes served by `GET` / `POST /api/english/practice` (the engine's `unified_session` bridge). Taken from the code, not the docs. */
export type PracticeChannel = "reading" | "writing";
export type PracticeMode = PracticeChannel | "combined";
export type ResponseType = "mc" | "matching" | "structured-fields" | "gap-fill" | "ordering" | "short-writing";

export interface PublicItem {
  itemId: string;
  formatId: string;
  skillChannel: PracticeChannel;
  responseType: ResponseType;
  instruction: string;
  context: string;
  prompt: string;
  passage?: string;
  statement?: string;
  options?: string[];
  left?: string[];
  right?: string[];
  sourceText?: string;
  fields?: Array<{ key: string; label: string }>;
  template?: string;
  tokens?: string[];
  rubric?: string[];
}

export interface SessionSummary {
  skillChannel: PracticeChannel;
  totalItems: number;
  answeredItems: number;
  correctCount: number;
  incorrectCount: number;
  selfCheckedCount: number;
  done: boolean;
}

export interface UnitRow {
  unitCode: string;
  archetypes: Array<{ archetypeKey: string; name: string }>;
  selectableChannels: PracticeChannel[];
  combinedReadingWriting: boolean;
  activeSessions: Record<string, { totalItems: number; answeredItems: number; done: boolean } | null>;
}

export interface SessionStart {
  sessionId: string;
  skillChannel: PracticeChannel;
  totalItems: number;
  cursor: number;
  done: boolean;
  resumed: boolean;
  item: PublicItem | null;
  /** Free navigation: the session's opaque item ids in order, each with its answered flag. Absent on an engine that serves one question at a time. */
  progress?: ItemProgress[];
}

export interface ItemProgress { itemId: string; answered: boolean }

/** The reply to `item`: the question asked for (by itemId) or the first unanswered one. */
export interface ItemReply {
  item: PublicItem | null;
  cursor: number;
  totalItems: number;
  done: boolean;
  progress?: ItemProgress[];
}

export interface AnswerResult {
  sessionId: string;
  itemId: string;
  outcome: "correct" | "incorrect" | "self_checked";
  reveal: Record<string, unknown>;
  explanation: string;
  feedback: string | null;
  idempotentReplay: boolean;
  done: boolean;
  cursor: number;
  totalItems: number;
  nextItem: PublicItem | null;
  sessionSummary: SessionSummary;
}

export interface ResultsCounts {
  byAxis: Record<string, { gradedCorrect: number; gradedTotal: number; selfChecked: number; formChecked?: number; formPassed?: number }>;
}

/** What the learner sent for one item: an auto-graded answer, or only the self-check ticks for guided writing. */
export type AnswerPayload = { answer: unknown } | { checks: boolean[] };
