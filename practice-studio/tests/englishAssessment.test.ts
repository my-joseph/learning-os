import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { sets as emailSets } from "../src/app/english/email-introductions/sets";
import { ConnectionsAssessment } from "../src/app/english/assessment/connections/[form]/ConnectionsAssessment";
import ConnectionsAssessmentPage from "../src/app/english/assessment/connections/[form]/page";
import { GET, POST } from "../src/app/api/english-assessment/route";
import {
  countWords,
  getAllServerFormsForAudit,
  getPublicAssessmentForm,
  isAssessmentFormId,
} from "../src/lib/englishAssessment/serverBank";
import type { AssessmentFormId, SkillTag } from "../src/lib/englishAssessment/types";

function submitAssessment(body: unknown) {
  return POST(
    new Request("http://localhost/api/english-assessment", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  );
}

function getAssessment(formQuery?: string) {
  const url = formQuery === undefined
    ? "http://localhost/api/english-assessment"
    : `http://localhost/api/english-assessment?form=${encodeURIComponent(formQuery)}`;
  return GET(new Request(url, { method: "GET" }));
}

const VALID_SAMPLE_EMAILS: Record<AssessmentFormId, string> = {
  pre: [
    "Subject: Joining the Saturday photography club",
    "",
    "Dear Ms. Lin,",
    "",
    "My name is Sam Patel. I know your club member Tarek because he is my neighbor on Elm Street.",
    "What time does the club meet on Saturday?",
    "",
    "Kind regards,",
    "Sam Patel",
  ].join("\n"),
  post: [
    "Subject: Wednesday evening running group",
    "",
    "Dear Mr. Sato,",
    "",
    "My name is Jamie Cruz. My coworker Dani is in your running group and told me about it.",
    "Where does the group meet on Wednesday?",
    "",
    "Best regards,",
    "Jamie Cruz",
  ].join("\n"),
};

// ---------------------------------------------------------------------------
// 1. Route helper & form validation
// ---------------------------------------------------------------------------

test("form id guard accepts only 'pre' and 'post' and page triggers 404 on unknown form", () => {
  assert.equal(isAssessmentFormId("pre"), true);
  assert.equal(isAssessmentFormId("post"), true);
  assert.equal(isAssessmentFormId("guided"), false);
  assert.equal(isAssessmentFormId("midterm"), false);
  assert.equal(isAssessmentFormId(""), false);
  assert.equal(isAssessmentFormId(undefined), false);

  assert.throws(
    () => ConnectionsAssessmentPage({ params: { form: "unknown" } }),
    (err: unknown) =>
      typeof err === "object" &&
      err !== null &&
      "digest" in err &&
      String((err as { digest?: unknown }).digest).includes("NEXT_NOT_FOUND"),
  );
});

// ---------------------------------------------------------------------------
// 2. Content validation (blueprint, traps, acceptedWords, originality)
// ---------------------------------------------------------------------------

test("both pre and post forms match the 12-item blueprint with complete traps and single-word open-cloze keys", () => {
  const forms = getAllServerFormsForAudit();
  assert.deepEqual(Object.keys(forms).sort(), ["post", "pre"]);

  const expectedCounts: Record<SkillTag, number> = {
    "main-message": 4,
    detail: 4,
    vocabulary: 2,
    grammar: 2,
  };

  for (const formId of ["pre", "post"] as const) {
    const form = forms[formId];
    assert.equal(form.readingItems.length, 12, `${formId} must have 12 reading items`);

    const counts: Record<SkillTag, number> = {
      "main-message": 0,
      detail: 0,
      vocabulary: 0,
      grammar: 0,
    };

    for (const [idx, item] of form.readingItems.entries()) {
      assert.equal(item.number, idx + 1);
      counts[item.skill] += 1;

      if (item.format === "mc") {
        assert.equal(item.options.length, 3, `${item.id} must have 3 options`);
        const trimmedOptions = item.options.map((opt) => opt.trim());
        assert.ok(trimmedOptions.every((opt) => opt.length > 0), `${item.id} options must be non-empty`);
        assert.equal(new Set(trimmedOptions).size, 3, `${item.id} options must be distinct`);
        assert.ok(
          item.answerIndex === 0 || item.answerIndex === 1 || item.answerIndex === 2,
          `${item.id} must have one valid answerIndex`,
        );

        const wrongIndices = ([0, 1, 2] as const).filter((optIdx) => optIdx !== item.answerIndex);
        assert.equal(wrongIndices.length, 2);
        for (const wrongIdx of wrongIndices) {
          const trap = item.traps[wrongIdx];
          assert.equal(typeof trap, "string", `${item.id} wrong option ${wrongIdx} must have a trap string`);
          assert.ok(trap && trap.trim().length >= 10, `${item.id} trap ${wrongIdx} must be meaningful`);
        }
        assert.equal(item.traps[item.answerIndex], undefined, `${item.id} correct option must not have a trap`);
      } else {
        assert.equal(item.skill, "grammar");
        assert.ok(item.acceptedWords.length > 0, `${item.id} acceptedWords must be non-empty`);
        for (const word of item.acceptedWords) {
          assert.equal(word, word.trim());
          assert.ok(word.length > 0);
          assert.ok(!/\s/.test(word), `${item.id} accepted word "${word}" must be a single word`);
        }
      }
    }

    assert.deepEqual(counts, expectedCounts, `${formId} skill counts must match blueprint`);

    const detailWords = countWords(`${form.detailPassageTitle} ${form.detailPassage}`);
    assert.ok(
      detailWords >= 150 && detailWords <= 200,
      `${formId} detail passage word count (${detailWords}) must be within 150–200 words`,
    );

    assert.equal(form.writing.minWords, 25);
    assert.equal(form.writing.contentPoints.length, 3);
  }
});

test("pre and post have no shared texts and do not reuse #423 email texts", () => {
  const forms = getAllServerFormsForAudit();
  const pre = forms.pre;
  const post = forms.post;

  assert.notEqual(pre.detailPassage, post.detailPassage);
  assert.notEqual(pre.vocabularyPassage, post.vocabularyPassage);
  assert.notEqual(pre.grammarPassage, post.grammarPassage);
  assert.notEqual(pre.writing.prompt, post.writing.prompt);

  const prePrompts = new Set(pre.readingItems.map((i) => `${i.context ?? ""}\n${i.prompt}`));
  for (const item of post.readingItems) {
    assert.ok(!prePrompts.has(`${item.context ?? ""}\n${item.prompt}`), `Duplicate prompt found: ${item.id}`);
  }

  const forbidden423Markers = [
    emailSets.guided.passage,
    emailSets.guided.writing,
    emailSets.transfer.passage,
    emailSets.transfer.writing,
    "Mina Park",
    "Ms. Ortiz",
    "Mr. Sen",
    "Leo Tran",
    "Mr. Neri",
    "Ms. Cole",
    "garden club",
    "library club",
    "school fair",
  ];

  const serializedForms = JSON.stringify(forms);
  for (const marker of forbidden423Markers) {
    assert.ok(!serializedForms.includes(marker), `Must not reuse #423 content: ${marker}`);
  }
  assert.ok(!/[\u0E00-\u0E7F]/.test(serializedForms), "Assessment content must be 100% English");
});

// ---------------------------------------------------------------------------
// 3. Zero-leak (public props + GET endpoint)
// ---------------------------------------------------------------------------

test("public form props and GET response never expose answerIndex, acceptedWords, or traps", async () => {
  const serverForms = getAllServerFormsForAudit();

  for (const formId of ["pre", "post"] as const) {
    const publicForm = getPublicAssessmentForm(formId);
    const serializedPublic = JSON.stringify(publicForm);

    assert.ok(!serializedPublic.includes("answerIndex"));
    assert.ok(!serializedPublic.includes("acceptedWords"));
    assert.ok(!serializedPublic.includes('"traps"'));
    assert.ok(!serializedPublic.includes('"trap"'));

    for (const item of serverForms[formId].readingItems) {
      if (item.format === "mc") {
        for (const trap of Object.values(item.traps)) {
          if (trap) {
            assert.ok(!serializedPublic.includes(trap), `Public props leaked trap for ${item.id}`);
          }
        }
      }
    }

    const response = await getAssessment(formId);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("Cache-Control"), "no-store");
    const json = await response.json();
    const serializedResponse = JSON.stringify(json);
    assert.equal(serializedResponse, JSON.stringify({ form: publicForm }));

    const renderedHtml = renderToStaticMarkup(createElement(ConnectionsAssessment, { form: publicForm }));
    assert.match(renderedHtml, /Submit assessment/);
    assert.doesNotMatch(renderedHtml, /[\u0E00-\u0E7F]/);
    for (const item of serverForms[formId].readingItems) {
      if (item.format === "mc") {
        for (const trap of Object.values(item.traps)) {
          if (trap) {
            assert.ok(!renderedHtml.includes(trap), `Rendered HTML leaked trap for ${item.id}`);
          }
        }
      } else {
        assert.ok(!renderedHtml.includes(item.grammarTip), `Rendered HTML leaked grammar tip for ${item.id}`);
      }
    }
  }

  const badGet = await getAssessment("unknown");
  assert.equal(badGet.status, 400);
  const missingGet = await getAssessment();
  assert.equal(missingGet.status, 400);
});

