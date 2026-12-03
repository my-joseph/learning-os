import type {
  ProfileSetKey,
  PublicProfileSet,
  ReadingFactKind,
  ReadingFeedback,
  WritingCheckResult,
  WritingFeedback,
} from "./types";

interface ServerReadingQuestion {
  id: string;
  fact: ReadingFactKind;
  prompt: string;
  options: [string, string, string];
  key: 0 | 1 | 2;
  traps: Record<number, string>;
  hint?: string;
}

interface ServerProfileSet {
  set: ProfileSetKey;
  title: string;
  guidance: string;
  passage: string;
  questions: ServerReadingQuestion[];
  evidenceItem: {
    id: string;
    prompt: string;
    placeholder: string;
    hint?: string;
    acceptedSentence: string;
  };
  writing: {
    prompt: string;
    checklist: string[];
    hint?: string;
  };
}

// Both passages have the same shape so the two sets are comparable:
// 1 Hi! / 2 name / 3 from (country) / 4 live (city) / 5 job / 6 hobby / 7 Nice to meet you!
// Trap notes count sentences from the start of the passage ("Hi!" is sentence 1).
export const PROFILE_SETS_SERVER: Record<ProfileSetKey, ServerProfileSet> = {
  guided: {
    set: "guided",
    title: "Practice with hints",
    guidance:
      "Read the profile. Use a hint if you need help. Then write your own profile with the 5 steps.",
    passage:
      "Hi! My name is Mateo Cruz. I'm from Mexico. I live in Puebla. I'm a chef. I make bread and draw pictures of fruit. Nice to meet you!",
    questions: [
      {
        id: "Q1",
        fact: "name",
        prompt: "1. What is his name?",
        options: ["Carlos Vega", "Mateo Cruz", "Diego Morales"],
        key: 1,
        traps: {
          0: "That name is not in the profile. Read sentence 2 again.",
          2: "That name is not in the profile. Look at sentence 2 again, word by word.",
        },
        hint: "Look for a first name and a last name. Names start with a capital letter.",
      },
      {
        id: "Q2",
        fact: "place",
        prompt: "2. Where is he from?",
        options: ["Mexico", "Brazil", "Chile"],
        key: 0,
        traps: {
          1: "That country is not in the profile. Read sentence 3 again.",
          2: "He is not from that country. Look at sentence 3 again.",
        },
        hint: "Look for a country. Do not choose a city.",
      },
      {
        id: "Q3",
        fact: "job",
        prompt: "3. What is his job?",
        options: ["An artist", "A driver", "A chef"],
        key: 2,
        traps: {
          0: "He draws pictures, but that is not his job. Read sentence 5 again.",
          1: "That job is not in the profile. Read sentence 5 again.",
        },
        hint: "Look for a job word. A job word has a or an before it.",
      },
      {
        id: "Q4",
        fact: "like",
        prompt: "4. Which sentence is true?",
        options: [
          "He plays the guitar and sings every day.",
          "He makes bread and draws pictures of fruit.",
          "He cooks fish and swims in the sea every day.",
        ],
        key: 1,
        traps: {
          0: "That is not in the profile. Read sentence 6 again.",
          2: "He is a chef, but sentence 6 says something else. Read it again.",
        },
        hint: "Look for the things he likes to do. Read the whole sentence.",
      },
    ],
    evidenceItem: {
      id: "E1",
      prompt: "5. Copy the sentence that tells the city where he lives.",
      placeholder: "Copy one sentence from the profile",
      hint: "Read every sentence. Copy all the words, from the first word to the last word.",
      acceptedSentence: "I live in Puebla.",
    },
    writing: {
      prompt:
        "Write a profile for the online art class. Use 4–6 sentences. Use details that are not real. Follow the 5 steps: (1) Hi and your name, (2) where you are from or where you live, (3) your job with a or an, (4) one thing you like or do, (5) a friendly end.",
      checklist: [
        "Hi and your name (for example, Hi! My name is ...)",
        "Where you are from or where you live",
        "Your job with a or an",
        "One thing you like or do",
        "A friendly end (for example, Nice to meet you!)",
      ],
      hint: "Use a capital letter at the start of every sentence. Use a capital letter for I, names, cities, countries, and nationalities. End every sentence with . ? or !",
    },
  },
  transfer: {
    set: "transfer",
    title: "Practice without hints",
    guidance: "",
    passage:
      "Hi! My name is Lin Mei. I'm from China. I live in Chengdu. I'm a teacher. I cook rice and take photos of birds. Nice to meet you!",
    questions: [
      {
        id: "Q1",
        fact: "name",
        prompt: "1. What is her name?",
        options: ["Zhang Min", "Wang Fang", "Lin Mei"],
        key: 2,
        traps: {
          0: "That name is not in the profile. Read sentence 2 again.",
          1: "That name is not in the profile. Look at sentence 2 again, word by word.",
        },
      },
      {
        id: "Q2",
        fact: "place",
        prompt: "2. Where is she from?",
        options: ["Japan", "China", "Thailand"],
        key: 1,
        traps: {
          0: "That country is not in the profile. Read sentence 3 again.",
          2: "She is not from that country. Look at sentence 3 again.",
        },
      },
      {
        id: "Q3",
        fact: "job",
        prompt: "3. What is her job?",
        options: ["A teacher", "A nurse", "An engineer"],
        key: 0,
        traps: {
          1: "That job is not in the profile. Read sentence 5 again.",
          2: "She is not an engineer in this profile. Look at sentence 5 again.",
        },
      },
      {
        id: "Q4",
        fact: "like",
        prompt: "4. Which sentence is true?",
        options: [
          "She plays tennis and reads books every day.",
          "She sings and walks in the park every day.",
          "She cooks rice and takes photos of birds.",
        ],
        key: 2,
        traps: {
          0: "That is not in the profile. Read sentence 6 again.",
          1: "That is not what sentence 6 says. Look at it again.",
        },
      },
    ],
    evidenceItem: {
      id: "E1",
      prompt: "5. Copy the sentence that tells the city where she lives.",
      placeholder: "Copy one sentence from the profile",
      acceptedSentence: "I live in Chengdu.",
    },
    writing: {
      prompt:
        "Write a new profile for the online art class. Use 4–6 sentences. Use details that are not real. Say your name, where you are from or where you live, your job, one thing you like or do, and a friendly end.",
      checklist: [],
    },
  },
};

