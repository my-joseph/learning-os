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

export const PROFILE_SETS_SERVER: Record<ProfileSetKey, ServerProfileSet> = {
  guided: {
    set: "guided",
    title: "Guided practice",
    guidance:
      "Read the short profile carefully and use the hints if you get stuck. For your own profile, follow the 5 steps and check capital letters and sentence endings.",
    passage:
      "Hi! My name is Mateo Cruz. I'm Mexican, and I live in Puebla. I'm a chef. I like cooking and drawing fruit. My email address is mateo.cruz@example.com. Nice to meet you!",
    questions: [
      {
        id: "Q1",
        fact: "name",
        prompt: "1. What is his name?",
        options: ["Carlos Vega", "Mateo Cruz", "Diego Morales"],
        key: 1,
        traps: {
          0: "That name is not in this profile. Read the first sentence again.",
          2: "That name does not appear in the profile. Check the greeting carefully.",
        },
        hint: "Look for the greeting part where the writer introduces themselves.",
      },
      {
        id: "Q2",
        fact: "place",
        prompt: "2. Where does he live?",
        options: ["Puebla", "Monterrey", "Mexico City"],
        key: 0,
        traps: {
          1: "That city is not in this profile. Check the second sentence again.",
          2: "He does not live in that city. Look at the city name in the second sentence.",
        },
        hint: "Look for the part that tells the writer's home city.",
      },
      {
        id: "Q3",
        fact: "job",
        prompt: "3. What is his job?",
        options: ["An artist", "A driver", "A chef"],
        key: 2,
        traps: {
          0: "He is joining an art class, but that is not his job. Read the third sentence again.",
          1: "That job is not in this profile. Check the third sentence carefully.",
        },
        hint: "Look for the part where the writer tells what work they do.",
      },
      {
        id: "Q4",
        fact: "like",
        prompt: "4. What does he like?",
        options: [
          "Playing guitar and singing",
          "Cooking and drawing fruit",
          "Baking bread and gardening",
        ],
        key: 1,
        traps: {
          0: "Those activities are not in this profile. Read the fourth sentence again.",
          2: "The profile does not say he likes baking or gardening. Check the fourth sentence.",
        },
        hint: "Look for the part that tells about the writer's hobbies or free-time activities.",
      },
    ],
    evidenceItem: {
      id: "E1",
      prompt: "5. Copy the sentence from the profile that tells his job.",
      placeholder: "Copy one exact sentence from the profile",
      hint: "Find the sentence about what work he does, and copy every word from start to finish.",
      acceptedSentence: "I'm a chef.",
    },
    writing: {
      prompt:
        "Write a 4–6 sentence profile for the online art class using fictional details. Follow all 5 steps: (1) greeting and name, (2) where you're from or live, (3) your job with a/an, (4) one thing you like or do, and (5) a friendly end.",
      checklist: [
        "Greeting and name (for example, Hi! My name is ...)",
        "Where you are from or where you live",
        "Your job using a or an",
        "One thing you like or do",
        "A friendly ending (for example, Nice to meet you!)",
      ],
      hint: "Start each sentence with a capital letter, capitalize I, names, cities, countries, and nationalities, and end with ., ?, or !.",
    },
  },
  transfer: {
    set: "transfer",
    title: "Independent transfer",
    guidance: "",
    passage:
      "Hi! I'm Lin Mei. I'm from China, and I live in Chengdu. I'm an engineer. I like painting birds and reading. Nice to meet you!",
    questions: [
      {
        id: "Q1",
        fact: "name",
        prompt: "1. What is her name?",
        options: ["Zhang Min", "Wang Fang", "Lin Mei"],
        key: 2,
        traps: {
          0: "That name is not in this profile. Check the opening sentence again.",
          1: "That name does not appear in the profile. Re-read the first line carefully.",
        },
      },
      {
        id: "Q2",
        fact: "place",
        prompt: "2. Where is she from?",
        options: ["Thailand", "China", "Japan"],
        key: 1,
        traps: {
          0: "That country is not in this profile. Check the second sentence again.",
          2: "She is not from that country. Read the second sentence carefully.",
        },
      },
      {
        id: "Q3",
        fact: "job",
        prompt: "3. What is her job?",
        options: ["An engineer", "A doctor", "A student"],
        key: 0,
        traps: {
          1: "That job is not in this profile. Check the third sentence.",
          2: "She is not a student in this profile. Look closely at the third sentence.",
        },
      },
      {
        id: "Q4",
        fact: "like",
        prompt: "4. What does she like?",
        options: [
          "Listening to music and swimming",
          "Walking in the park",
          "Painting birds and reading",
        ],
        key: 2,
        traps: {
          0: "Those activities are not in this profile. Read the fourth sentence carefully.",
          1: "The profile does not mention walking in the park. Check what she says she likes.",
        },
      },
    ],
    evidenceItem: {
      id: "E1",
      prompt: "5. Copy the sentence from the profile that tells what she likes.",
      placeholder: "Copy one exact sentence from the profile",
      acceptedSentence: "I like painting birds and reading.",
    },
    writing: {
      prompt:
        "Write a new 4–6 sentence profile for a fictional person joining the online art class. Include greeting and name, where from or live, job, one thing you like or do, and a friendly end.",
      checklist: [
        "Greeting and name",
        "Where you are from or where you live",
        "Your job using a or an",
        "One thing you like or do",
        "A friendly ending",
      ],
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
        : q.traps[selected] ?? "Re-read the profile carefully to check this fact.",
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
        ? "Correct. You copied the exact sentence from the profile."
        : "Copy the exact full sentence from the profile that answers this question.",
    },
  };
}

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
const JOBS_A = ["teacher", "nurse", "doctor", "student", "chef", "driver"] as const;
const JOBS_AN = ["artist", "engineer"] as const;
const ALL_JOBS = [...JOBS_A, ...JOBS_AN] as const;