// ---------------------------------------------------------------------------
// 4. Scoring (12/12, 0/12, open cloze case/space & multi-word, skill sum, writing)
// ---------------------------------------------------------------------------

test("all-correct submission scores 12/12 with matching skill totals and separate writing feedback", async () => {
  const serverForms = getAllServerFormsForAudit();

  for (const formId of ["pre", "post"] as const) {
    const serverForm = serverForms[formId];
    const allCorrectAnswers = serverForm.readingItems.map((item) =>
      item.format === "mc" ? item.answerIndex : item.acceptedWords[0],
    );

    const response = await submitAssessment({
      form: formId,
      readingAnswers: allCorrectAnswers,
      writingText: VALID_SAMPLE_EMAILS[formId],
    });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("Cache-Control"), "no-store");

    const data = await response.json();
    assert.deepEqual(Object.keys(data).sort(), ["form", "reading", "writing"]);
    assert.equal(data.reading.score, 12);
    assert.equal(data.reading.total, 12);

    const skillSum = Object.values(data.reading.bySkill as Record<SkillTag, { score: number; total: number }>)
      .reduce((acc, s) => acc + s.score, 0);
    assert.equal(skillSum, 12);
    assert.equal(data.reading.bySkill["main-message"].score, 4);
    assert.equal(data.reading.bySkill.detail.score, 4);
    assert.equal(data.reading.bySkill.vocabulary.score, 2);
    assert.equal(data.reading.bySkill.grammar.score, 2);
    assert.ok(data.reading.items.every((item: { correct: boolean; trap: string | null }) => item.correct && item.trap === null));

    assert.equal(data.writing.label, "demo, uncalibrated");
    assert.equal(data.writing.underMinWords, false);
    assert.equal(data.writing.contentPoints.length, 3);
    for (const cp of data.writing.contentPoints) {
      assert.equal(cp.met, true, `${formId} content point ${cp.id} should be met`);
      assert.ok(cp.quote && VALID_SAMPLE_EMAILS[formId].includes(cp.quote), "Quote must be exact learner words");
    }
    assert.equal(data.writing.organisation.status, "strong");
    assert.equal(data.writing.language.status, "strong");
  }
});

