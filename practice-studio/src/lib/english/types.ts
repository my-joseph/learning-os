export type EnglishSkill = "reading-detail" | "reading-evidence";

export interface EnglishPublicItem {
  id: string;
  version: number;
  skill: EnglishSkill;
  stimulusId: string;
  prompt: string;
  options: string[];
}

export interface EnglishPublicUnit {
  code: string;
  title: string;
  stimulus: { id: string; title: string; text: string };
  items: EnglishPublicItem[];
}

export interface EnglishServerItem extends EnglishPublicItem {
  key: string | number;
  traps: string[];
  accepted?: string[];
}

export interface EnglishServerUnit extends Omit<EnglishPublicUnit, "items"> {
  items: EnglishServerItem[];
}

export interface EnglishItemResult {
  id: string;
  correct: boolean;
  feedback: string;
}

export interface EnglishEvaluation {
  results: EnglishItemResult[];
  score: string;
}