const NON_NAME_WORDS = new Set([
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
  "not",
  "here",
  "fine",
  "good",
  "happy",
  "ready",
  "sorry",
  "glad",
  "new",
  "my",
  "your",
  "his",
  "her",
  "very",
  ...LECTURE_COUNTRIES.map((w) => w.toLowerCase()),
  ...LECTURE_NATIONALITIES.map((w) => w.toLowerCase()),
  ...LECTURE_CITIES.map((w) => w.toLowerCase()),
  ...ALL_JOBS,
]);

// Allow-listed Lecture and A1 unit activity verbs, gerunds, and nouns
const ACTIVITY_VERBS_INTRANSITIVE_OK = new Set([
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
]);

const ACTIVITY_VERBS_REQUIRING_OBJECT = new Set(["play", "watch", "make"]);

const ACTIVITY_NOUNS_AND_GERUNDS = new Set([
  "art",
  "paint",
  "painting",
  "picture",
  "pictures",
  "draw",
  "drawing",
  "photo",
  "photos",
  "photography",
  "cat",
  "cats",
  "flower",
  "flowers",
  "sea",
  "cook",
  "cooking",
  "fruit",
  "bird",
  "birds",
  "read",
  "reading",
  "book",
  "books",
  "music",
  "song",
  "songs",
  "sing",
  "singing",
  "dance",
  "dancing",
  "swim",
  "swimming",
  "run",
  "running",
  "walk",
  "walking",
  "bake",
  "baking",
  "write",
  "writing",
  "study",
  "studying",
  "play",
  "playing",
  "football",
  "soccer",
  "tennis",
  "sport",
  "sports",
  "game",
  "games",
  "movie",
  "movies",
  "food",
  "coffee",
  "tea",
  "dog",
  "dogs",
  "animal",
  "animals",
  "nature",
  "eat",
  "eating",
  "take photos",
  "taking photos",
  "listen to music",
  "listening to music",
]);