test("all-wrong submission scores 0/12 and attaches trap notes to wrong picks", async () => {
  const serverForms = getAllServerFormsForAudit();

  for (const formId of ["pre", "post"] as const) {
    const serverForm = serverForms[formId];
    const allWrongAnswers = serverForm.readingItems.map((item) => {
      if (item.format === "mc") {
        return ([0, 1, 2] as const).find((idx) => idx !== item.answerIndex)!;
      }
      return "wrongword";
    });

    const response = await submitAssessment({
      form: formId,
      readingAnswers: allWrongAnswers,
      writingText: VALID_SAMPLE_EMAILS[formId],
    });
    assert.equal(response.status, 200);
    const data = await response.json();
    assert.equal(data.reading.score, 0);
    assert.equal(data.reading.total, 12);

    const skillSum = Object.values(data.reading.bySkill as Record<SkillTag, { score: number; total: number }>)
      .reduce((acc, s) => acc + s.score, 0);
    assert.equal(skillSum, 0);

    for (const item of data.reading.items) {
      assert.equal(item.correct, false);
      assert.equal(typeof item.trap, "string");
      assert.ok(item.trap.length > 0);
    }
  }
});

test("open cloze accepts case/space-padded single word 'HIS ' and rejects multi-word 'his own' as wrong (not error)", async () => {
  const pre = getAllServerFormsForAudit().pre;
  const grammar11 = pre.readingItems[10];
  const grammar12 = pre.readingItems[11];
  assert.equal(grammar11.format, "open-cloze");
  assert.equal(grammar12.format, "open-cloze");
  assert.ok(grammar12.acceptedWords.includes("his"));

  const baseCorrectMc = pre.readingItems
    .slice(0, 10)
    .map((item) => (item.format === "mc" ? item.answerIndex : 0));

  const resAccepted = await submitAssessment({
    form: "pre",
    readingAnswers: [...baseCorrectMc, " IS ", "HIS "],
    writingText: VALID_SAMPLE_EMAILS.pre,
  });
  assert.equal(resAccepted.status, 200);
  const dataAccepted = await resAccepted.json();
  assert.equal(dataAccepted.reading.score, 12);
  assert.equal(dataAccepted.reading.bySkill.grammar.score, 2);
  assert.equal(dataAccepted.reading.items[11].correct, true);

  const resMultiWord = await submitAssessment({
    form: "pre",
    readingAnswers: [...baseCorrectMc, "is", "his own"],
    writingText: VALID_SAMPLE_EMAILS.pre,
  });
  assert.equal(resMultiWord.status, 200);
  const dataMultiWord = await resMultiWord.json();
  assert.equal(dataMultiWord.reading.score, 11);
  assert.equal(dataMultiWord.reading.bySkill.grammar.score, 1);
  assert.equal(dataMultiWord.reading.items[11].correct, false);
  assert.match(dataMultiWord.reading.items[11].trap, /single word/i);
});

