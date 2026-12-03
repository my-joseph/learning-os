export type AssessmentFormId = "pre" | "post";

export type SkillTag = "main-message" | "detail" | "vocabulary" | "grammar";

export type ReadingItemFormat = "mc" | "open-cloze";

export interface PublicMcItem {
  id: string;
  number: number;
  part: 1 | 2 | 3;
  skill: Exclude<SkillTag, "grammar">;
  format: "mc";
  context?: string;
  prompt: string;
  options: readonly [string, string, string];
}

export interface PublicOpenClozeItem {
  id: string;
  number: number;
  part: 4;
  skill: "grammar";
  format: "open-cloze";
  prompt: string;
}

export type PublicReadingItem = PublicMcItem | PublicOpenClozeItem;

export interface PublicWritingTask {
  prompt: string;
  minWords: number;
  maxChars: number;
  contentPoints: readonly [string, string, string];
}

export interface PublicAssessmentForm {
  form: AssessmentFormId;
  title: string;
  subtitle: string;
  instructions: string;
  detailPassageTitle: string;
  detailPassage: string;
  vocabularyPassageTitle: string;
  vocabularyPassage: string;
  grammarPassageTitle: string;
  grammarPassage: string;
  readingItems: readonly PublicReadingItem[];
  writing: PublicWritingTask;
}

export type ReadingAnswerInput = number | string;

export interface AssessmentSubmission {
  form: AssessmentFormId;
  readingAnswers: readonly ReadingAnswerInput[];
  writingText: string;
}

export interface SkillBreakdown {
  score: number;
  total: number;
}

export interface ReadingItemEvaluation {
  id: string;
  number: number;
  skill: SkillTag;
  format: ReadingItemFormat;
  correct: boolean;
  selectedIndex?: number;
  submittedText?: string;
  trap: string | null;
}

export interface ReadingEvaluation {
  score: number;
  total: number;
  bySkill: Record<SkillTag, SkillBreakdown>;
  items: readonly ReadingItemEvaluation[];
}

export interface WritingContentPointEvaluation {
  id: string;
  label: string;
  met: boolean;
  quote: string | null;
  note: string;
}

export interface WritingNoteEvaluation {
  status: "strong" | "partial" | "needs-work";
  label: string;
  note: string;
}

export interface WritingEvaluation {
  label: "demo, uncalibrated";
  wordCount: number;
  minWords: number;
  underMinWords: boolean;
  wordCountNote: string;
  contentPoints: readonly WritingContentPointEvaluation[];
  organisation: WritingNoteEvaluation;
  language: WritingNoteEvaluation;
}

export interface AssessmentEvaluation {
  form: AssessmentFormId;
  reading: ReadingEvaluation;
  writing: WritingEvaluation;
}