function isAllowedLikeActivity(sentence: string): boolean {
  const clean = normalizeApostrophes(sentence);
  const likeMatch = clean.match(
    /\b(?:i\s+(?:also\s+|really\s+)?(?:like|love|enjoy)|my\s+(?:hobby|favorite\s+activity)\s+is)\s+(?:to\s+|the\s+|a\s+|an\s+)?([a-z]+(?:\s+[a-z]+(?:\s+[a-z]+)?)?)\b/i,
  );
  if (likeMatch) {
    const words = likeMatch[1].toLowerCase().split(/\s+/);
    const first = words[0];
    const firstTwo = words.slice(0, 2).join(" ");
    const firstThree = words.slice(0, 3).join(" ");
    return (
      ACTIVITY_NOUNS_AND_GERUNDS.has(first) ||
      ACTIVITY_NOUNS_AND_GERUNDS.has(firstTwo) ||
      ACTIVITY_NOUNS_AND_GERUNDS.has(firstThree)
    );
  }

  const takePhotosMatch = clean.match(/\bi\s+(?:also\s+|really\s+)?take\s+photos(?:\s+of\s+(?:the\s+|my\s+)?([a-z]+))?\b/i);
  if (takePhotosMatch) {
    const objectWord = takePhotosMatch[1]?.toLowerCase();
    return !objectWord || ACTIVITY_NOUNS_AND_GERUNDS.has(objectWord);
  }

  const listenMatch = clean.match(/\bi\s+(?:also\s+|really\s+)?listen\s+to\s+(?:the\s+|my\s+)?([a-z]+)\b/i);
  if (listenMatch) {
    return ACTIVITY_NOUNS_AND_GERUNDS.has(listenMatch[1].toLowerCase());
  }

  const actionMatch = clean.match(
    /\bi\s+(?:also\s+|really\s+)?([a-z]+)(?:\s+(?:of|the|a|an|my)?\s*([a-z]+))?(?=[\s.,!?;:]|$)/i,
  );
  if (!actionMatch) return false;
  const verb = actionMatch[1].toLowerCase();
  const objectWord = actionMatch[2]?.toLowerCase();
  if (ACTIVITY_VERBS_INTRANSITIVE_OK.has(verb)) {
    return !objectWord || ACTIVITY_NOUNS_AND_GERUNDS.has(objectWord);
  }
  if (ACTIVITY_VERBS_REQUIRING_OBJECT.has(verb)) {
    return Boolean(objectWord && ACTIVITY_NOUNS_AND_GERUNDS.has(objectWord));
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

function normalizeApostrophes(text: string): string {
  return text.replace(/[’‘]/g, "'");
}

function capitalizeWord(word: string): string {
  return word.length > 0 ? word[0].toUpperCase() + word.slice(1) : word;
}

export function evaluateProfileWriting(draft: string): WritingFeedback {
  const sentences = splitSentences(draft);
  const lines = draft
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean);
  const fallbackQuote = sentences[0] ?? draft.trim().slice(0, 120);

  // 1. Sentence count (4-6)
  const sentenceCountPassed = sentences.length >= 4 && sentences.length <= 6;
  const sentenceCountCheck: WritingCheckResult = {
    id: "sentenceCount",
    label: "Sentence count (4–6)",
    passed: sentenceCountPassed,
    quote: sentences.join(" ").slice(0, 160) || fallbackQuote,
    detail: sentenceCountPassed
      ? `You wrote ${sentences.length} sentences (target: 4–6 sentences).`
      : sentences.length < 4
        ? `You wrote ${sentences.length} ${sentences.length === 1 ? "sentence" : "sentences"}. Write 4 to 6 sentences following the 5 profile steps.`
        : `You wrote ${sentences.length} sentences. Keep your profile to 4–6 short sentences.`,
  };

  // 2. Content: Name
  const nameSentence = sentences.find((sentence) => {
    const clean = normalizeApostrophes(sentence);
    const match = clean.match(
      /\b(?:my\s+name\s+(?:is|'s)|i\s+am|i'm)\s+([a-z]{2,})(?:\s+([a-z]{2,}))?/i,
    );
    if (!match) return false;
    const firstWord = match[1].toLowerCase();
    return !NON_NAME_WORDS.has(firstWord);
  });
  const contentNameCheck: WritingCheckResult = {
    id: "contentName",
    label: "Content: Name",
    passed: Boolean(nameSentence),
    quote: nameSentence ?? fallbackQuote,
    detail: nameSentence
      ? "You introduced your name in a complete sentence."
      : 'Introduce your name with a sentence such as "My name is ..." or "I\'m ...".',
  };

  // 3. Content: Where from or live
  const nationalityPattern = LECTURE_NATIONALITIES.join("|");
  const placeRe = new RegExp(
    `\\b(?:(?:i\\s+am|i'm)\\s+from\\s+(?!a\\b|an\\b|the\\b)[a-z]{2,}|i\\s+live\\s+in\\s+(?!a\\b|an\\b|the\\b)[a-z]{2,}|(?:i\\s+am|i'm)\\s+(?:${nationalityPattern}))\\b`,
    "i",
  );
  const placeSentence = sentences.find((sentence) =>
    placeRe.test(normalizeApostrophes(sentence)),
  );
  const contentPlaceCheck: WritingCheckResult = {
    id: "contentPlace",
    label: "Content: Where from or live",
    passed: Boolean(placeSentence),
    quote: placeSentence ?? fallbackQuote,
    detail: placeSentence
      ? "You stated where you are from or where you live."
      : 'Add where you are from or where you live (for example, "I\'m from Brazil." or "I live in Bangkok.").',
  };

  // 4. Content: Job (strictly checked against Lecture job allow-list)
  const jobsPattern = ALL_JOBS.join("|");
  const jobAttemptSentence = sentences.find((sentence) =>
    /\b(?:i\s+am|i'm|my\s+job\s+(?:is|'s))\s+(?:a|an)\s+[a-z]{2,}\b/i.test(
      normalizeApostrophes(sentence),
    ),
  );
  const jobSentence = sentences.find((sentence) =>
    new RegExp(
      `\\b(?:i\\s+am|i'm|my\\s+job\\s+(?:is|'s))\\s+(?:(?:a|an)\\s+)?(?:${jobsPattern})\\b`,
      "i",
    ).test(normalizeApostrophes(sentence)),
  );
  const contentJobCheck: WritingCheckResult = {
    id: "contentJob",
    label: "Content: Job",
    passed: Boolean(jobSentence),
    quote: jobSentence ?? jobAttemptSentence ?? fallbackQuote,
    detail: jobSentence
      ? "You included your job in a complete sentence."
      : 'State a job from the unit vocabulary using "I\'m a ..." or "I\'m an ..." (for example: teacher, nurse, doctor, student, artist, engineer, chef, or driver).',
  };

  // 5. Content: One thing you like or do (strictly checked against Lecture/unit activity allow-list)
  const likeAttemptSentence = sentences.find((sentence) =>
    /\b(?:i\s+(?:also\s+|really\s+)?(?:like|love|enjoy)|my\s+(?:hobby|favorite\s+activity)\s+is)\b/i.test(
      normalizeApostrophes(sentence),
    ),
  );
  const likeSentence = sentences.find((sentence) => isAllowedLikeActivity(sentence));
  const contentLikeCheck: WritingCheckResult = {
    id: "contentLike",
    label: "Content: One like or activity",
    passed: Boolean(likeSentence),
    quote: likeSentence ?? likeAttemptSentence ?? fallbackQuote,
    detail: likeSentence
      ? "You shared one thing you like or do."
      : 'Add a clear activity you like or do (for example, "I like painting.", "I paint pictures.", or "I take photos of cats.").',
  };

  // 6. Article a / an before a job noun (strictly checked against Lecture job allow-list)
  const jobsAPattern = JOBS_A.join("|");
  const jobsAnPattern = JOBS_AN.join("|");
  let articlePassed = false;
  let articleQuote = jobSentence ?? jobAttemptSentence ?? fallbackQuote;
  let articleDetail =
    'Include a unit job using "a" or "an" (for example, "I\'m a teacher." or "I\'m an artist.").';

  const missingArticleSentence = sentences.find((sentence) =>
    new RegExp(
      `\\b(?:i\\s+am|i'm|my\\s+job\\s+(?:is|'s))\\s+(?:${jobsPattern})\\b`,
      "i",
    ).test(normalizeApostrophes(sentence)),
  );
  const wrongAnBeforeVowelJob = sentences.find((sentence) =>
    new RegExp(
      `\\b(?:i\\s+am|i'm|my\\s+job\\s+(?:is|'s))\\s+a\\s+(?:${jobsAnPattern})\\b`,
      "i",
    ).test(normalizeApostrophes(sentence)),
  );
  const wrongABeforeConsonantJob = sentences.find((sentence) =>
    new RegExp(
      `\\b(?:i\\s+am|i'm|my\\s+job\\s+(?:is|'s))\\s+an\\s+(?:${jobsAPattern})\\b`,
      "i",
    ).test(normalizeApostrophes(sentence)),
  );
  const validArticleSentence = sentences.find((sentence) => {
    const clean = normalizeApostrophes(sentence);
    return (
      new RegExp(
        `\\b(?:i\\s+am|i'm|my\\s+job\\s+(?:is|'s))\\s+a\\s+(?:${jobsAPattern})\\b`,
        "i",
      ).test(clean) ||
      new RegExp(
        `\\b(?:i\\s+am|i'm|my\\s+job\\s+(?:is|'s))\\s+an\\s+(?:${jobsAnPattern})\\b`,
        "i",
      ).test(clean)
    );
  });

  if (missingArticleSentence) {
    articlePassed = false;
    articleQuote = missingArticleSentence;
    articleDetail =
      'Use "a" or "an" before a job noun (for example, "I\'m a teacher." or "I\'m an engineer.").';
  } else if (wrongAnBeforeVowelJob) {
    articlePassed = false;
    articleQuote = wrongAnBeforeVowelJob;
    articleDetail =
      'Use "an" (not "a") before vowel-sound jobs such as "artist" or "engineer".';
  } else if (wrongABeforeConsonantJob) {
    articlePassed = false;
    articleQuote = wrongABeforeConsonantJob;
    articleDetail =
      'Use "a" (not "an") before consonant-sound jobs such as "teacher" or "chef".';
  } else if (validArticleSentence) {
    articlePassed = true;
    articleQuote = validArticleSentence;
    articleDetail = 'Good use of "a" or "an" before your job.';
  }

  const articleJobCheck: WritingCheckResult = {
    id: "articleJob",
    label: "Job article (a / an)",
    passed: articlePassed,
    quote: articleQuote,
    detail: articleDetail,
  };

  // 7. Capital letters (sentence start, I, names, cities, countries, nationalities)
  const capIssues: { quote: string; message: string }[] = [];
  const seenCapMessages = new Set<string>();
  const addCapIssue = (quote: string, message: string) => {
    if (seenCapMessages.has(message)) return;
    seenCapMessages.add(message);
    capIssues.push({ quote, message });
  };

  // 7a. Sentence start
  for (const sentence of sentences) {
    const trimmed = sentence.replace(/^["'“‘(\[]*/, "");
    if (/^[a-z]/.test(trimmed)) {
      const iStart = trimmed.match(/^(i(?:['’](?:m|d|ve|ll))?)(?=[\s.,!?;:)\]}"'”’]|$)/);
      if (iStart) {
        addCapIssue(iStart[1], 'Always use a capital "I" at the start of a sentence and for the pronoun I.');
      } else {
        addCapIssue(sentence, `Start "${trimmed.slice(0, 32)}" with a capital letter.`);
      }
    }
  }

  // 7b. Standalone lowercase pronoun "i" / "i'm"
  const lowercaseIRe = /(?:^|[\s([{"'“‘])(i(?:['’](?:m|d|ve|ll))?)(?=[\s.,!?;:)\]}"'”’]|$)/g;
  let iMatch: RegExpExecArray | null;
  while ((iMatch = lowercaseIRe.exec(draft)) !== null) {
    const token = iMatch[1];
    if (!seenCapMessages.has('Always use a capital "I" at the start of a sentence and for the pronoun I.')) {
      addCapIssue(token, 'Always use a capital "I" for the pronoun I (and "I\'m").');
    }
  }

  // 7c. Lecture countries, nationalities, and cities
  for (const canonical of [...LECTURE_COUNTRIES, ...LECTURE_NATIONALITIES, ...LECTURE_CITIES]) {
    const wordRe = new RegExp(`\\b(${canonical})\\b`, "gi");
    let wordMatch: RegExpExecArray | null;
    while ((wordMatch = wordRe.exec(draft)) !== null) {
      const found = wordMatch[1];
      if (found[0] !== canonical[0]) {
        addCapIssue(found, `Capitalize "${canonical}" (you wrote "${found}").`);
      }
    }
  }

  // 7d. Lowercase names after "My name is" / "I'm" / "I am" and places after "from" / "live in"
  for (const sentence of sentences) {
    const normalized = normalizeApostrophes(sentence);
    const nameIntro = normalized.match(
      /\b(?:my\s+name\s+(?:is|'s))\s+([a-zA-Z]+(?:\s+[a-zA-Z]+)?)/i,
    );
    if (nameIntro) {
      for (const word of nameIntro[1].split(/\s+/)) {
        const lower = word.toLowerCase();
        if (!NON_NAME_WORDS.has(lower) && /^[a-z]/.test(word)) {
          addCapIssue(
            nameIntro[0],
            `Capitalize names: write "${capitalizeWord(word)}" instead of "${word}".`,
          );
        }
      }
    }

    const iAmName = normalized.match(/\b(?:i\s+am|i'm)\s+([a-zA-Z]+)(?:\s+([a-zA-Z]+))?/i);
    if (iAmName) {
      const candidates = [iAmName[1], iAmName[2]].filter(Boolean) as string[];
      if (!NON_NAME_WORDS.has(candidates[0].toLowerCase())) {
        for (const word of candidates) {
          if (!NON_NAME_WORDS.has(word.toLowerCase()) && /^[a-z]/.test(word)) {
            addCapIssue(
              iAmName[0],
              `Capitalize names: write "${capitalizeWord(word)}" instead of "${word}".`,
            );
          }
        }
      }
    }

    const placeIntro = normalized.match(/\b(?:i'm\s+from|i\s+am\s+from|live\s+in)\s+([a-zA-Z]+)/i);
    if (placeIntro) {
      const word = placeIntro[1];
      if (!["a", "an", "the", "my"].includes(word.toLowerCase()) && /^[a-z]/.test(word)) {
        addCapIssue(
          placeIntro[0],
          `Capitalize places: write "${capitalizeWord(word)}" instead of "${word}".`,
        );
      }
    }
  }

  const capitalsPassed = capIssues.length === 0;
  const capitalsCheck: WritingCheckResult = {
    id: "capitals",
    label: "Capital letters",
    passed: capitalsPassed,
    quote: capitalsPassed
      ? fallbackQuote
      : capIssues
          .slice(0, 2)
          .map((item) => item.quote)
          .join(" / "),
    detail: capitalsPassed
      ? 'Sentence starts, "I", names, cities, countries, and nationalities use capital letters.'
      : capIssues
          .slice(0, 3)
          .map((item) => item.message)
          .join(" "),
  };

  // 8. Sentence-final punctuation (. ? !)
  const unpunctuatedLine = lines.find((line) => !/[.!?]["'”’)\]]*$/.test(line));
  const endsWithPunctuation = /[.!?]["'”’)\]]*$/.test(draft.trim());
  const punctuationPassed = !unpunctuatedLine && endsWithPunctuation;
  const punctuationCheck: WritingCheckResult = {
    id: "punctuation",
    label: "Ending punctuation (. ? !)",
    passed: punctuationPassed,
    quote: punctuationPassed
      ? sentences[sentences.length - 1] ?? fallbackQuote
      : unpunctuatedLine ?? sentences[sentences.length - 1] ?? fallbackQuote,
    detail: punctuationPassed
      ? 'Every sentence ends with ".", "?", or "!".'
      : 'End every sentence with a period ("."), question mark ("?"), or exclamation mark ("!").',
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

  // At most 2 actionable corrections
  const rawCorrections: string[] = [];
  if (!capitalsCheck.passed) {
    rawCorrections.push(`Fix capital letters in "${capitalsCheck.quote}": ${capitalsCheck.detail}`);
  }
  if (!punctuationCheck.passed) {
    rawCorrections.push(
      `Add ".", "?", or "!" at the end of "${punctuationCheck.quote.slice(0, 50)}".`,
    );
  }
  if (!articleJobCheck.passed) {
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
    rawCorrections.push(`Add ${missingFacts.join(", ")} in full sentences.`);
  }

  const corrections = rawCorrections.slice(0, 2);
  const passedCount = checks.filter((c) => c.passed).length;
  const summary =
    corrections.length === 0
      ? "All demo checks passed. Your profile covers the 5 steps with capital letters and ending punctuation."
      : `${passedCount} of ${checks.length} demo checks passed. Fix the top ${corrections.length === 1 ? "note" : "two notes"} and revise once.`;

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