test("short writing (< 25 words) is scored with a warning note and never blocked", async () => {
  const pre = getAllServerFormsForAudit().pre;
  const answers = pre.readingItems.map((item) => (item.format === "mc" ? item.answerIndex : item.acceptedWords[0]));
  const shortDraft = "Hi Ms. Lin, I'm Sam. Tarek is my neighbor. What time is the club on Saturday?";
  assert.ok(countWords(shortDraft) < 25);

  const response = await submitAssessment({
    form: "pre",
    readingAnswers: answers,
    writingText: shortDraft,
  });
  assert.equal(response.status, 200);
  const data = await response.json();
  assert.equal(data.writing.underMinWords, true);
  assert.ok(data.writing.wordCount < 25);
  assert.match(data.writing.wordCountNote, /25\+/);
});

test("grammar open-cloze items in both forms have exactly one accepted word and reject ambiguous alternatives", async () => {
  const forms = getAllServerFormsForAudit();

  for (const formId of ["pre", "post"] as const) {
    const clozeItems = forms[formId].readingItems.filter((item) => item.format === "open-cloze");
    assert.equal(clozeItems.length, 2);
    for (const item of clozeItems) {
      assert.equal(item.acceptedWords.length, 1, `${item.id} must have exactly one accepted word`);
      assert.ok(!item.prompt.includes("..."), `${item.id} prompt should include the full sentence`);
    }
  }

  assert.equal(forms.pre.readingItems[10].format, "open-cloze");
  assert.equal(forms.pre.readingItems[11].format, "open-cloze");
  assert.deepEqual(forms.pre.readingItems[10].acceptedWords, ["is"]);
  assert.deepEqual(forms.pre.readingItems[11].acceptedWords, ["his"]);
  assert.deepEqual(
    forms.post.readingItems[10].format === "open-cloze" ? forms.post.readingItems[10].acceptedWords : [],
    ["are"],
  );
  assert.deepEqual(
    forms.post.readingItems[11].format === "open-cloze" ? forms.post.readingItems[11].acceptedWords : [],
    ["their"],
  );

  // Ambiguous words that previously could fit must be marked wrong
  const preBaseMc = forms.pre.readingItems.slice(0, 10).map((i) => (i.format === "mc" ? i.answerIndex : 0));
  for (const wrongPre12 of ["the", "he's", "their"]) {
    const res = await submitAssessment({
      form: "pre",
      readingAnswers: [...preBaseMc, "is", wrongPre12],
      writingText: VALID_SAMPLE_EMAILS.pre,
    });
    assert.equal(res.status, 200);
    const data = await res.json();
    assert.equal(data.reading.items[11].correct, false, `pre-gram-2 must reject "${wrongPre12}"`);
  }

  const postBaseMc = forms.post.readingItems.slice(0, 10).map((i) => (i.format === "mc" ? i.answerIndex : 0));
  for (const [g11, g12] of [
    ["seem", "their"],
    ["look", "their"],
    ["are", "her"],
    ["are", "the"],
    ["are", "they're"],
  ] as const) {
    const res = await submitAssessment({
      form: "post",
      readingAnswers: [...postBaseMc, g11, g12],
      writingText: VALID_SAMPLE_EMAILS.post,
    });
    assert.equal(res.status, 200);
    const data = await res.json();
    const expected11 = g11 === "are";
    const expected12 = g12 === "their";
    assert.equal(data.reading.items[10].correct, expected11, `post-gram-1 "${g11}" mismatch`);
    assert.equal(data.reading.items[11].correct, expected12, `post-gram-2 "${g12}" mismatch`);
  }
});