export function isProfileSetKey(value: unknown): value is ProfileSetKey {
  return value === "guided" || value === "transfer";
}

export function getPublicProfileSet(setKey: ProfileSetKey): PublicProfileSet {
  const bank = PROFILE_SETS_SERVER[setKey];
  const includeHints = setKey === "guided";

  return {
    set: bank.set,
    title: bank.title,
    guidance: bank.guidance,
    passage: bank.passage,
    questions: bank.questions.map((q) => ({
      id: q.id,
      fact: q.fact,
      prompt: q.prompt,
      options: q.options,
      ...(includeHints && q.hint ? { hint: q.hint } : {}),
    })),
    evidenceItem: {
      id: bank.evidenceItem.id,
      prompt: bank.evidenceItem.prompt,
      placeholder: bank.evidenceItem.placeholder,
      ...(includeHints && bank.evidenceItem.hint ? { hint: bank.evidenceItem.hint } : {}),
    },
    writing: {
      prompt: bank.writing.prompt,
      checklist: bank.writing.checklist,
      ...(includeHints && bank.writing.hint ? { hint: bank.writing.hint } : {}),
    },
  };
}

function normalizeEvidence(text: string): string {
  return text
    .replace(/[’‘]/g, "'")
    .trim()
    .replace(/[.!?]+$/, "")
    .replace(/\s+/g, " ")
    .toLowerCase()
    .trim();
}

