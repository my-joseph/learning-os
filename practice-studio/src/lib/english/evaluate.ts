import "server-only";
import type { EnglishEvaluation, EnglishServerItem, EnglishServerUnit } from "./types";

export function isAcceptedEvidence(answer: string, accepted: readonly string[]): boolean {
  const normalize = (value: string) => value.replace(/[’‘]/g, "'").trim().replace(/\s+/g, " ").replace(/\s+([.!?])$/, "$1").replace(/[.!?]+$/, "").trim().toLocaleLowerCase("en");
  const normalized = normalize(answer);
  return accepted.some((sentence) => normalize(sentence) === normalized);
}

function itemCorrect(item: EnglishServerItem, answer: unknown): boolean {
  if (item.skill === "reading-evidence") {
    return typeof answer === "string" && isAcceptedEvidence(answer, item.accepted ?? []);
  }
  return typeof answer === "number" && Number.isInteger(answer) && answer === item.key;
}

export function evaluateEnglishAnswers(unit: EnglishServerUnit, answers: unknown[]): EnglishEvaluation["results"] {
  return unit.items.map((item, index) => {
    const answer = answers[index];
    const correct = itemCorrect(item, answer);
    let feedback = "";
    if (!correct && item.skill === "reading-detail" && typeof answer === "number") {
      const wrongOptionIndexes = item.options.map((_, optionIndex) => optionIndex).filter((optionIndex) => optionIndex !== item.key);
      const trapIndex = wrongOptionIndexes.indexOf(answer);
      feedback = item.traps[trapIndex] ?? "Read the profile again.";
    } else if (!correct) {
      feedback = item.traps[0] ?? "Read the profile again.";
    }
    return { id: item.id, correct, feedback };
  });
}

export function evaluateEnglishUnit(unit: EnglishServerUnit, answers: unknown[]): EnglishEvaluation {
  const results = evaluateEnglishAnswers(unit, answers);
  return { results, score: `${results.filter((item) => item.correct).length} of ${results.length} correct` };
}

export function publicEnglishUnit(unit: EnglishServerUnit) {
  return {
    code: unit.code,
    title: unit.title,
    stimulus: unit.stimulus,
    items: unit.items.map(({ id, version, skill, stimulusId, prompt, options }) => ({
      id, version, skill, stimulusId, prompt, options,
    })),
  };
}