test("pre-det-2 avoids gendered pronouns and pre-det-3 options have balanced lengths", () => {
  const pre = getAllServerFormsForAudit().pre;
  const q6 = pre.readingItems[5];
  const q7 = pre.readingItems[6];
  assert.equal(q6.id, "pre-det-2");
  assert.equal(q6.format, "mc");
  for (const option of q6.options) {
    assert.doesNotMatch(option, /\b(?:he|him|his|she|her|hers)\b/i, `pre-det-2 option must not assume gender: ${option}`);
  }

  assert.equal(q7.id, "pre-det-3");
  assert.equal(q7.format, "mc");
  const wordCounts = q7.options.map((option) => countWords(option));
  const minWords = Math.min(...wordCounts);
  const maxWords = Math.max(...wordCounts);
  assert.ok(minWords >= 5, `pre-det-3 shortest option (${minWords} words) should not be disproportionately short`);
  assert.ok(maxWords - minWords <= 2, `pre-det-3 option lengths (${wordCounts.join(", ")}) should be balanced`);
});

// ---------------------------------------------------------------------------
// 5. Adversarial probes (each a dedicated test)
// ---------------------------------------------------------------------------

test("adversarial: same letter (0, 1, 2) for every MC item scores cleanly and totals match", async () => {
  const pre = getAllServerFormsForAudit().pre;
  for (const choice of [0, 1, 2] as const) {
    const readingAnswers = pre.readingItems.map((item) =>
      item.format === "mc" ? choice : item.acceptedWords[0],
    );
    const response = await submitAssessment({
      form: "pre",
      readingAnswers,
      writingText: VALID_SAMPLE_EMAILS.pre,
    });
    assert.equal(response.status, 200);
    const data = await response.json();
    const skillSum = Object.values(data.reading.bySkill as Record<SkillTag, { score: number; total: number }>)
      .reduce((acc, s) => acc + s.score, 0);
    assert.equal(data.reading.score, skillSum);
  }
});

