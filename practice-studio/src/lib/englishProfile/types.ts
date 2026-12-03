export type ProfileSetKey = "guided" | "transfer";

export type ReadingFactKind = "name" | "place" | "job" | "like";

export interface PublicReadingQuestion {
  id: string;
  fact: ReadingFactKind;
  prompt: string;
  options: [string, string, string];
  hint?: string;
}

export interface PublicEvidenceItem {
  id: string;
  prompt: string;
  placeholder: string;
  hint?: string;
}

export interface PublicProfileSet {
  set: ProfileSetKey;
  title: string;
  guidance: string;
  passage: string;
  questions: PublicReadingQuestion[];
  evidenceItem: PublicEvidenceItem;
  writing: {
    prompt: string;
    checklist: string[];
    hint?: string;
  };
}

export interface ReadingQuestionFeedback {
  id: string;
  correct: boolean;
  message: string;
}

export interface ReadingFeedback {
  score: number;
  total: number;
  items: ReadingQuestionFeedback[];
  evidence: {
    correct: boolean;
    message: string;
  };
}

export type WritingCheckId =
  | "sentenceCount"
  | "contentName"
  | "contentPlace"
  | "contentJob"
  | "contentLike"
  | "articleJob"
  | "capitals"
  | "punctuation";

export interface WritingCheckResult {
  id: WritingCheckId;
  label: string;
  passed: boolean;
  quote: string;
  detail: string;
}

export interface WritingFeedback {
  label: "demo checks";
  sentenceCount: number;
  contentScore: number;
  contentBreakdown: {
    name: boolean;
    place: boolean;
    job: boolean;
    like: boolean;
  };
  checks: WritingCheckResult[];
  corrections: string[];
  summary: string;
}

export interface WritingCheckChange {
  id: WritingCheckId;
  label: string;
  status: "fixed" | "regressed" | "still_passing" | "still_needs_work";
}

export interface WritingComparison {
  checkChanges: WritingCheckChange[];
  removedLines: string[];
  addedLines: string[];
  unchangedLines: string[];
  summary: string;
}
