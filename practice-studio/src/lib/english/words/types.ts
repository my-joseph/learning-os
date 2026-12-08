/** Wire types for the "My words" session. Only public data: no answer key, accepted set or learner words in a plan. */

export type WordResult = "correct" | "spelling_slip" | "valid_alternative" | "wrong";
export type AnswerMode = "due" | "speed" | "retry";

export interface WordPlan {
  state: "ok" | "no_bank" | "empty_bank";
  onlyDrafts?: boolean;
  today: string;
  caps: { maxDueItems: number; maxNewPerDay: number; newToday: number; minutes: number };
  due: { wordId: string; itemId: string }[];
  deferred?: number;
  outOfItems?: number;
  new: { wordId: string }[];
  speed: {
    eligible: number;
    ready: { wordId: string; itemId: string }[];
    calibrationTrials: number;
    calibrationNeeded: number;
  } | null;
  nothing?: boolean;
  usageChecks?: "missing" | "ok" | "invalid";
}

/** One item without its key (the output of `public_item`). */
export interface PublicWordItem {
  wordId: string;
  itemId: string;
  promptId: string;
  stage: number;
  type: string;
  kind: string;
  prompt: string;
  frame: string | null;
  options: string[] | null;
  hasHint: boolean;
  evidence: boolean;
  quality: string;
  show?: string[];
  localOnly?: string[];
}

export interface MeetCard {
  word: string;
  sentence: string;
  useFor: string;
  meaningTh: string;
  metIn: string;
  originalLine: string;
}

export interface WordItemResponse {
  item: PublicWordItem;
  card?: MeetCard;
}

export interface WordAnswerResponse {
  result: WordResult;
  note: string;
  recorded: string;
  stageBefore: number;
  stageAfter: number;
  stageName: string;
  due: string | null;
  expected?: string;
}

export interface WordSummary {
  state: "ok" | "no_bank" | "empty_bank";
  onlyDrafts?: boolean;
  today: string;
  inBank?: number;
  started?: number;
  notStarted?: number;
  byStage?: Record<string, number>;
  stageNames?: Record<string, string>;
  fluent?: number;
  usableNotMeasured?: number;
  slipping?: number;
  exhausted?: number;
  missing?: number;
  needsItems?: boolean;
  usageChecks?: { status: "missing" | "ok" | "invalid"; words: number };
}

export interface WordListResponse {
  words: { wordId: string; word: string }[];
}

export interface AnswerBody {
  action: "answer";
  wordId: string;
  itemId: string;
  answer: string;
  session: string;
  attemptKey: string;
  mode: AnswerMode;
  latencyMs?: number | null;
  firstTry: boolean;
  idle: boolean;
  tabSwitch: boolean;
  device?: string;
}
