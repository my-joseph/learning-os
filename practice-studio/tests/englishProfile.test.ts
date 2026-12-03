import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { WritingResults } from "../src/app/english/a1/profile/[set]/WritingResults";
import { GET, POST } from "../src/app/api/english-profile/route";
import EnglishProfilePage from "../src/app/english/a1/profile/[set]/page";
import { compareProfileDrafts } from "../src/lib/englishProfile/diff";
import {
  evaluateProfileReading,
  evaluateProfileWriting,
  getPublicProfileSet,
  PROFILE_SETS_SERVER,
} from "../src/lib/englishProfile/serverBank";

function post(input: unknown) {
  return POST(
    new Request("http://localhost/api/english-profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }),
  );
}

test("content invariants: two original A1 profiles, 4 distinct MC items with varied keys and traps", () => {
  const guided = PROFILE_SETS_SERVER.guided;
  const transfer = PROFILE_SETS_SERVER.transfer;

  assert.notEqual(guided.passage, transfer.passage);
  assert.notEqual(guided.evidenceItem.acceptedSentence, transfer.evidenceItem.acceptedSentence);

  for (const name of ["Lucas", "Aiko", "Reyes", "Mori", "Ana Silva"]) {
    assert.equal(guided.passage.includes(name), false, `guided must not reuse Lecture name ${name}`);
    assert.equal(transfer.passage.includes(name), false, `transfer must not reuse Lecture name ${name}`);
  }

  // Cross-set uniqueness: no MC option reused between guided and transfer
  const guidedOptions = new Set(guided.questions.flatMap((q) => q.options.map((o) => o.trim().toLowerCase())));
  const transferOptions = new Set(transfer.questions.flatMap((q) => q.options.map((o) => o.trim().toLowerCase())));
  for (const opt of transferOptions) {
    assert.equal(
      guidedOptions.has(opt),
      false,
      `transfer must not reuse guided option "${opt}"`,
    );
  }
  assert.equal(transferOptions.has("cooking and drawing fruit"), false);

  const cities = new Set(["puebla", "monterrey", "mexico city", "chengdu", "santiago", "osaka", "bangkok"]);
  const countries = new Set(["chile", "japan", "thailand", "brazil", "mexico", "china"]);
  const jobs = new Set(["teacher", "nurse", "doctor", "student", "artist", "engineer", "chef", "driver"]);

  const toWordBigrams = (text: string) => {
    const tokens = text
      .toLowerCase()
      .replace(/[’‘]/g, "'")
      .replace(/[^a-z0-9'\s]/g, " ")
      .split(/\s+/)
      .filter(Boolean);
    const bigrams: string[] = [];
    for (let i = 0; i < tokens.length - 1; i += 1) {
      bigrams.push(`${tokens[i]} ${tokens[i + 1]}`);
    }
    return { tokens, bigrams };
  };

  const passageBigrams = new Set(
    guided.passage
      .split(/[.!?]+/)
      .flatMap((sentence) => toWordBigrams(sentence).bigrams),
  );
  const evidenceWords = toWordBigrams(guided.evidenceItem.acceptedSentence);

  for (const [setKey, bank] of Object.entries(PROFILE_SETS_SERVER)) {
    assert.equal(bank.questions.length, 4, `${setKey} must have 4 MC items`);
    assert.deepEqual(
      bank.questions.map((q) => q.fact),
      ["name", "place", "job", "like"],
    );

    const keys = bank.questions.map((q) => q.key);
    assert.ok(new Set(keys).size > 1, `${setKey} MC keys must not all be the same letter/index`);

    for (const q of bank.questions) {
      assert.equal(q.options.length, 3, `${q.id} must have 3 options`);
      assert.equal(new Set(q.options.map((o) => o.trim().toLowerCase())).size, 3, `${q.id} options must be distinct`);
      assert.ok(Number.isInteger(q.key) && q.key >= 0 && q.key <= 2, `${q.id} key must be 0..2`);

      // Category-matched distractors at the same granularity as the key
      if (q.fact === "name") {
        for (const opt of q.options) {
          const lower = opt.toLowerCase();
          assert.equal(cities.has(lower) || countries.has(lower) || jobs.has(lower), false, `${setKey} ${q.id} option "${opt}" is not a person name`);
          assert.equal(opt.trim().split(/\s+/).length, 2, `${setKey} ${q.id} name option "${opt}" must be a person name`);
        }
      } else if (q.fact === "place") {
        const keyLower = q.options[q.key].toLowerCase();
        const group = cities.has(keyLower) ? cities : countries;
        assert.ok(group.has(keyLower), `${setKey} ${q.id} key "${q.options[q.key]}" must be classified as city or country`);
        for (const opt of q.options) {
          assert.equal(group.has(opt.toLowerCase()), true, `${setKey} ${q.id} distractor "${opt}" must match place granularity`);
        }
      } else if (q.fact === "job") {
        for (const opt of q.options) {
          assert.match(opt, /^(?:A|An)\s+(?:teacher|nurse|doctor|student|artist|engineer|chef|driver)$/);
        }
      } else if (q.fact === "like") {
        for (const opt of q.options) {
          assert.ok(opt.trim().split(/\s+/).length >= 3, `${setKey} ${q.id} option "${opt}" must be an activity phrase`);
        }
      }

      const wrongIndices = [0, 1, 2].filter((idx) => idx !== q.key);
      assert.deepEqual(
        Object.keys(q.traps).map(Number).sort((a, b) => a - b),
        wrongIndices,
        `${q.id} must carry a trap note for each wrong option only`,
      );
      const answerText = q.options[q.key].toLowerCase();
      for (const idx of wrongIndices) {
        const trap = q.traps[idx];
        assert.ok(trap && trap.trim().length > 10, `${q.id} trap ${idx} must be informative`);
        assert.equal(
          trap.toLowerCase().includes(answerText),
          false,
          `${q.id} trap ${idx} must never reveal the key`,
        );
      }
      if (setKey === "guided") {
        assert.ok(q.hint && q.hint.trim().length > 0, `${q.id} in guided must have a hint`);
        const hintLower = q.hint.toLowerCase().replace(/[’‘]/g, "'");
        assert.equal(hintLower.includes(answerText), false, `${q.id} hint must not reveal the key`);
        const keyTokens = toWordBigrams(q.options[q.key]).tokens.filter((t) => t.length > 2);
        for (const token of keyTokens) {
          assert.equal(
            new RegExp(`\\b${token}\\b`, "i").test(hintLower),
            false,
            `${q.id} hint must not contain key word "${token}"`,
          );
        }
        for (const bigram of passageBigrams) {
          assert.equal(
            hintLower.includes(bigram),
            false,
            `${q.id} hint must not quote passage phrase "${bigram}"`,
          );
        }
        for (const bigram of evidenceWords.bigrams) {
          assert.equal(
            hintLower.includes(bigram),
            false,
            `${q.id} hint must not contain evidence phrase "${bigram}"`,
          );
        }
      } else {
        assert.equal(q.hint, undefined, `${q.id} in transfer must not have a hint`);
      }
    }

    if (setKey === "guided") {
      const evidenceHint = bank.evidenceItem.hint ?? "";
      assert.ok(evidenceHint.trim().length > 0, "guided evidenceItem must have a hint");
      const evidenceHintLower = evidenceHint.toLowerCase().replace(/[’‘]/g, "'");
      assert.equal(
        evidenceHintLower.includes(bank.evidenceItem.acceptedSentence.toLowerCase().replace(/[.!?]+$/, "")),
        false,
        "guided evidence hint must not leak the accepted sentence",
      );
      for (const bigram of [...passageBigrams, ...evidenceWords.bigrams]) {
        assert.equal(
          evidenceHintLower.includes(bigram),
          false,
          `guided evidence hint must not contain phrase "${bigram}"`,
        );
      }
      for (const token of evidenceWords.tokens.filter((t) => t.length > 2)) {
        assert.equal(
          new RegExp(`\\b${token}\\b`, "i").test(evidenceHintLower),
          false,
          `guided evidence hint must not contain evidence word "${token}"`,
        );
      }
    } else {
      assert.equal(bank.evidenceItem.hint, undefined, "transfer evidenceItem must not have a hint");
    }
  }
});

test("zero-leak: public payload, GET API, client component, and rendered page omit keys, traps, and accepted sentences", async () => {
  for (const setKey of ["guided", "transfer"] as const) {
    const publicSet = getPublicProfileSet(setKey);
    const serverSet = PROFILE_SETS_SERVER[setKey];
    const serialized = JSON.stringify(publicSet);

    assert.doesNotMatch(serialized, /"key":|"traps":|"acceptedSentence":/);
    for (const q of serverSet.questions) {
      for (const trap of Object.values(q.traps)) {
        assert.equal(serialized.includes(trap), false, "public payload must not include trap notes");
      }
    }
    assert.equal(
      serialized.includes(`"acceptedSentence":"${serverSet.evidenceItem.acceptedSentence}"`),
      false,
    );

    const getRes = await GET(new Request(`http://localhost/api/english-profile?set=${setKey}`));
    assert.equal(getRes.status, 200);
    assert.equal(getRes.headers.get("Cache-Control"), "no-store");
    const getText = await getRes.text();
    assert.doesNotMatch(getText, /"key":|"traps":|"acceptedSentence":/);
    for (const q of serverSet.questions) {
      for (const trap of Object.values(q.traps)) {
        assert.equal(getText.includes(trap), false, "GET API must not leak trap notes");
      }
    }

    const pageHtml = renderToStaticMarkup(EnglishProfilePage({ params: { set: setKey } }));
    assert.doesNotMatch(pageHtml, /"key":|"traps":|"acceptedSentence":/);
    for (const q of serverSet.questions) {
      for (const trap of Object.values(q.traps)) {
        assert.equal(pageHtml.includes(trap), false, "SSR page must not leak trap notes");
      }
    }
    if (setKey === "transfer") {
      assert.doesNotMatch(pageHtml, /Show hint|Hide hint/i, "transfer page must not render hint controls");
    } else {
      assert.match(pageHtml, /Show hint/i, "guided page must render hint controls");
    }
  }

  const getAllRes = await GET(new Request("http://localhost/api/english-profile"));
  assert.equal(getAllRes.status, 200);
  const getAllText = await getAllRes.text();
  assert.doesNotMatch(getAllText, /"key":|"traps":|"acceptedSentence":/);

  const clientSrc = readFileSync("src/app/english/a1/profile/[set]/ProfilePractice.tsx", "utf8");
  assert.doesNotMatch(clientSrc, /serverBank/, "client component must never import serverBank");
});

test("unknown route set invokes notFound()", () => {
  assert.throws(
    () => EnglishProfilePage({ params: { set: "advanced" } }),
    (err: unknown) => {
      const digest = (err as { digest?: string } | null)?.digest;
      return typeof digest === "string" && digest.includes("NEXT_NOT_FOUND");
    },
  );
});

test("reading evaluation grades MC, trap notes, and case/space/punctuation-tolerant evidence", async () => {
  for (const setKey of ["guided", "transfer"] as const) {
    const serverSet = PROFILE_SETS_SERVER[setKey];
    const correctKeys = serverSet.questions.map((q) => q.key);
    const exactSentence = serverSet.evidenceItem.acceptedSentence;
    const noisyEvidence = `  ${exactSentence.toLowerCase().replace(/[.!?]+$/, "").replace(/\s+/g, "   ")}  `;

    const passRes = await post({
      set: setKey,
      skill: "reading",
      answers: correctKeys,
      evidence: noisyEvidence,
    });
    assert.equal(passRes.status, 200);
    const passData = await passRes.json();
    assert.equal(passData.reading.score, 5);
    assert.equal(passData.reading.total, 5);
    assert.equal(passData.reading.evidence.correct, true);

    const wrongKeys = serverSet.questions.map((q) => (q.key + 1) % 3);
    const failRes = await post({
      set: setKey,
      skill: "reading",
      answers: wrongKeys,
      evidence: exactSentence.split(" ").slice(0, 2).join(" "),
    });
    assert.equal(failRes.status, 200);
    const failData = await failRes.json();
    assert.equal(failData.reading.score, 0);
    assert.equal(failData.reading.evidence.correct, false);
    serverSet.questions.forEach((q, i) => {
      assert.equal(failData.reading.items[i].correct, false);
      assert.equal(failData.reading.items[i].message, q.traps[wrongKeys[i]]);
    });
  }
});

test("writing evaluation: valid 5-sentence profile passes all deterministic checks", async () => {
  const validProfile = [
    "My name is Somchai Dee.",
    "I'm from Thailand, and I live in Bangkok.",
    "I'm an engineer.",
    "I like painting pictures and reading.",
    "Nice to meet you!",
  ].join(" ");

  const res = await post({ set: "guided", skill: "writing", draft: validProfile });
  assert.equal(res.status, 200);
  const data = await res.json();
  const w = data.writing;
  assert.equal(w.label, "demo checks");
  assert.equal(w.sentenceCount, 5);
  assert.equal(w.contentScore, 4);
  assert.deepEqual(w.contentBreakdown, { name: true, place: true, job: true, like: true });
  assert.ok(w.corrections.length <= 2);
  assert.equal(w.corrections.length, 0);
  for (const check of w.checks) {
    assert.equal(check.passed, true, `expected ${check.id} to pass: ${check.detail}`);
    assert.ok(check.quote.length > 0, `expected ${check.id} to quote learner words`);
  }
});

test("writing evaluation: 'i'm from brazil' flags capital I, Brazil, and period", async () => {
  const res = await post({ set: "guided", skill: "writing", draft: "i'm from brazil" });
  assert.equal(res.status, 200);
  const { writing } = await res.json();
  const capitals = writing.checks.find((c: { id: string }) => c.id === "capitals");
  const punctuation = writing.checks.find((c: { id: string }) => c.id === "punctuation");
  assert.equal(capitals.passed, false);
  assert.match(capitals.detail, /\bI\b/);
  assert.match(capitals.detail, /Brazil/);
  assert.match(capitals.quote, /i'm/i);
  assert.match(capitals.quote, /brazil/i);
  assert.equal(punctuation.passed, false);
  assert.match(punctuation.detail, /\.|\?|!/);
  assert.ok(writing.corrections.length <= 2);

  // Additional Lecture §6 capitalization cases (names, nationalities, cities)
  const nameRes = await post({ set: "guided", skill: "writing", draft: "my name is ana silva." });
  assert.equal(nameRes.status, 200);
  const nameCaps = (await nameRes.json()).writing.checks.find((c: { id: string }) => c.id === "capitals");
  assert.equal(nameCaps.passed, false);
  assert.match(nameCaps.detail, /Ana/);

  const thaiRes = await post({ set: "guided", skill: "writing", draft: "I'm thai I live in bangkok" });
  assert.equal(thaiRes.status, 200);
  const thaiData = await thaiRes.json();
  const thaiCaps = thaiData.writing.checks.find((c: { id: string }) => c.id === "capitals");
  const thaiPunct = thaiData.writing.checks.find((c: { id: string }) => c.id === "punctuation");
  assert.equal(thaiCaps.passed, false);
  assert.match(thaiCaps.detail, /Thai/);
  assert.match(thaiCaps.detail, /Bangkok/);
  assert.equal(thaiPunct.passed, false);
});

test("writing evaluation: 'I'm teacher.' flags a/an and 'I'm an engineer.' passes articleJob", async () => {
  const missingArticleRes = await post({ set: "transfer", skill: "writing", draft: "I'm teacher." });
  assert.equal(missingArticleRes.status, 200);
  const missingData = await missingArticleRes.json();
  const missingCheck = missingData.writing.checks.find((c: { id: string }) => c.id === "articleJob");
  assert.equal(missingCheck.passed, false);
  assert.match(missingCheck.detail, /\ba\b|\ban\b/i);
  assert.match(missingCheck.quote, /I'm teacher\./);

  const validArticleRes = await post({ set: "transfer", skill: "writing", draft: "I'm an engineer." });
  assert.equal(validArticleRes.status, 200);
  const validData = await validArticleRes.json();
  const validCheck = validData.writing.checks.find((c: { id: string }) => c.id === "articleJob");
  assert.equal(validCheck.passed, true);
  assert.match(validCheck.quote, /I'm an engineer\./);
});

test("writing evaluation: keyword list gets 0 content points", async () => {
  const res = await post({
    set: "guided",
    skill: "writing",
    draft: "name Tom Thailand teacher football",
  });
  assert.equal(res.status, 200);
  const { writing } = await res.json();
  assert.equal(writing.contentScore, 0);
  assert.deepEqual(writing.contentBreakdown, {
    name: false,
    place: false,
    job: false,
    like: false,
  });
});

test("writing evaluation: allow-list rejects non-job phrases ('I'm a happy person') and nonsense likes ('I like xyz')", async () => {
  const draft = [
    "My name is Maya.",
    "I'm from Brazil.",
    "I'm a happy person.",
    "I like xyz.",
    "Nice to meet you!",
  ].join(" ");
  const res = await post({ set: "guided", skill: "writing", draft });
  assert.equal(res.status, 200);
  const { writing } = await res.json();

  assert.equal(writing.contentBreakdown.name, true);
  assert.equal(writing.contentBreakdown.place, true);
  assert.equal(writing.contentBreakdown.job, false);
  assert.equal(writing.contentBreakdown.like, false);
  assert.equal(writing.contentScore, 2);

  const jobCheck = writing.checks.find((c: { id: string }) => c.id === "contentJob");
  const articleCheck = writing.checks.find((c: { id: string }) => c.id === "articleJob");
  const likeCheck = writing.checks.find((c: { id: string }) => c.id === "contentLike");
  assert.equal(jobCheck.passed, false);
  assert.match(jobCheck.quote, /I'm a happy person\./);
  assert.equal(articleCheck.passed, false);
  assert.match(articleCheck.quote, /I'm a happy person\./);
  assert.equal(likeCheck.passed, false);
  assert.match(likeCheck.quote, /I like xyz\./);

  const nonsenseVerb = evaluateProfileWriting("My name is Maya. I'm from Japan. I'm a chef. I paint xyz. Nice to meet you!");
  assert.equal(nonsenseVerb.contentBreakdown.job, true);
  assert.equal(nonsenseVerb.contentBreakdown.like, false);

  const lectureLike = evaluateProfileWriting("My name is Maya. I'm from Chile. I'm a nurse. I take photos of cats and flowers. Nice to meet you!");
  assert.equal(lectureLike.contentScore, 4);
  assert.equal(lectureLike.checks.every((c) => c.passed), true);
});

test("writing evaluation: 2001+ characters returns 400", async () => {
  const tooLong = `${"I am Maya. ".repeat(200)}x`;
  assert.ok(tooLong.length >= 2001);
  const res = await post({ set: "guided", skill: "writing", draft: tooLong });
  assert.equal(res.status, 400);
  const data = await res.json();
  assert.match(data.error, /2,000|2000/);

  const boundary = "a".repeat(2001);
  const res2 = await post({ set: "transfer", skill: "writing", draft: boundary });
  assert.equal(res2.status, 400);
});

test("revision comparison summarizes fixed checks and changed lines", () => {
  const firstDraft = "i'm maya. i'm from brazil\nI'm teacher.\nI like art.\nNice to meet you!";
  const revisedDraft = "I'm Maya. I'm from Brazil.\nI'm a teacher.\nI like art.\nNice to meet you!";
  const firstResult = evaluateProfileWriting(firstDraft);
  const revisedResult = evaluateProfileWriting(revisedDraft);
  const comparison = compareProfileDrafts(firstDraft, firstResult, revisedDraft, revisedResult);

  assert.equal(comparison.checkChanges.find((c) => c.id === "capitals")?.status, "fixed");
  assert.equal(comparison.checkChanges.find((c) => c.id === "articleJob")?.status, "fixed");
  assert.ok(comparison.addedLines.some((line) => line.includes("Brazil.")));
  assert.ok(comparison.removedLines.some((line) => line.includes("brazil")));
});

test("adversarial payloads return 400 and never crash", async () => {
  const malformed = await POST(
    new Request("http://localhost/api/english-profile", { method: "POST", body: "{" }),
  );
  assert.equal(malformed.status, 400);

  const validReading = {
    set: "guided",
    skill: "reading",
    answers: [0, 1, 2, 1],
    evidence: "I'm a chef.",
  };
  const validWriting = {
    set: "guided",
    skill: "writing",
    draft: "I am Maya.",
  };

  const cases: unknown[] = [
    null,
    [],
    "text",
    {},
    { set: "unknown", skill: "reading", answers: [0, 1, 2, 1], evidence: "I'm a chef." },
    { set: "guided", skill: "speaking", draft: "Hello." },
    // Wrong answer counts
    { ...validReading, answers: [0, 1, 2] },
    { ...validReading, answers: [0, 1, 2, 1, 0] },
    { ...validReading, answers: [] },
    { ...validReading, answers: "0,1,2,1" },
    // Out-of-range indices
    { ...validReading, answers: [-1, 1, 2, 1] },
    { ...validReading, answers: [0, 3, 2, 1] },
    { ...validReading, answers: [0, 1.5, 2, 1] },
    { ...validReading, answers: [0, "1", 2, 1] },
    // Empty strings
    { ...validReading, evidence: "" },
    { ...validReading, evidence: "   " },
    { ...validReading, evidence: "..." },
    { ...validWriting, draft: "" },
    { ...validWriting, draft: "   \n  " },
    { ...validWriting, draft: "!!!" },
    // Extra fields
    { ...validReading, extra: true },
    { ...validWriting, admin: "bypass" },
    { ...validWriting, previousDraft: "I'm Maya." },
  ];

  for (const payload of cases) {
    const res = await post(payload);
    assert.equal(res.status, 400, `Expected 400 for payload ${JSON.stringify(payload)}`);
    assert.equal(res.headers.get("Cache-Control"), "no-store");
    const data = await res.json();
    assert.deepEqual(Object.keys(data), ["error"]);
    assert.equal(typeof data.error, "string");
  }

  const badGet = await GET(new Request("http://localhost/api/english-profile?set=other"));
  assert.equal(badGet.status, 400);
});

// ---------------------------------------------------------------------------
// Revision 2: trap sentence numbers, A1 language, form parity, writing-check probes
// ---------------------------------------------------------------------------

function sentencesOf(passage: string): string[] {
  return passage
    .split(/(?<=[.!?])\s+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function writingFor(draft: string) {
  return evaluateProfileWriting(draft);
}

function checkOf(draft: string, id: string) {
  const check = writingFor(draft).checks.find((c) => c.id === id);
  assert.ok(check, `missing check ${id}`);
  return check;
}

test("trap notes count sentences from the start of the passage and point at the fact's sentence", () => {
  const stem = (word: string) => word.replace(/(es|s)$/, "");
  for (const [setKey, bank] of Object.entries(PROFILE_SETS_SERVER)) {
    const sentences = sentencesOf(bank.passage);
    assert.equal(sentences[0], "Hi!", `${setKey} sentence 1 is the greeting`);
    for (const q of bank.questions) {
      const keyText = q.options[q.key];
      const factSentenceIndexes = sentences
        .map((sentence, i) => ({ sentence, i }))
        .filter(({ sentence }) => {
          if (q.fact === "name" || q.fact === "place") return sentence.includes(keyText);
          if (q.fact === "job") {
            return sentence.toLowerCase().includes(keyText.toLowerCase().replace(/^an?\s+/, ""));
          }
          const keyStems = keyText
            .toLowerCase()
            .replace(/[^a-z\s]/g, "")
            .split(/\s+/)
            .filter((w) => w.length >= 4)
            .map(stem);
          const sentenceStems = sentence
            .toLowerCase()
            .replace(/[^a-z\s]/g, "")
            .split(/\s+/)
            .map(stem);
          return keyStems.filter((w) => sentenceStems.includes(w)).length >= 3;
        })
        .map(({ i }) => i + 1);
      assert.equal(factSentenceIndexes.length, 1, `${setKey} ${q.id} fact must be in exactly one sentence`);
      for (const [idx, trap] of Object.entries(q.traps)) {
        const ordinals = [...trap.matchAll(/sentence (\d+)/g)].map((m) => Number(m[1]));
        assert.equal(ordinals.length, 1, `${setKey} ${q.id} trap ${idx} must name one sentence number`);
        assert.equal(
          ordinals[0],
          factSentenceIndexes[0],
          `${setKey} ${q.id} trap ${idx} must point at sentence ${factSentenceIndexes[0]}`,
        );
        assert.doesNotMatch(trap, /\b(first|second|third|fourth|fifth)\b/i, "no spelled-out ordinals");
      }
    }
  }
});

test("A1 language: no words above A1 in learner-facing text, no 'does' question form", () => {
  const banned =
    /\b(fictional|actionable|regress(?:ed)?|stated?|vowel|consonant|themselves|introduces?|independent|carefully|exact(?:ly)?|complete|deterministic)\b|\bdoes\b|\bdo you\b/i;
  const strings: string[] = [];
  for (const setKey of ["guided", "transfer"] as const) {
    const pub = getPublicProfileSet(setKey);
    strings.push(
      pub.title,
      pub.guidance,
      pub.passage,
      pub.writing.prompt,
      ...pub.writing.checklist,
      pub.writing.hint ?? "",
      pub.evidenceItem.prompt,
      pub.evidenceItem.placeholder,
      pub.evidenceItem.hint ?? "",
    );
    for (const q of pub.questions) strings.push(q.prompt, ...q.options, q.hint ?? "");
    for (const q of PROFILE_SETS_SERVER[setKey].questions) strings.push(...Object.values(q.traps));
  }
  const drafts = [
    "i'm from brazil",
    "I'm teacher.",
    "name Tom Thailand teacher football",
    "I'm a happy person. I like xyz. I live in xyz.",
    "My name is Maya. I'm from Brazil. I'm an artist. I like art. Nice to meet you!",
    "Hi! I'm friendly. I'm 25.",
    "I'm a art student. my name is ana silva",
  ];
  for (const draft of drafts) {
    const w = writingFor(draft);
    strings.push(w.summary, ...w.corrections, ...w.checks.flatMap((c) => [c.label, c.detail]));
  }
  strings.push(
    evaluateProfileReading("guided", [0, 0, 0, 0], "x").evidence.message,
    evaluateProfileReading("guided", [1, 0, 2, 1], "I live in Puebla.").evidence.message,
  );
  for (const text of strings) assert.doesNotMatch(text, banned, `above-A1 wording in: ${text}`);

  const uiSources = [
    "src/app/english/a1/profile/[set]/ProfilePractice.tsx",
    "src/app/english/a1/profile/[set]/page.tsx",
  ].map((file) => readFileSync(file, "utf8"));
  for (const src of uiSources) {
    assert.doesNotMatch(src, /Regressed|Actionable|fictional|Independent transfer|Guided practice/);
  }

  // The passages use only Lecture-level forms: be, from, live in, I + verb.
  for (const bank of Object.values(PROFILE_SETS_SERVER)) {
    for (const sentence of sentencesOf(bank.passage).slice(1, -1)) {
      assert.match(sentence, /^(My name is|I'm|I live in|I [a-z]+ )/, `unexpected form: ${sentence}`);
    }
  }
});

test("hints never name the answer sentence (no sentence numbers or ordinals)", () => {
  const guided = PROFILE_SETS_SERVER.guided;
  const hints = [...guided.questions.map((q) => q.hint ?? ""), guided.evidenceItem.hint ?? ""];
  assert.equal(hints.every((h) => h.length > 0), true);
  for (const hint of hints) {
    assert.doesNotMatch(hint, /\d|\b(first|second|third|fourth|fifth|sixth|seventh|last)\b\s+(sentence|line)/i);
    assert.doesNotMatch(hint, /\bsentence\s+\w*\d/i);
  }
});

test("form parity: guided and transfer passages, items, and evidence item measure the same things", () => {
  const { guided, transfer } = PROFILE_SETS_SERVER;
  const g = sentencesOf(guided.passage);
  const t = sentencesOf(transfer.passage);
  const words = (text: string) => text.split(/\s+/).filter(Boolean).length;

  assert.equal(g.length, t.length, "same number of sentences");
  assert.ok(Math.abs(words(guided.passage) - words(transfer.passage)) <= 2, "passages have similar length");
  g.forEach((sentence, i) => {
    assert.ok(Math.abs(words(sentence) - words(t[i])) <= 2, `sentence ${i + 1} has similar length`);
  });

  assert.deepEqual(
    guided.questions.map((q) => q.fact),
    transfer.questions.map((q) => q.fact),
  );
  // Same prompt shape (apart from he/she and his/her) for each item
  const shape = (prompt: string) => prompt.replace(/\b(he|she)\b/g, "X").replace(/\b(his|her)\b/g, "Y");
  guided.questions.forEach((q, i) => {
    assert.equal(shape(q.prompt), shape(transfer.questions[i].prompt), `${q.id} prompt shape matches`);
  });

  // E1 asks for the same fact in both sets, in the same sentence slot, with the same length
  assert.equal(
    shape(guided.evidenceItem.prompt),
    shape(transfer.evidenceItem.prompt),
    "E1 prompt shape matches",
  );
  const e1Index = (set: typeof guided) =>
    sentencesOf(set.passage).indexOf(set.evidenceItem.acceptedSentence);
  assert.ok(e1Index(guided) > 0);
  assert.equal(e1Index(guided), e1Index(transfer), "E1 sentence slot matches");
  assert.equal(
    words(guided.evidenceItem.acceptedSentence),
    words(transfer.evidenceItem.acceptedSentence),
  );
  assert.equal(
    (guided.evidenceItem.hint ?? "").length > 0 && transfer.evidenceItem.hint === undefined,
    true,
  );

  // E1 never repeats an MC item: its sentence holds none of the MC answers
  // and its sentence is not the sentence any trap note points at.
  for (const bank of [guided, transfer]) {
    const sentences = sentencesOf(bank.passage);
    const mcSentenceNumbers = new Set<number>();
    for (const q of bank.questions) {
      for (const trap of Object.values(q.traps)) {
        mcSentenceNumbers.add(Number(/sentence (\d+)/.exec(trap)?.[1]));
      }
      const keyText = q.options[q.key];
      if (q.fact === "name" || q.fact === "place") {
        assert.equal(bank.evidenceItem.acceptedSentence.includes(keyText), false, `E1 repeats ${q.id}`);
      }
    }
    const e1Number = sentences.indexOf(bank.evidenceItem.acceptedSentence) + 1;
    assert.equal(mcSentenceNumbers.has(e1Number), false, "E1 sentence is not an MC item's sentence");
    assert.ok(/city/.test(bank.evidenceItem.prompt), "E1 asks for the city sentence");
  }

  // Q2 asks the same thing in both sets (be + from + country), with no stem trap
  for (const bank of [guided, transfer]) {
    assert.match(bank.questions[1].prompt, /^2\. Where is (he|she) from\?$/);
  }
  // Keys differ in position across sets
  assert.notDeepEqual(
    guided.questions.map((q) => q.key),
    transfer.questions.map((q) => q.key),
  );
});

test("E1 evidence check accepts the exact sentence only (tolerant to case, spaces, final punctuation)", async () => {
  for (const setKey of ["guided", "transfer"] as const) {
    const bank = PROFILE_SETS_SERVER[setKey];
    const keys = bank.questions.map((q) => q.key);
    const accepted = bank.evidenceItem.acceptedSentence;
    for (const evidence of [accepted, accepted.toUpperCase(), accepted.replace(/\.$/, ""), `  ${accepted}  `]) {
      const res = await post({ set: setKey, skill: "reading", answers: keys, evidence });
      assert.equal((await res.json()).reading.evidence.correct, true, evidence);
    }
    // A sentence that answers a different item is not accepted
    const job = bank.passage.split(/(?<=[.!?])\s+/)[4];
    const res = await post({ set: setKey, skill: "reading", answers: keys, evidence: job });
    assert.equal((await res.json()).reading.evidence.correct, false);
  }
});

test("writing probes: 'I'm friendly.' and 'I'm 25.' are not a name or a job and are not capital-letter errors", () => {
  const withName = [
    "Hi! My name is Maya.",
    "I'm friendly.",
    "I'm 25.",
    "I'm from Brazil.",
    "I'm a chef.",
    "I like art.",
  ].join(" ");
  const result = writingFor(withName);
  assert.equal(result.contentBreakdown.name, true);
  assert.equal(result.checks.find((c) => c.id === "capitals")?.passed, true);

  const noName = writingFor("Hi! I'm friendly. I'm 25. I'm twenty years old. I like art.");
  assert.equal(noName.contentBreakdown.name, false);
  assert.equal(noName.contentBreakdown.job, false);
  assert.equal(noName.checks.find((c) => c.id === "capitals")?.passed, true);
  assert.equal(noName.contentScore, 1); // only the like sentence

  for (const sentence of ["I'm friendly.", "I'm 25.", "I'm tired.", "I am twenty years old."]) {
    assert.equal(writingFor(sentence).contentBreakdown.name, false, sentence);
    assert.equal(writingFor(sentence).contentBreakdown.job, false, sentence);
    assert.equal(writingFor(sentence).checks.find((c) => c.id === "capitals")?.passed, true, sentence);
  }
  // A capitalized "I'm <Name>" is still a name
  assert.equal(writingFor("Hi! I'm Maya Cruz.").contentBreakdown.name, true);
  assert.equal(writingFor("I am Maya studying art.").contentBreakdown.name, true);
  assert.equal(writingFor("I am Maya studying art.").checks.find((c) => c.id === "capitals")?.passed, true);
  assert.equal(writingFor("My name is Maya too.").checks.find((c) => c.id === "capitals")?.passed, true);
  assert.equal(writingFor("Hi, my name is Ana Silva.").checks.find((c) => c.id === "capitals")?.passed, true);
  // Lowercase name after "My name is" is still flagged, and the second word only when the sentence ends
  const lower = checkOf("my name is ana silva.", "capitals");
  assert.match(lower.detail, /Ana/);
  assert.match(lower.detail, /Silva/);
  assert.doesNotMatch(checkOf("My name is ana too.", "capitals").detail, /Too/);
});

test("writing probes: place needs a Lecture place or a capitalized place name", () => {
  const place = (draft: string) => checkOf(draft, "contentPlace");
  assert.equal(place("I'm from xyz.").passed, false);
  assert.equal(place("I live in xyz.").passed, false);
  assert.match(place("I live in xyz.").detail, /capital letter/);
  assert.match(place("I'm from xyz.").quote, /I'm from xyz\./);
  assert.equal(place("I live in a house.").passed, false);
  assert.equal(place("I'm from the city.").passed, false);
  assert.equal(place("I'm from Brazil.").passed, true);
  assert.equal(place("I live in Bangkok.").passed, true);
  assert.equal(place("I'm Mexican.").passed, true);
  assert.equal(place("I'm a teacher in Santiago.").passed, true);
  // Lecture places in lowercase still count as a place; the capital-letter check reports them
  assert.equal(place("i'm from brazil").passed, true);
  assert.equal(checkOf("i'm from brazil", "capitals").passed, false);
  // Documented limit: a capitalized word the Lecture does not list is accepted as a place name
  assert.equal(place("I live in London.").passed, true);
  // A lowercase unknown place gets the "capital letter" note, not a capital-letter error from the capitals check
  assert.equal(checkOf("I live in xyz.", "capitals").passed, true);
});

test("writing probes: 'an' with a vowel-letter modifier before a job counts as a job with the right article", () => {
  for (const sentence of ["I'm an art student.", "I'm an online teacher.", "I'm an English teacher."]) {
    const result = writingFor(sentence);
    assert.equal(result.contentBreakdown.job, true, sentence);
    const article = result.checks.find((c) => c.id === "articleJob");
    assert.equal(article?.passed, true, sentence);
    assert.equal(article?.quote, sentence);
  }
  for (const sentence of ["I'm a student.", "I'm a happy teacher.", "I'm a Thai nurse.", "I'm an engineer."]) {
    assert.equal(checkOf(sentence, "articleJob").passed, true, sentence);
  }
  // Wrong or missing article is flagged with the learner's own words and the right fix
  const wrongA = checkOf("I'm a art student.", "articleJob");
  assert.equal(wrongA.passed, false);
  assert.match(wrongA.quote, /I'm a art student\./);
  assert.match(wrongA.detail, /"an art student"/);
  const wrongAn = checkOf("I'm an chef.", "articleJob");
  assert.equal(wrongAn.passed, false);
  assert.match(wrongAn.detail, /"a chef"/);
  const missing = checkOf("I'm art student.", "articleJob");
  assert.equal(missing.passed, false);
  assert.match(missing.detail, /"an art student"/);
  assert.equal(checkOf("I'm teacher.", "articleJob").passed, false);
  // Not a job: no job noun
  assert.equal(writingFor("I'm an art lover.").contentBreakdown.job, false);
  assert.equal(writingFor("I'm a very tired person.").contentBreakdown.job, false);
});

test("writing probes: 'I like <gerund> xyz' is not a like, and the unit's own activities are", () => {
  const like = (sentence: string) => writingFor(sentence).contentBreakdown.like;
  assert.equal(like("I like playing xyz."), false);
  assert.equal(like("I like xyz."), false);
  assert.equal(like("I like reading xyz books."), false);
  assert.equal(like("I paint xyz."), false);
  assert.equal(like("I play xyz."), false);
  assert.equal(like("I like."), false);
  assert.equal(like("I like it."), false);
  assert.equal(checkOf("I like playing xyz.", "contentLike").quote, "I like playing xyz.");

  assert.equal(like("I like playing football."), true);
  assert.equal(like("I like painting and reading."), true);
  assert.equal(like("I like to read books."), true);
  assert.equal(like("I like painting, reading, and singing."), true);
  assert.equal(like("My hobby is swimming."), true);
  assert.equal(like("I paint pictures of the sea."), true);
  assert.equal(like("I take photos of cats and flowers."), true);
  assert.equal(like("I paint xyz and I like art."), true);

  // Q4 false negative: first-person versions of the pilot's own Q4 activities
  for (const sentence of [
    "I walk in the park.",
    "I play guitar.",
    "I play the guitar and sing.",
    "I bake bread.",
    "I study English.",
    "I cook fish and swim.",
    "I read books and play tennis.",
    "I sing and walk in the park.",
  ]) {
    assert.equal(like(sentence), true, sentence);
  }
  // Both passages' own hobby sentences count as a like
  for (const bank of Object.values(PROFILE_SETS_SERVER)) {
    const hobby = sentencesOf(bank.passage)[5];
    assert.equal(like(hobby), true, hobby);
  }
  // Every Q4 option, written in the first person, is a like
  for (const bank of Object.values(PROFILE_SETS_SERVER)) {
    for (const option of bank.questions[3].options) {
      const verbs: Record<string, string> = {
        plays: "play",
        reads: "read",
        walks: "walk",
        sings: "sing",
        cooks: "cook",
        swims: "swim",
        makes: "make",
        draws: "draw",
        takes: "take",
      };
      const firstPerson = option
        .replace(/^(He|She) /, "I ")
        .replace(/\b[a-z]+s\b/g, (word) => verbs[word] ?? word);
      assert.equal(like(firstPerson), true, `Q4 option as first person: ${firstPerson}`);
    }
  }
});

test("writing: a complete correct profile with the new checks passes every check", () => {
  for (const draft of [
    "Hi! My name is Maya Silva. I'm from Brazil. I'm an art student. I like playing football. Nice to meet you!",
    "Hi! I'm Tom. I live in Bangkok. I'm a nurse. I walk in the park. Nice to meet you!",
    "My name is Aiko. I'm Japanese. I'm a doctor. I study English. Nice to meet you!",
  ]) {
    const result = writingFor(draft);
    for (const check of result.checks) assert.equal(check.passed, true, `${check.id}: ${check.detail} (${draft})`);
    assert.equal(result.contentScore, 4);
    assert.equal(result.corrections.length, 0);
  }
});

type CheckLike = { id: string; passed: boolean; quote: string; detail: string };
async function writingChecks(set: "guided" | "transfer", draft: string) {
  const res = await post({ set, skill: "writing", draft });
  assert.equal(res.status, 200);
  const { writing } = await res.json();
  const byId = (id: string) => writing.checks.find((c: CheckLike) => c.id === id) as CheckLike;
  return { writing, byId };
}

test("revise flow: second submission recomputes feedback for the new text and shows the fixed check as met", async () => {
  const firstDraft = "Hi! My name is Ana Silva. I'm from Brazil. I'm teacher. I like painting.";
  const revisedDraft = "Hi! My name is Ana Silva. I'm from Brazil. I'm a teacher. I like painting.";
  const first = await writingChecks("guided", firstDraft);
  const revised = await writingChecks("guided", revisedDraft);
  assert.equal(first.byId("articleJob").passed, false);
  assert.equal(revised.byId("articleJob").passed, true, "revised draft must meet the a/an check");
  assert.notEqual(first.writing.summary, revised.writing.summary);
  assert.match(revised.byId("articleJob").quote, /I'm a teacher\./);

  const markup = renderToStaticMarkup(
    React.createElement(WritingResults, {
      first: { draft: firstDraft, feedback: first.writing },
      revision: { draft: revisedDraft, feedback: revised.writing },
    }),
  );
  // The newest result and what changed come first; the first draft is collapsed (not in the markup).
  assert.ok(markup.includes("What changed"));
  assert.ok(markup.includes("latest result"));
  assert.ok(markup.indexOf("What changed") < markup.indexOf("latest result"));
  assert.ok(markup.includes("Show your first profile result"));
  assert.ok(!markup.includes("Your first profile · demo checks"), "first draft feedback card must be collapsed");
  assert.ok(markup.includes("Your new profile"));
  assert.match(markup, /Job article \(a \/ an\) · Met/);
  // Fixed list names the check, and nothing is still open.
  assert.match(markup, /Fixed<\/p>[\s\S]*Job article \(a \/ an\)/);
  assert.match(markup, /Nothing is open\. All checks are met\./);

  // A check that is still wrong appears under "Still open".
  const stillBad = await writingChecks("guided", "Hi! My name is Ana Silva. I'm from brazil. I'm a teacher. I like painting.");
  const markupOpen = renderToStaticMarkup(
    React.createElement(WritingResults, {
      first: { draft: firstDraft, feedback: first.writing },
      revision: { draft: "x", feedback: stillBad.writing },
    }),
  );
  assert.match(markupOpen, /Still open<\/p>[\s\S]*Capital letters/);
  assert.ok(!/Nothing is open/.test(markupOpen));
});

test("revise flow: before any revision only the first result is shown", () => {
  const feedback = evaluateProfileWriting("Hi! I'm Ana. I'm from Brazil. I'm a nurse. I like art.");
  const markup = renderToStaticMarkup(
    React.createElement(WritingResults, { first: { draft: "x", feedback } }),
  );
  assert.ok(markup.includes("Your first profile"));
  assert.ok(!markup.includes("What changed"));
});

test("feedback quotes: a failed check quotes the sentence with the problem, never a greeting or a passing sentence", async () => {
  // Greeting is fine; the job sentence has no article.
  const a = await writingChecks("guided", "Hi! My name is Ana Silva. I'm from Brazil. I'm teacher. I like painting.");
  assert.equal(a.byId("articleJob").passed, false);
  assert.equal(a.byId("articleJob").quote, "I'm teacher.");
  assert.equal(a.byId("capitals").passed, true);
  assert.equal(a.byId("punctuation").passed, true);

  // Lowercase "brazil": quote the place sentence, not "Hi!".
  const b = await writingChecks("guided", "Hi! My name is Ana Silva. I'm from brazil. I'm a teacher. I like painting.");
  assert.equal(b.byId("capitals").passed, false);
  assert.equal(b.byId("capitals").quote, "I'm from brazil.");
  assert.ok(!b.byId("capitals").quote.includes("Hi!"));

  // One sentence has no end mark: only that sentence is quoted, not the whole draft.
  const c = await writingChecks("guided", "Hi! My name is Ana Silva.\nI'm from Brazil\nI'm a teacher. I like painting.");
  assert.equal(c.byId("punctuation").passed, false);
  assert.equal(c.byId("punctuation").quote, "I'm from Brazil");
  assert.ok(c.writing.corrections.some((note: string) => note.includes("I'm from Brazil")));

  // Two bad sentences among good ones: only the bad ones are quoted.
  const d = await writingChecks("guided", "Hi! my name is ana silva. I'm from Brazil. I'm a teacher. I like painting.");
  assert.equal(d.byId("capitals").quote, "my name is ana silva.");

  // Greeting itself in lowercase is a real problem, so it may be quoted.
  const e = await writingChecks("guided", "hi! My name is Ana Silva. I'm from Brazil. I'm a teacher. I like painting.");
  assert.equal(e.byId("capitals").quote, "hi!");

  // Passing checks never show a greeting as the sample.
  const ok = await writingChecks("guided", "Hi! My name is Ana Silva. I'm from Brazil. I'm a teacher. I like painting.");
  for (const id of ["sentenceCount", "capitals", "punctuation"]) {
    assert.ok(!/^hi\b/i.test(ok.byId(id).quote), `${id} sample must not be the greeting`);
    assert.ok(ok.byId(id).quote.length > 0);
  }
});

test("feedback quotes: a missing point says what is missing instead of quoting", async () => {
  const { byId, writing } = await writingChecks("guided", "Hi! I'm from Brazil. I'm a teacher. Nice to meet you!");
  const name = byId("contentName");
  assert.equal(name.passed, false);
  assert.equal(name.quote, "");
  assert.match(name.detail, /cannot see your name/i);
  const like = byId("contentLike");
  assert.equal(like.passed, false);
  assert.equal(like.quote, "");
  assert.match(like.detail, /cannot see one thing you like or do/i);
  // Every failed check either quotes a sentence from the draft that is not a greeting/closing, or quotes nothing.
  const sentences = ["Hi!", "I'm from Brazil.", "I'm a teacher.", "Nice to meet you!"];
  for (const check of writing.checks as CheckLike[]) {
    if (check.passed || check.quote === "") continue;
    assert.ok(sentences.includes(check.quote), `${check.id} quote must be one sentence of the draft`);
    assert.ok(!["Hi!", "Nice to meet you!"].includes(check.quote), `${check.id} must not quote a greeting`);
  }
  // Too few sentences is a count problem, not a reason to quote the whole draft.
  const short = await writingChecks("guided", "I'm Ana.");
  assert.equal(short.byId("sentenceCount").passed, false);
  assert.equal(short.byId("sentenceCount").quote, "");
  assert.ok(short.writing.corrections.length <= 2);
});

test("option length: no key is the longest option and options stay close in length", () => {
  for (const bank of Object.values(PROFILE_SETS_SERVER)) {
    for (const q of bank.questions) {
      const lengths = q.options.map((option) => option.length);
      const keyLength = lengths[q.key];
      const longer = lengths.filter((length, index) => index !== q.key && length >= keyLength);
      assert.ok(longer.length > 0, `${bank.set} ${q.id}: the key must not be uniquely the longest option (${lengths.join(",")})`);
      const spread = Math.max(...lengths) - Math.min(...lengths);
      assert.ok(spread <= 6, `${bank.set} ${q.id}: options differ by ${spread} characters (${lengths.join(",")})`);
    }
  }
});