export function evaluateProfileReading(
  setKey: ProfileSetKey,
  answers: number[],
  evidence: string,
): ReadingFeedback {
  const bank = PROFILE_SETS_SERVER[setKey];
  const items = bank.questions.map((q, index) => {
    const selected = answers[index];
    const correct = selected === q.key;
    return {
      id: q.id,
      correct,
      message: correct
        ? "Correct."
        : q.traps[selected] ?? "Read the profile again to check this fact.",
    };
  });

  const evidenceCorrect =
    normalizeEvidence(evidence) === normalizeEvidence(bank.evidenceItem.acceptedSentence);

  const mcScore = items.filter((item) => item.correct).length;
  const totalScore = mcScore + (evidenceCorrect ? 1 : 0);

  return {
    score: totalScore,
    total: bank.questions.length + 1,
    items,
    evidence: {
      correct: evidenceCorrect,
      message: evidenceCorrect
        ? "Correct. You copied the sentence from the profile."
        : "Copy the whole sentence from the profile, word for word.",
    },
  };
}

// ---------------------------------------------------------------------------
// Writing demo checks (deterministic; word lists come from the Lecture and this unit)
// ---------------------------------------------------------------------------

const LECTURE_COUNTRIES = ["Chile", "Japan", "Thailand", "Brazil", "Mexico", "China"] as const;
const LECTURE_NATIONALITIES = [
  "Chilean",
  "Japanese",
  "Thai",
  "Brazilian",
  "Mexican",
  "Chinese",
] as const;
const LECTURE_CITIES = ["Santiago", "Osaka", "Bangkok", "Puebla", "Chengdu"] as const;
const KNOWN_PLACES = new Set<string>(
  [...LECTURE_COUNTRIES, ...LECTURE_CITIES].map((w) => w.toLowerCase()),
);
const ALL_JOBS = [
  "teacher",
  "nurse",
  "doctor",
  "student",
  "chef",
  "driver",
  "artist",
  "engineer",
] as const;
const JOB_SET = new Set<string>(ALL_JOBS);

// Words allowed between a/an and the job noun ("an art student", "a Thai teacher").
const JOB_MODIFIERS = new Set<string>([
  "art",
  "online",
  "english",
  "music",
  "math",
  "school",
  "new",
  "good",
  "young",
  "happy",
  ...LECTURE_NATIONALITIES.map((w) => w.toLowerCase()),
]);

// Words that are never a person's name after "I'm" / "My name is".
const NON_NAME_WORDS = new Set<string>([
  "a",
  "an",
  "the",
  "from",
  "in",
  "at",
  "on",
  "to",
  "and",
  "or",
  "but",
  "so",
  "too",
  "also",
  "not",
  "here",
  "there",
  "fine",
  "good",
  "great",
  "nice",
  "happy",
  "sad",
  "tired",
  "hungry",
  "busy",
  "friendly",
  "ready",
  "sorry",
  "glad",
  "ok",
  "okay",
  "well",
  "old",
  "young",
  "single",
  "married",
  "new",
  "my",
  "your",
  "his",
  "her",
  "very",
  ...Array.from(KNOWN_PLACES),
  ...LECTURE_NATIONALITIES.map((w) => w.toLowerCase()),
  ...ALL_JOBS,
]);

const PLACE_STOP_WORDS = new Set(["a", "an", "the", "my", "your", "his", "her"]);

// Activity vocabulary: verbs, nouns, and -ing forms from the Lecture and this unit.
const ACTION_VERBS = new Set<string>([
  "paint",
  "draw",
  "cook",
  "read",
  "sing",
  "swim",
  "run",
  "study",
  "write",
  "bake",
  "dance",
  "walk",
  "eat",
  "play",
  "watch",
  "make",
  "take",
  "listen",
  "speak",
]);
// These verbs need something after them ("I play guitar", not just "I play").
const VERBS_NEEDING_MORE = new Set<string>(["play", "watch", "make", "take", "listen", "speak"]);

