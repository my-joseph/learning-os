import {
  countWords,
  getServerAssessmentForm,
  isAssessmentFormId,
  MAX_WRITING_CHARS,
  MIN_WRITING_WORDS,
  type OptionIndex,
  type ServerAssessmentForm,
  type ServerWritingRubric,
} from "./serverBank";
import type {
  AssessmentEvaluation,
  AssessmentFormId,
  ReadingAnswerInput,
  ReadingEvaluation,
  ReadingItemEvaluation,
  SkillBreakdown,
  SkillTag,
  WritingContentPointEvaluation,
  WritingEvaluation,
  WritingNoteEvaluation,
} from "./types";

const ALLOWED_POST_KEYS = new Set(["form", "readingAnswers", "writingText"]);
const MAX_OPEN_CLOZE_CHARS = 100;

function normalizeText(text: string): string {
  return text
    .toLowerCase()
    .replace(/[’]/g, "'")
    .replace(/[^a-z0-9' ]/g, " ")
    .replace(/ +/g, " ")
    .trim();
}

function normalizeSingleWord(text: string): string {
  return text.trim().replace(/[’‘]/g, "'").toLowerCase();
}

function isOptionIndex(value: unknown): value is OptionIndex {
  return value === 0 || value === 1 || value === 2;
}

export type ValidationResult =
  | {
      ok: true;
      form: AssessmentFormId;
      readingAnswers: ReadingAnswerInput[];
      writingText: string;
    }
  | {
      ok: false;
      error: string;
    };

export function validateSubmissionPayload(input: unknown): ValidationResult {
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    return { ok: false, error: "Send a JSON object with form, readingAnswers, and writingText." };
  }

  const record = input as Record<string, unknown>;
  for (const key of Object.keys(record)) {
    if (!ALLOWED_POST_KEYS.has(key)) {
      return { ok: false, error: `Unexpected field "${key}" in submission.` };
    }
  }

  if (!isAssessmentFormId(record.form)) {
    return { ok: false, error: "Choose assessment form 'pre' or 'post'." };
  }

  const serverForm = getServerAssessmentForm(record.form);

  if (!Array.isArray(record.readingAnswers) || record.readingAnswers.length !== 12) {
    return { ok: false, error: "Provide answers for all 12 reading items." };
  }

  const validatedAnswers: ReadingAnswerInput[] = [];
  for (let i = 0; i < serverForm.readingItems.length; i += 1) {
    const item = serverForm.readingItems[i];
    const raw = record.readingAnswers[i];
    if (item.format === "mc") {
      if (!isOptionIndex(raw)) {
        return {
          ok: false,
          error: `Reading item ${item.number} must be option index 0, 1, or 2.`,
        };
      }
      validatedAnswers.push(raw);
    } else {
      if (typeof raw !== "string") {
        return {
          ok: false,
          error: `Reading item ${item.number} must be a text answer.`,
        };
      }
      const trimmed = raw.trim();
      if (!trimmed || raw.length > MAX_OPEN_CLOZE_CHARS) {
        return {
          ok: false,
          error: `Reading item ${item.number} requires a non-empty word answer (up to ${MAX_OPEN_CLOZE_CHARS} characters).`,
        };
      }
      validatedAnswers.push(raw);
    }
  }

  if (typeof record.writingText !== "string") {
    return { ok: false, error: "Provide an email draft in writingText." };
  }
  if (!record.writingText.trim()) {
    return { ok: false, error: "Write your email before submitting." };
  }
  if (record.writingText.length > MAX_WRITING_CHARS) {
    return {
      ok: false,
      error: `Email text must be ${MAX_WRITING_CHARS} characters or fewer.`,
    };
  }

  return {
    ok: true,
    form: record.form,
    readingAnswers: validatedAnswers,
    writingText: record.writingText,
  };
}

function evaluateReading(
  serverForm: ServerAssessmentForm,
  readingAnswers: readonly ReadingAnswerInput[],
): ReadingEvaluation {
  const bySkill: Record<SkillTag, SkillBreakdown> = {
    "main-message": { score: 0, total: 0 },
    detail: { score: 0, total: 0 },
    vocabulary: { score: 0, total: 0 },
    grammar: { score: 0, total: 0 },
  };

  const items: ReadingItemEvaluation[] = serverForm.readingItems.map((item, idx) => {
    const answer = readingAnswers[idx];
    bySkill[item.skill].total += 1;

    if (item.format === "mc") {
      const selectedIndex = answer as OptionIndex;
      const correct = selectedIndex === item.answerIndex;
      if (correct) bySkill[item.skill].score += 1;
      return {
        id: item.id,
        number: item.number,
        skill: item.skill,
        format: "mc",
        correct,
        selectedIndex,
        trap: correct ? null : (item.traps[selectedIndex] ?? "Incorrect choice."),
      };
    }

    const rawText = String(answer);
    const normalized = normalizeSingleWord(rawText);
    const isSingleWord = normalized.length > 0 && !/\s/.test(normalized);
    const correct = isSingleWord && item.acceptedWords.includes(normalized);
    if (correct) bySkill[item.skill].score += 1;

    const trap = correct
      ? null
      : !isSingleWord
        ? `Enter a single word only; multi-word answers are marked incorrect. ${item.grammarTip}`
        : item.grammarTip;

    return {
      id: item.id,
      number: item.number,
      skill: item.skill,
      format: "open-cloze",
      correct,
      submittedText: rawText.trim(),
      trap,
    };
  });

  const score = Object.values(bySkill).reduce((sum, entry) => sum + entry.score, 0);
  return {
    score,
    total: serverForm.readingItems.length,
    bySkill,
    items,
  };
}

// Adapted from the #423 email-introductions checker, tightened to require
// grammatical clauses (subject/verb structure) rather than bare keyword lists.
const FINITE_VERB_PATTERN =
  /\b(?:am|is|are|was|were|know|knows|knew|study|studies|studied|work|works|worked|live|lives|lived|met|meet|meets|meeting|have|has|had|told|tell|play|plays|go|goes|went|invite|invited|join|joined|run|runs|start|starts|begin|begins|do|does|did|can|could|may|would|will)\b|['’](?:m|s|re|ve|ll|d)\b/;

const NON_NAME_WORDS = new Set([
  "a", "an", "the", "not", "here", "writing", "emailing", "looking",
  "hoping", "interested", "happy", "glad", "sorry", "asking", "new",
  "good", "sure", "ready", "fine", "late", "busy", "free", "trying",
  "calling", "friend", "friends", "neighbor", "neighbour", "neighbors",
  "neighbours", "classmate", "classmates", "coworker", "coworkers",
  "colleague", "colleagues", "member", "student", "teacher", "very",
  "so", "really", "excited", "pleased", "thrilled", "club", "group",
  "what", "when", "where", "which", "who", "how", "because", "and",
  "from", "in", "at", "on", "to", "for", "with", "saturday",
  "wednesday",
]);

const INTRO_PHRASE_PATTERN = /\b(?:my name is|my name['’]s|i am|i['’]m|this is)\s+/i;
const INTRO_CONTINUATION_CONNECTOR = /^(?:and|from|in|at|on|who)\b/i;

const RELATIONSHIP_PREDICATE_PATTERN =
  /\b(?:(?:my|our|a|an|his|her|their|is|are|was|were)\s+(?:close\s+|good\s+|best\s+|old\s+|new\s+)?(?:friend|friends|neighbor|neighbours?|classmate|classmates|coworker|coworkers|colleague|colleagues|teammate|teammates|roommate|roommates|cousin|cousins|brother|sister)|(?:we|they)\s+(?:are|were|['’]re)\s+(?:friends|neighbors|neighbours|classmates|coworkers|colleagues|teammates|roommates|cousins)|(?:study|studies|studied|work|works|worked|live|lives|lived|met)\s+(?:with|together|near))\b/;

const ACQUAINTANCE_ORIGIN_PATTERN =
  /\b(?:know|knows|knew|met)\s+[a-z]+\s+(?:from|because|since|through)\s+(.+)/;

const PROMPT_ONLY_ORIGIN_PATTERN =
  /^(?:the\s+)?(?:photography\s+club|running\s+group|club|group|park|member)\b/;

const QUESTION_INVERSION_OR_WH_PATTERN =
  /(?:\b(?:what time|which time|when|where|which)\s+(?:do|does|did|is|are|am|will|would|can|could|should|we|you|they|it|the)\b|\b(?:do|does|did|is|are|can|could|would|will|may)\s+(?:you|we|they|it|the|i)\b[^.?!]*\?)/i;

const POLITE_INFO_REQUEST_PATTERN =
  /\b(?:(?:could|can|would)\s+you\s+(?:please\s+)?(?:tell|let\s+me\s+know|say|share|confirm|send)|(?:please\s+)?(?:tell\s+me|let\s+me\s+know)|do\s+you\s+know|i\s*(?:['’]d|would)\s+like\s+to\s+(?:know|ask)|i\s+want\s+to\s+(?:know|ask)|i(?:\s*['’]?m|\s+am)?\s+wonder(?:ing)?|(?:could|can|may)\s+i\s+ask)\b/i;

function splitClauses(lines: readonly string[]): string[] {
  return lines
    .flatMap((line) => line.split(/(?<!\b(?:Mr|Ms|Mrs|Dr|Prof))(?<=[.!?])\s+/))
    .map((c) => c.trim())
    .filter(Boolean);
}

function hasPunctuation(clause: string): boolean {
  return /[.!?,;:]/.test(clause);
}

function hasTerminalPunctuation(clause: string): boolean {
  return /[.!?]$/.test(clause.trim());
}

function looksLikeKeywordStuffing(clause: string): boolean {
  const norm = normalizeText(clause);
  const words = norm.split(" ").filter(Boolean);
  if (words.length === 0) return true;

  const hasIntroCue = /\b(?:my name is|my name['’]s|i am|i['’]m|this is)\s+[a-z]{2,}/i.test(clause);
  const hasConnectionCue =
    /\b(?:friend|friends|neighbor|neighbour|neighbors|neighbours|classmate|classmates|coworker|coworkers|colleague|colleagues|teammate|teammates|roommate|roommates|cousin|cousins|brother|sister|tarek|dani)\b/.test(
      norm,
    );
  const hasTimeOrPlaceCue =
    /\b(?:what time|which time|when|where)\b/.test(norm) ||
    (/\bmeet\b/.test(norm) && /\b(?:saturday|wednesday)\b/.test(norm));

  const cueCount = Number(hasIntroCue) + Number(hasConnectionCue) + Number(hasTimeOrPlaceCue);
  if (!hasPunctuation(clause) && cueCount >= 2) {
    return true;
  }
  if (!hasTerminalPunctuation(clause) && words.length >= 8 && cueCount >= 2) {
    return true;
  }
  return false;
}

function isRealClause(clause: string): boolean {
  const norm = normalizeText(clause);
  const words = norm.split(" ").filter(Boolean);
  return words.length >= 4 && FINITE_VERB_PATTERN.test(norm) && !looksLikeKeywordStuffing(clause);
}

function isIntroClause(clause: string): boolean {
  const words = normalizeText(clause).split(" ").filter(Boolean);
  if (words.length < 2 || looksLikeKeywordStuffing(clause)) return false;

  const match = INTRO_PHRASE_PATTERN.exec(clause);
  if (!match) return false;

  const rest = clause.slice(match.index + match[0].length).trim();
  const firstTokenMatch = /^([a-zA-Z][a-zA-Z'’-]*)(.*)$/.exec(rest);
  if (!firstTokenMatch) return false;

  const firstName = firstTokenMatch[1].toLowerCase().replace(/^['’-]+|['’-]+$/g, "");
  if (firstName.length < 2 || NON_NAME_WORDS.has(firstName)) return false;

  let afterName = firstTokenMatch[2].trim();
  if (!afterName || /^[.!?,;:-]/.test(afterName)) return true;
  if (INTRO_CONTINUATION_CONNECTOR.test(afterName)) return true;

  // Allow an optional second name token (surname) only when it is not a common non-name word
  // and is followed by end-of-clause, punctuation, or a valid connector.
  const secondTokenMatch = /^([a-zA-Z][a-zA-Z'’-]*)(.*)$/.exec(afterName);
  if (!secondTokenMatch) return false;

  const secondWord = secondTokenMatch[1].toLowerCase().replace(/^['’-]+|['’-]+$/g, "");
  if (secondWord.length < 2 || NON_NAME_WORDS.has(secondWord)) return false;

  afterName = secondTokenMatch[2].trim();
  return !afterName || /^[.!?,;:-]/.test(afterName) || INTRO_CONTINUATION_CONNECTOR.test(afterName);
}

function isConnectionClause(clause: string, rubric: ServerWritingRubric): boolean {
  if (!isRealClause(clause)) return false;
  const norm = normalizeText(clause);
  if (!rubric.connectionKeywords.test(norm)) return false;

  if (RELATIONSHIP_PREDICATE_PATTERN.test(norm)) return true;

  const originMatch = ACQUAINTANCE_ORIGIN_PATTERN.exec(norm);
  if (originMatch && !PROMPT_ONLY_ORIGIN_PATTERN.test(originMatch[1].trim())) {
    return true;
  }

  return false;
}

function isRequestClause(clause: string, rubric: ServerWritingRubric): boolean {
  if (!isRealClause(clause)) return false;
  const norm = normalizeText(clause);
  const hasQuestionOrRequest =
    (clause.trim().endsWith("?") && QUESTION_INVERSION_OR_WH_PATTERN.test(norm)) ||
    POLITE_INFO_REQUEST_PATTERN.test(clause);
  return hasQuestionOrRequest && rubric.requestDetailPattern.test(norm);
}

function evaluateWriting(serverForm: ServerAssessmentForm, draft: string): WritingEvaluation {
  const rubric = serverForm.writing.rubric;
  const wordCount = countWords(draft);
  const underMinWords = wordCount < MIN_WRITING_WORDS;
  const wordCountNote = underMinWords
    ? `Your email has ${wordCount} ${wordCount === 1 ? "word" : "words"} (aim for ${MIN_WRITING_WORDS}+ words for a complete A2 Key Part 6 response).`
    : `${wordCount} words (meets the ${MIN_WRITING_WORDS}+ word target).`;

  const lines = draft.split(/\n/).map((line) => line.trim()).filter(Boolean);
  const subjectMatch = lines[0]?.match(/^subject\s*:\s*(.*)$/i);
  const bodyLines = subjectMatch ? lines.slice(1) : lines;
  const specificSubject = Boolean(subjectMatch && rubric.subjectTopic.test(normalizeText(subjectMatch[1])));
  const clauses = splitClauses(bodyLines);

  const usedUnpunctuatedIndices = new Set<number>();

  const introIdx = clauses.findIndex((clause) => isIntroClause(clause));
  const introClause = introIdx >= 0 ? clauses[introIdx] : undefined;
  if (introIdx >= 0 && !hasPunctuation(clauses[introIdx])) {
    usedUnpunctuatedIndices.add(introIdx);
  }

  const connectionIdx = clauses.findIndex(
    (clause, idx) => !usedUnpunctuatedIndices.has(idx) && isConnectionClause(clause, rubric),
  );
  const connectionClause = connectionIdx >= 0 ? clauses[connectionIdx] : undefined;
  if (connectionIdx >= 0 && !hasPunctuation(clauses[connectionIdx])) {
    usedUnpunctuatedIndices.add(connectionIdx);
  }

  const requestIdx = clauses.findIndex(
    (clause, idx) => !usedUnpunctuatedIndices.has(idx) && isRequestClause(clause, rubric),
  );
  const requestClause = requestIdx >= 0 ? clauses[requestIdx] : undefined;

  const contentPoints: WritingContentPointEvaluation[] = [
    {
      id: "introduce-self",
      label: serverForm.writing.contentPoints[0],
      met: Boolean(introClause),
      quote: introClause ? introClause.slice(0, 180) : null,
      note: introClause ? "Met." : rubric.missingIntroTip,
    },
    {
      id: "explain-connection",
      label: serverForm.writing.contentPoints[1],
      met: Boolean(connectionClause),
      quote: connectionClause ? connectionClause.slice(0, 180) : null,
      note: connectionClause ? "Met." : rubric.missingConnectionTip,
    },
    {
      id: "ask-details",
      label: serverForm.writing.contentPoints[2],
      met: Boolean(requestClause),
      quote: requestClause ? requestClause.slice(0, 180) : null,
      note: requestClause ? "Met." : rubric.missingRequestTip,
    },
  ];

  // Organisation evaluation
  const greetingIndex = lines.findIndex((line) =>
    new RegExp(`^(?:dear|hello|hi|good (?:morning|afternoon))\\b.*\\b${rubric.recipient}\\b`, "i").test(line),
  );
  const anyGreetingIndex = lines.findIndex((line) =>
    /^(?:dear|hello|hi|good (?:morning|afternoon))\b/i.test(line),
  );
  const closingIndex = lines.findIndex((line) =>
    /^(?:thanks|thank you|kind regards|regards|best|best wishes|sincerely|all the best)\b[^.!?]*$/i.test(line),
  );
  const hasSignedOff =
    closingIndex >= 0 &&
    closingIndex < lines.length - 1 &&
    (anyGreetingIndex < 0 || closingIndex > anyGreetingIndex + 1);

  let organisation: WritingNoteEvaluation;
  if (greetingIndex >= 0 && hasSignedOff && specificSubject) {
    organisation = {
      status: "strong",
      label: "Clear email layout",
      note: "Includes a specific subject line, a greeting to the recipient, body sentences, and a closing with your name.",
    };
  } else if (anyGreetingIndex >= 0 && hasSignedOff) {
    organisation = {
      status: "partial",
      label: "Basic email layout",
      note: greetingIndex < 0
        ? "Address the recipient by name in your greeting and add a specific Subject line."
        : "Good greeting and closing; add a short Subject line that names what your email is about.",
    };
  } else {
    organisation = {
      status: "needs-work",
      label: "Needs email structure",
      note: "Format your message as an email with a greeting line at the start and a closing plus your name on a new line at the end.",
    };
  }

  // Language evaluation
  const lowercaseI = clauses.find((clause) => /(?:^|\s)i(?:'m|’m)?(?=\s|[.,!?]|$)/.test(clause));
  const realClausesCount = clauses.filter((clause) => isRealClause(clause) || isIntroClause(clause)).length;
  const hasSentenceLanguage = realClausesCount >= 2;

  let language: WritingNoteEvaluation;
  if (!hasSentenceLanguage) {
    language = {
      status: "needs-work",
      label: "Needs complete sentences",
      note: "Write complete A2 sentences with a subject and verb (for example, 'I am...' or 'What time does...') instead of isolated keywords.",
    };
  } else if (lowercaseI) {
    language = {
      status: "partial",
      label: "Check capitalization",
      note: "Your sentences are clear; remember to capitalize the pronoun 'I' everywhere in your email.",
    };
  } else {
    language = {
      status: "strong",
      label: "Clear A2 sentences",
      note: "Uses complete A2 sentences, 'be'/possessive forms, and clear punctuation.",
    };
  }

  return {
    label: "demo, uncalibrated",
    wordCount,
    minWords: MIN_WRITING_WORDS,
    underMinWords,
    wordCountNote,
    contentPoints,
    organisation,
    language,
  };
}

export function evaluateAssessmentSubmission(
  formId: AssessmentFormId,
  readingAnswers: readonly ReadingAnswerInput[],
  writingText: string,
): AssessmentEvaluation {
  const serverForm = getServerAssessmentForm(formId);
  return {
    form: formId,
    reading: evaluateReading(serverForm, readingAnswers),
    writing: evaluateWriting(serverForm, writingText),
  };
}