test("adversarial: empty strings in reading answers or writing text return 400", async () => {
  const pre = getAllServerFormsForAudit().pre;
  const validAnswers = pre.readingItems.map((item) => (item.format === "mc" ? item.answerIndex : item.acceptedWords[0]));

  const emptyCloze = [...validAnswers];
  emptyCloze[10] = "   ";
  const res1 = await submitAssessment({
    form: "pre",
    readingAnswers: emptyCloze,
    writingText: VALID_SAMPLE_EMAILS.pre,
  });
  assert.equal(res1.status, 400);

  const res2 = await submitAssessment({
    form: "pre",
    readingAnswers: validAnswers,
    writingText: "   ",
  });
  assert.equal(res2.status, 400);
});

test("adversarial: 11 or 13 reading answers return 400", async () => {
  const pre = getAllServerFormsForAudit().pre;
  const validAnswers = pre.readingItems.map((item) => (item.format === "mc" ? item.answerIndex : item.acceptedWords[0]));

  const res11 = await submitAssessment({
    form: "pre",
    readingAnswers: validAnswers.slice(0, 11),
    writingText: VALID_SAMPLE_EMAILS.pre,
  });
  assert.equal(res11.status, 400);

  const res13 = await submitAssessment({
    form: "pre",
    readingAnswers: [...validAnswers, "extra"],
    writingText: VALID_SAMPLE_EMAILS.pre,
  });
  assert.equal(res13.status, 400);
});

test("adversarial: extra unknown fields return 400", async () => {
  const pre = getAllServerFormsForAudit().pre;
  const validAnswers = pre.readingItems.map((item) => (item.format === "mc" ? item.answerIndex : item.acceptedWords[0]));

  const response = await submitAssessment({
    form: "pre",
    readingAnswers: validAnswers,
    writingText: VALID_SAMPLE_EMAILS.pre,
    debugShowKeys: true,
  });
  assert.equal(response.status, 400);
});

test("adversarial: MC answer index out of range returns 400", async () => {
  const pre = getAllServerFormsForAudit().pre;
  const validAnswers = pre.readingItems.map((item) => (item.format === "mc" ? item.answerIndex : item.acceptedWords[0]));

  for (const badIndex of [-1, 3, 99, 1.5, "0", null]) {
    const answers = [...validAnswers];
    answers[0] = badIndex as unknown as number;
    const response = await submitAssessment({
      form: "pre",
      readingAnswers: answers,
      writingText: VALID_SAMPLE_EMAILS.pre,
    });
    assert.equal(response.status, 400, `Out-of-range index ${String(badIndex)} must return 400`);
  }
});

test("adversarial: writing that only lists content-point keywords without sentences does not meet content points", async () => {
  const forms = getAllServerFormsForAudit();
  const keywordOnly: Record<AssessmentFormId, readonly string[]> = {
    pre: [
      "name Sam friend Tarek what time Saturday photography club",
      "I am Sam friend Tarek club what time meet Saturday",
      "I am Sam friend Tarek photography club member what time meet Saturday",
      "My name Sam Patel friend Tarek photography club what time meet Saturday",
      "I am Sam friend Tarek photography club member neighbor what time meet Saturday",
    ],
    post: [
      "name Jamie coworker Dani where Wednesday running group",
      "I am Nok coworker Dani running group park where meet Wednesday evening",
      "My name Nok coworker Dani running group where meet on Wednesday park",
      "I am Nok coworker Dani running group park member where meet Wednesday evening",
    ],
  };

  for (const formId of ["pre", "post"] as const) {
    const validAnswers = forms[formId].readingItems.map((item) =>
      item.format === "mc" ? item.answerIndex : item.acceptedWords[0],
    );
    for (const draft of keywordOnly[formId]) {
      const response = await submitAssessment({
        form: formId,
        readingAnswers: validAnswers,
        writingText: draft,
      });
      assert.equal(response.status, 200);
      const data = await response.json();
      assert.ok(
        data.writing.contentPoints.every((cp: { met: boolean }) => !cp.met),
        `${formId} keyword-stuffed draft "${draft}" must get 0 met`,
      );
      assert.equal(data.writing.language.status, "needs-work");
    }
  }
});