const ACTIVITY_WORDS = new Set<string>([
  ...Array.from(ACTION_VERBS),
  "painting",
  "drawing",
  "cooking",
  "reading",
  "singing",
  "swimming",
  "running",
  "studying",
  "writing",
  "baking",
  "dancing",
  "walking",
  "eating",
  "playing",
  "watching",
  "making",
  "taking",
  "listening",
  "speaking",
  "art",
  "picture",
  "pictures",
  "photo",
  "photos",
  "photography",
  "cat",
  "cats",
  "dog",
  "dogs",
  "bird",
  "birds",
  "animal",
  "animals",
  "flower",
  "flowers",
  "sea",
  "nature",
  "fruit",
  "food",
  "bread",
  "rice",
  "fish",
  "coffee",
  "tea",
  "book",
  "books",
  "music",
  "song",
  "songs",
  "guitar",
  "piano",
  "football",
  "soccer",
  "tennis",
  "basketball",
  "sport",
  "sports",
  "game",
  "games",
  "movie",
  "movies",
  "english",
  "park",
  "friends",
  "family",
]);
// Small words that may appear inside an activity phrase.
const FUNCTION_WORDS = new Set<string>([
  "and",
  "or",
  "the",
  "a",
  "an",
  "my",
  "to",
  "of",
  "in",
  "at",
  "with",
  "on",
  "every",
  "day",
  "i",
  "like",
  "love",
  "enjoy",
  "also",
  "really",
  "very",
  "much",
  "lot",
]);

function normalizeApostrophes(text: string): string {
  return text.replace(/[’‘]/g, "'");
}

function capitalizeWord(word: string): string {
  return word.length > 0 ? word[0].toUpperCase() + word.slice(1) : word;
}

/** All matches of a global regex, including zero-width ones (avoids String.matchAll for the TS target). */
function allMatches(re: RegExp, text: string): RegExpExecArray[] {
  const results: RegExpExecArray[] = [];
  const global = new RegExp(re.source, re.flags.includes("g") ? re.flags : `${re.flags}g`);
  let match: RegExpExecArray | null;
  while ((match = global.exec(text)) !== null) {
    results.push(match);
    if (match[0].length === 0) global.lastIndex += 1;
  }
  return results;
}

/** True when every word is a known activity/function word and at least `minContent` are activity words. */
function isActivityPhrase(text: string, minContent: number): boolean {
  const tokens = text
    .toLowerCase()
    .replace(/[^a-z\s]/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  if (tokens.length === 0) return minContent === 0;
  let content = 0;
  for (const token of tokens) {
    if (ACTIVITY_WORDS.has(token)) content += 1;
    else if (!FUNCTION_WORDS.has(token)) return false;
  }
  return content >= minContent;
}

// Zero-width matches at every "I ..." so a later clause is checked even when an earlier one fails.
const LIKE_RE = /(?=\bi\s+(?:also\s+|really\s+)?(?:like|love|enjoy)\s+(.+)$)/gi;
const HOBBY_RE = /\bmy\s+(?:hobby\s+is|hobbies\s+are|favorite\s+activity\s+is)\s+(.+)$/i;
const ACTION_RE = /(?=\bi\s+(?:also\s+|really\s+|often\s+)?([a-z]+)\b(.*)$)/gi;

function isAllowedLikeActivity(sentence: string): boolean {
  const clean = normalizeApostrophes(sentence);
  for (const match of allMatches(LIKE_RE, clean)) {
    if (isActivityPhrase(match[1], 1)) return true;
  }
  const hobby = clean.match(HOBBY_RE);
  if (hobby && isActivityPhrase(hobby[1], 1)) return true;

  for (const match of allMatches(ACTION_RE, clean)) {
    const verb = match[1].toLowerCase();
    if (!ACTION_VERBS.has(verb)) continue;
    if (isActivityPhrase(match[2], VERBS_NEEDING_MORE.has(verb) ? 1 : 0)) return true;
  }
  return false;
}

function isLikeAttempt(sentence: string): boolean {
  const clean = normalizeApostrophes(sentence);
  if (allMatches(LIKE_RE, clean).length > 0 || HOBBY_RE.test(clean)) return true;
  for (const match of allMatches(ACTION_RE, clean)) {
    if (ACTION_VERBS.has(match[1].toLowerCase())) return true;
  }
  return false;
}

function splitSentences(draft: string): string[] {
  return draft
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .flatMap((line) => line.split(/(?<=[.!?])\s+/))
    .map((s) => s.trim())
    .filter(Boolean);
}

function articleFor(word: string): "a" | "an" {
  const lower = word.toLowerCase();
  if (/^(uni|use|eu|one)/.test(lower)) return "a";
  if (/^(hour|honest)/.test(lower)) return "an";
  return /^[aeiou]/.test(lower) ? "an" : "a";
}

interface JobPhrase {
  sentence: string;
  article: "a" | "an" | null;
  phrase: string; // learner's words from the first word after the article to the job noun
}

const JOB_RE =
  /\b(?:i\s+am|i'm|my\s+job\s+(?:is|'s))\s+(?:(a|an)\s+)?([a-z]+(?:\s+[a-z]+){0,2})/i;

