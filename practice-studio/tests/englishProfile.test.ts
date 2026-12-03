import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import { GET, POST } from "../src/app/api/english-profile/route";
import EnglishProfilePage from "../src/app/english/a1/profile/[set]/page";
import { compareProfileDrafts } from "../src/lib/englishProfile/diff";
import {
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
        assert.equal(q.hint.toLowerCase().includes(answerText), false, `${q.id} hint must not reveal the key`);
      } else {
        assert.equal(q.hint, undefined, `${q.id} in transfer must not have a hint`);
      }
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