test("writing checker rejects prompt-copied keywords as sole evidence and caps single unpunctuated clause at 1 point", async () => {
  const forms = getAllServerFormsForAudit();
  const preAnswers = forms.pre.readingItems.map((i) => (i.format === "mc" ? i.answerIndex : i.acceptedWords[0]));
  const postAnswers = forms.post.readingItems.map((i) => (i.format === "mc" ? i.answerIndex : i.acceptedWords[0]));

  const prePromptCopied = [
    "Subject: Photography club",
    "Dear Ms. Lin,",
    "My name is Sam. Tarek is a member of the photography club. I would like to join on Saturday.",
    "Thanks,",
    "Sam",
  ].join("\n");
  const preRes = await submitAssessment({
    form: "pre",
    readingAnswers: preAnswers,
    writingText: prePromptCopied,
  });
  assert.equal(preRes.status, 200);
  const preData = await preRes.json();
  assert.equal(preData.writing.contentPoints[0].met, true);
  assert.equal(preData.writing.contentPoints[1].met, false);
  assert.equal(preData.writing.contentPoints[2].met, false);

  const postPromptCopied = [
    "Subject: Running group",
    "Dear Mr. Sato,",
    "My name is Jamie. Dani is a member of the running group. I could run at the park on Wednesday.",
    "Thanks,",
    "Jamie",
  ].join("\n");
  const postRes = await submitAssessment({
    form: "post",
    readingAnswers: postAnswers,
    writingText: postPromptCopied,
  });
  assert.equal(postRes.status, 200);
  const postData = await postRes.json();
  assert.equal(postData.writing.contentPoints[0].met, true);
  assert.equal(postData.writing.contentPoints[1].met, false);
  assert.equal(postData.writing.contentPoints[2].met, false);

  // A single unpunctuated clause may never earn more than one content point
  const singleUnpunctuated = "I am Sam and Tarek is my neighbor and what time does the club meet on Saturday";
  const singleRes = await submitAssessment({
    form: "pre",
    readingAnswers: preAnswers,
    writingText: singleUnpunctuated,
  });
  assert.equal(singleRes.status, 200);
  const singleData = await singleRes.json();
  const metCount = singleData.writing.contentPoints.filter((cp: { met: boolean }) => cp.met).length;
  assert.ok(metCount <= 1, `Single unpunctuated clause earned ${metCount} points (max 1 allowed)`);
});