function findJobPhrase(sentence: string): JobPhrase | undefined {
  const match = normalizeApostrophes(sentence).match(JOB_RE);
  if (!match) return undefined;
  const words = match[2].split(/\s+/);
  const jobIndex = words.findIndex((w) => JOB_SET.has(w.toLowerCase()));
  if (jobIndex < 0) return undefined;
  if (!words.slice(0, jobIndex).every((w) => JOB_MODIFIERS.has(w.toLowerCase()))) return undefined;
  return {
    sentence,
    article: match[1] ? (match[1].toLowerCase() as "a" | "an") : null,
    phrase: words.slice(0, jobIndex + 1).join(" "),
  };
}

function findName(sentence: string): boolean {
  const clean = normalizeApostrophes(sentence);
  // "My name is X": any word that is not a function word counts (lowercase is a capital-letter issue).
  const nameIs = clean.match(/\bmy\s+name\s+(?:is|'s)\s+([a-zA-Z]{2,})/i);
  if (nameIs && !NON_NAME_WORDS.has(nameIs[1].toLowerCase())) return true;
  // "I'm X": only a capitalized word counts, so "I'm friendly" or "I'm 25" are not names.
  for (const match of allMatches(/\b(?:i\s+am|i'm)\s+([a-zA-Z]{2,})/gi, clean)) {
    const word = match[1];
    if (/^[A-Z]/.test(word) && !NON_NAME_WORDS.has(word.toLowerCase())) return true;
  }
  return false;
}

interface PlaceFinding {
  sentence?: string;
  lowercaseAttempt?: string;
}

function placeWordOk(word: string): boolean {
  const lower = word.toLowerCase();
  if (PLACE_STOP_WORDS.has(lower)) return false;
  if (KNOWN_PLACES.has(lower)) return true; // capital letter is reported by the capitals check
  return /^[A-Z][a-zA-Z]+$/.test(word); // any other place must be written with a capital letter
}

function findPlace(sentences: string[]): PlaceFinding {
  const nationalityRe = new RegExp(
    `\\b(?:i\\s+am|i'm)\\s+(?:${LECTURE_NATIONALITIES.join("|")})\\b`,
    "i",
  );
  const placePatterns = [
    /\b(?:i\s+am|i'm)\s+from\s+([a-zA-Z]+)/i,
    /\bi\s+live\s+in\s+([a-zA-Z]+)/i,
    /\b(?:i\s+am|i'm)\s+an?\s+[a-z]+(?:\s+[a-z]+)?\s+in\s+([a-zA-Z]+)/i,
  ];
  let lowercaseAttempt: string | undefined;
  for (const sentence of sentences) {
    const clean = normalizeApostrophes(sentence);
    if (nationalityRe.test(clean)) return { sentence };
    for (const pattern of placePatterns) {
      const match = clean.match(pattern);
      if (!match) continue;
      if (placeWordOk(match[1])) return { sentence };
      if (!PLACE_STOP_WORDS.has(match[1].toLowerCase()) && /^[a-z]/.test(match[1])) {
        lowercaseAttempt ??= sentence;
      }
    }
  }
  return { lowercaseAttempt };
}

export function evaluateProfileWriting(draft: string): WritingFeedback {
  const sentences = splitSentences(draft);
  // Passing whole-profile checks show a sample of the learner's words, never a greeting or a closing line.
  const GREETING_RE = /^\s*(?:hi|hello|nice to meet you)\b/i;
  const sampleQuote = sentences.find((s) => !GREETING_RE.test(s)) ?? sentences[0] ?? "";

  // 1. Sentence count (4-6)
  const sentenceCountPassed = sentences.length >= 4 && sentences.length <= 6;
  const sentenceCountCheck: WritingCheckResult = {
    id: "sentenceCount",
    label: "Sentence count (4–6)",
    passed: sentenceCountPassed,
    quote: sentenceCountPassed ? sampleQuote : "", // a failing count is about the whole profile: no sentence to quote
    detail: sentenceCountPassed
      ? `You wrote ${sentences.length} sentences (goal: 4–6 sentences).`
      : sentences.length < 4
        ? `You wrote ${sentences.length} ${sentences.length === 1 ? "sentence" : "sentences"}. Write 4 to 6 sentences with the 5 profile steps.`
        : `You wrote ${sentences.length} sentences. Write only 4 to 6 short sentences.`,
  };

  // 2. Content: Name
  const nameSentence = sentences.find(findName);
  const contentNameCheck: WritingCheckResult = {
    id: "contentName",
    label: "Content: Name",
    passed: Boolean(nameSentence),
    quote: nameSentence ?? "",
    detail: nameSentence
      ? "You wrote your name."
      : 'I cannot see your name in your profile. Write your name, for example "My name is Ana Silva." or "I\'m Ana Silva."',
  };

  // 3. Content: Where from or live (a place must be a Lecture place or start with a capital letter)
  const place = findPlace(sentences);
  const contentPlaceCheck: WritingCheckResult = {
    id: "contentPlace",
    label: "Content: Where from or live",
    passed: Boolean(place.sentence),
    quote: place.sentence ?? place.lowercaseAttempt ?? "",
    detail: place.sentence
      ? "You wrote where you are from or where you live."
      : place.lowercaseAttempt
        ? 'Write the name of the place with a capital letter, for example "I\'m from Brazil." or "I live in Bangkok."'
        : 'I cannot see where you are from or live. Write it, for example "I\'m from Brazil." or "I live in Bangkok."',
  };

  // 4. Content: Job (Lecture job nouns, with an optional word like "art" before them)
  const jobPhrases = sentences
    .map(findJobPhrase)
    .filter((item): item is JobPhrase => Boolean(item));
  const jobAttemptSentence = sentences.find((sentence) =>
    /\b(?:i\s+am|i'm|my\s+job\s+(?:is|'s))\s+(?:a|an)\s+[a-z]{2,}\b/i.test(
      normalizeApostrophes(sentence),
    ),
  );
  const contentJobCheck: WritingCheckResult = {
    id: "contentJob",
    label: "Content: Job",
    passed: jobPhrases.length > 0,
    quote: jobPhrases[0]?.sentence ?? jobAttemptSentence ?? "",
    detail:
      jobPhrases.length > 0
        ? "You wrote your job."
        : 'I cannot see your job in your profile. Write your job with one of these words: teacher, nurse, doctor, student, artist, engineer, chef, or driver. For example: "I\'m a teacher."',
  };

  // 5. Content: One thing you like or do (activity words from the Lecture and this unit)
  const likeSentence = sentences.find(isAllowedLikeActivity);
  const likeAttemptSentence = sentences.find(isLikeAttempt);
  const contentLikeCheck: WritingCheckResult = {
    id: "contentLike",
    label: "Content: One like or activity",
    passed: Boolean(likeSentence),
    quote: likeSentence ?? likeAttemptSentence ?? "",
    detail: likeSentence
      ? "You wrote one thing you like or do."
      : 'I cannot see one thing you like or do. Write it with words from this unit, for example "I like painting.", "I paint pictures.", or "I take photos of cats."',
  };

  // 6. Article a / an before a job noun
  const wrongArticle = jobPhrases.find(
    (item) => item.article !== null && item.article !== articleFor(item.phrase),
  );
  const missingArticle = jobPhrases.find((item) => item.article === null);
  let articlePassed = false;
  let articleQuote = jobPhrases[0]?.sentence ?? jobAttemptSentence ?? "";
  let articleDetail =
    'Write your job with a or an, for example "I\'m a teacher." or "I\'m an artist."';
  if (missingArticle) {
    const expected = articleFor(missingArticle.phrase);
    articleQuote = missingArticle.sentence;
    articleDetail = `Write "${expected}" before "${missingArticle.phrase}": "${expected} ${missingArticle.phrase}".`;
  } else if (wrongArticle) {
    const expected = articleFor(wrongArticle.phrase);
    articleQuote = wrongArticle.sentence;
    articleDetail = `Write "${expected}" (not "${wrongArticle.article}") before "${wrongArticle.phrase}": "${expected} ${wrongArticle.phrase}".`;
  } else if (jobPhrases.length > 0) {
    articlePassed = true;
    articleDetail = "You used a or an before your job.";
  }
  const articleJobCheck: WritingCheckResult = {
    id: "articleJob",
    label: "Job article (a / an)",
    passed: articlePassed,
    quote: articleQuote,
    detail: articleDetail,
  };

  // 7. Capital letters (sentence start, I, names after "My name is", Lecture countries/nationalities/cities).
  // Each issue is tied to the sentence that has it, so the quote is always a sentence with a problem.
  const capIssues: { quote: string; message: string }[] = [];
  const seenCapMessages = new Set<string>();
  const addCapIssue = (quote: string, message: string) => {
    if (seenCapMessages.has(message)) return;
    seenCapMessages.add(message);
    capIssues.push({ quote, message });
  };
  const CAPITAL_I_MESSAGE = 'Always use a capital "I" for the word I (and "I\'m").';
  const lowercaseIRe = /(?:^|[\s([{"'“‘])(i(?:['’](?:m|d|ve|ll))?)(?=[\s.,!?;:)\]}"'”’]|$)/;

  for (const sentence of sentences) {
    // 7a. Sentence start
    const trimmed = sentence.replace(/^["'“‘(\[]*/, "");
    if (/^[a-z]/.test(trimmed)) {
      const iStart = trimmed.match(/^(i(?:['’](?:m|d|ve|ll))?)(?=[\s.,!?;:)\]}"'”’]|$)/);
      if (iStart) addCapIssue(sentence, CAPITAL_I_MESSAGE);
      else addCapIssue(sentence, `Start "${trimmed.slice(0, 32)}" with a capital letter.`);
    }

    // 7b. Lowercase "i" / "i'm" inside the sentence
    if (lowercaseIRe.test(sentence)) addCapIssue(sentence, CAPITAL_I_MESSAGE);

    // 7c. Lecture countries, nationalities, and cities
    for (const canonical of [...LECTURE_COUNTRIES, ...LECTURE_NATIONALITIES, ...LECTURE_CITIES]) {
      const wordRe = new RegExp(`\\b(${canonical})\\b`, "gi");
      let wordMatch: RegExpExecArray | null;
      while ((wordMatch = wordRe.exec(sentence)) !== null) {
        const found = wordMatch[1];
        if (found[0] !== canonical[0]) {
          addCapIssue(sentence, `Write "${canonical}" with a capital letter (you wrote "${found}").`);
        }
      }
    }

    // 7d. Lowercase name after "My name is". The first word is the name; a second word counts only
    // when the first is also lowercase and the sentence ends right after it ("my name is ana silva.").
    const normalized = normalizeApostrophes(sentence);
    const nameIntro = normalized.match(/\bmy\s+name\s+(?:is|'s)\s+([a-zA-Z]+)(?:\s+([a-zA-Z]+))?/i);
    if (!nameIntro) continue;
    const [whole, first, second] = nameIntro;
    if (NON_NAME_WORDS.has(first.toLowerCase()) || !/^[a-z]/.test(first)) continue;
    addCapIssue(sentence, `Write the name "${capitalizeWord(first)}" with a capital letter.`);
    const tail = normalized.slice((nameIntro.index ?? 0) + whole.length);
    if (
      second &&
      /^[a-z]/.test(second) &&
      !NON_NAME_WORDS.has(second.toLowerCase()) &&
      /^\s*[.!?,;]?\s*$/.test(tail)
    ) {
      addCapIssue(sentence, `Write the name "${capitalizeWord(second)}" with a capital letter.`);
    }
  }

  const capitalsPassed = capIssues.length === 0;
  const capitalQuotes = Array.from(new Set(capIssues.map((item) => item.quote))).slice(0, 2);
  const capitalsCheck: WritingCheckResult = {
    id: "capitals",
    label: "Capital letters",
    passed: capitalsPassed,
    quote: capitalsPassed ? sampleQuote : capitalQuotes.join(" / "),
    detail: capitalsPassed
      ? 'Your sentences start with a capital letter. "I", names, cities, countries, and nationalities have capital letters.'
      : capIssues
          .slice(0, 3)
          .map((item) => item.message)
          .join(" "),
  };

  // 8. Sentence-final punctuation (. ? !): quote the sentences that have no ending mark
  const endMarkRe = /[.!?]["'”’)\]]*$/;
  const unpunctuated = sentences.filter((sentence) => !endMarkRe.test(sentence));
  const punctuationPassed = unpunctuated.length === 0 && sentences.length > 0;
  const punctuationCheck: WritingCheckResult = {
    id: "punctuation",
    label: "Ending punctuation (. ? !)",
    passed: punctuationPassed,
    quote: punctuationPassed ? sampleQuote : unpunctuated.slice(0, 2).join(" / "),
    detail: punctuationPassed
      ? 'Every sentence ends with ".", "?", or "!".'
      : 'End every sentence with a period ("."), a question mark ("?"), or an exclamation mark ("!").',
  };

  const checks: WritingCheckResult[] = [
    sentenceCountCheck,
    contentNameCheck,
    contentPlaceCheck,
    contentJobCheck,
    contentLikeCheck,
    articleJobCheck,
    capitalsCheck,
    punctuationCheck,
  ];

  const contentBreakdown = {
    name: contentNameCheck.passed,
    place: contentPlaceCheck.passed,
    job: contentJobCheck.passed,
    like: contentLikeCheck.passed,
  };
  const contentScore = Object.values(contentBreakdown).filter(Boolean).length;

  // At most 2 corrections
  const rawCorrections: string[] = [];
  if (!capitalsCheck.passed) {
    rawCorrections.push(`Fix capital letters in "${capitalsCheck.quote}": ${capitalsCheck.detail}`);
  }
  if (!punctuationCheck.passed) {
    rawCorrections.push(
      `Add ".", "?", or "!" at the end of "${unpunctuated[0].slice(0, 60)}".`,
    );
  }
  // When no job was found, the "Add your job" note below covers it (no duplicate note).
  if (!articleJobCheck.passed && jobPhrases.length > 0) {
    rawCorrections.push(articleJobCheck.detail);
  }
  if (!sentenceCountCheck.passed) {
    rawCorrections.push(sentenceCountCheck.detail);
  }
  const missingFacts: string[] = [];
  if (!contentBreakdown.name) missingFacts.push("your name");
  if (!contentBreakdown.place) missingFacts.push("where you are from or live");
  if (!contentBreakdown.job) missingFacts.push("your job");
  if (!contentBreakdown.like) missingFacts.push("one thing you like or do");
  if (missingFacts.length > 0) {
    rawCorrections.push(`Add ${missingFacts.join(", ")} in sentences.`);
  }

  const corrections = rawCorrections.slice(0, 2);
  const passedCount = checks.filter((c) => c.passed).length;
  const summary =
    corrections.length === 0
      ? "All demo checks passed. Your profile has the 5 steps, capital letters, and ending punctuation."
      : `${passedCount} of ${checks.length} demo checks passed. Fix ${corrections.length === 1 ? "this note" : "these two notes"}, then change your profile one time.`;

  return {
    label: "demo checks",
    sentenceCount: sentences.length,
    contentScore,
    contentBreakdown,
    checks,
    corrections,
    summary,
  };
}