test("regression (W-2): post Nok email quotes exact matching sentences and does not match would/could intro as ask-details", async () => {
  const post = getAllServerFormsForAudit().post;
  const postAnswers = post.readingItems.map((i) => (i.format === "mc" ? i.answerIndex : i.acceptedWords[0]));

  const nokCompleteEmail = [
    "Subject: Wednesday running group",
    "",
    "Hi Mr. Sato,",
    "",
    "I'm Nok and I would like to join your running group on Wednesday.",
    "My classmate Dani told me about it and we study together.",
    "Where does the group meet on Wednesday?",
    "",
    "Thanks,",
    "Nok",
  ].join("\n");

  const resComplete = await submitAssessment({
    form: "post",
    readingAnswers: postAnswers,
    writingText: nokCompleteEmail,
  });
  assert.equal(resComplete.status, 200);
  const dataComplete = await resComplete.json();
  assert.equal(dataComplete.writing.contentPoints[0].met, true);
  assert.equal(
    dataComplete.writing.contentPoints[0].quote,
    "I'm Nok and I would like to join your running group on Wednesday.",
  );
  assert.equal(dataComplete.writing.contentPoints[1].met, true);
  assert.equal(
    dataComplete.writing.contentPoints[1].quote,
    "My classmate Dani told me about it and we study together.",
  );
  assert.equal(dataComplete.writing.contentPoints[2].met, true);
  assert.equal(
    dataComplete.writing.contentPoints[2].quote,
    "Where does the group meet on Wednesday?",
  );

  // Without a location question, "would like to join ... Wednesday" must NOT satisfy ask-details
  const nokMissingAsk = [
    "Subject: Wednesday running group",
    "",
    "Hi Mr. Sato,",
    "",
    "I'm Nok and I would like to join your running group on Wednesday.",
    "My classmate Dani told me about it and we study together.",
    "",
    "Thanks,",
    "Nok",
  ].join("\n");

  const resMissingAsk = await submitAssessment({
    form: "post",
    readingAnswers: postAnswers,
    writingText: nokMissingAsk,
  });
  assert.equal(resMissingAsk.status, 200);
  const dataMissingAsk = await resMissingAsk.json();
  assert.equal(dataMissingAsk.writing.contentPoints[0].met, true);
  assert.equal(dataMissingAsk.writing.contentPoints[1].met, true);
  assert.equal(dataMissingAsk.writing.contentPoints[2].met, false);
  assert.equal(dataMissingAsk.writing.contentPoints[2].quote, null);
});

test("regression (F2): short valid introductions (>= 2 words) satisfy introduce-self", async () => {
  const pre = getAllServerFormsForAudit().pre;
  const preAnswers = pre.readingItems.map((i) => (i.format === "mc" ? i.answerIndex : i.acceptedWords[0]));

  for (const intro of ["I'm Mina Park.", "I am Sam.", "I'm Sam.", "My name's Sam."]) {
    const draft = [
      "Subject: Saturday photography club",
      "Dear Ms. Lin,",
      `${intro} Tarek is my neighbor. What time does the club meet on Saturday?`,
      "Best,",
      "Sam",
    ].join("\n");
    const response = await submitAssessment({
      form: "pre",
      readingAnswers: preAnswers,
      writingText: draft,
    });
    assert.equal(response.status, 200);
    const data = await response.json();
    assert.equal(data.writing.contentPoints[0].met, true, `Intro "${intro}" must be met`);
    assert.equal(data.writing.contentPoints[0].quote, intro);
    assert.equal(data.writing.contentPoints[1].met, true);
    assert.equal(data.writing.contentPoints[2].met, true);
  }
});

test("adversarial: very long writing text (> 2000 chars) returns 400 cleanly without crashing", async () => {
  const pre = getAllServerFormsForAudit().pre;
  const validAnswers = pre.readingItems.map((item) => (item.format === "mc" ? item.answerIndex : item.acceptedWords[0]));

  const response = await submitAssessment({
    form: "pre",
    readingAnswers: validAnswers,
    writingText: "Hello ".repeat(400),
  });
  assert.equal(response.status, 400);
  const data = await response.json();
  assert.deepEqual(Object.keys(data), ["error"]);
});

test("adversarial: malformed JSON or invalid form returns 400", async () => {
  const malformed = await POST(
    new Request("http://localhost/api/english-assessment", { method: "POST", body: "{" }),
  );
  assert.equal(malformed.status, 400);

  const arrayBody = await submitAssessment([]);
  assert.equal(arrayBody.status, 400);

  const badForm = await submitAssessment({ form: "final", readingAnswers: [], writingText: "hi" });
  assert.equal(badForm.status, 400);
});
