import assert from "node:assert/strict";
import test from "node:test";
import { POST } from "../src/app/api/english-email/route";

function submit(input: unknown) {
  return POST(new Request("http://localhost/api/english-email", {
    method: "POST",
    body: JSON.stringify(input),
  }));
}

const fixtures = {
  guided: {
    purpose: "She hopes to attend the gardening club on Friday.",
    details: ["Once the lunch break is over.", "Mina can get there after the midday meal.", "After she has eaten lunch."],
    evidence: "visit the garden club this Friday",
    invalidEvidence: "I can arrive after lunch",
    wrongPurposes: [
      "She does not want to visit the garden club.",
      "Visit garden club garden club.",
      "She hopes to visit the library with the garden club.",
    ],
    wrongDetails: ["She can arrive before lunch.", "After lunch on Saturday."],
    draft: "Dear Mr. Sen,\nI'm Avery Lin. Lila and I study together.\nI'd like to visit the library club. Could I visit the library club?\nRegards,\nAvery Lin",
    revision: "Subject: Library Club Visit",
  },
  transfer: {
    purpose: "Leo wants to borrow some equipment for his fair.",
    alternatePurpose: "He is asking whether he may borrow the camera.",
    details: ["Leo needs to bring the equipment back on Monday.", "He should give back the camera by Monday.", "The camera is due back Monday."],
    evidence: "borrow a camera for our school fair",
    invalidEvidence: "I should return it on Monday",
    wrongPurposes: [
      "He isn’t asking to borrow a camera.",
      "Borrow camera equipment borrow camera.",
      "He wants to buy a camera and borrow a van.",
      "Leo wants to lend a camera for the school fair.",
    ],
    wrongDetails: ["He should borrow the camera on Monday.", "He must return the equipment on Tuesday.", "Not Monday."],
    draft: "Dear Ms. Cole,\nMy name is Riley Moss. I know Omar from art lessons.\nI'd like to volunteer at the school fair. May I help at the fair?\nBest,\nRiley Moss",
    revision: "Subject: Volunteering at the Fair",
  },
} as const;

for (const set of ["guided", "transfer"] as const) {
  const fixture = fixtures[set];

  async function reading(purpose: string, detail: string, evidence: string = fixture.evidence) {
    const response = await submit({ set, skill: "reading", answers: [purpose, detail, evidence] });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("Cache-Control"), "no-store");
    const data = await response.json();
    assert.deepEqual(Object.keys(data), ["reading"]);
    return data.reading.map(({ met }: { met: boolean }) => met);
  }

  test(`${set} accepts supported purpose and timing paraphrases`, async () => {
    for (const detail of fixture.details) {
      assert.deepEqual(await reading(fixture.purpose, detail), [true, true, true]);
    }
    if ("alternatePurpose" in fixture) {
      assert.deepEqual(await reading(fixture.alternatePurpose, fixture.details[0]), [true, true, true]);
    }
  });

  test(`${set} rejects negation, keyword repetition and incorrect content independently`, async () => {
    for (const purpose of fixture.wrongPurposes) {
      assert.deepEqual(await reading(purpose, fixture.details[0]), [false, true, true]);
    }
    for (const detail of fixture.wrongDetails) {
      assert.deepEqual(await reading(fixture.purpose, detail), [true, false, true]);
    }
    assert.deepEqual(await reading(fixture.purpose, fixture.details[0], fixture.invalidEvidence), [true, true, false]);
  });

  test(`${set} writing feedback advances after adding a specific subject and removing repetition`, async () => {
    const write = async (draft: string) => {
      const response = await submit({ set, skill: "writing", draft });
      assert.equal(response.status, 200);
      const data = await response.json();
      assert.deepEqual(Object.keys(data), ["writing"]);
      const { correction, ...scores } = data.writing;
      assert.equal(scores.content, 3);
      assert.equal(scores.organisation, 1);
      assert.equal(scores.language, 1);
      assert.ok(draft.includes(scores.evidence));
      return correction;
    };

    assert.match(await write(fixture.draft), /subject line/);
    assert.match(await write(`Subject: A question\n${fixture.draft}`), /subject line/);
    const revision = `${fixture.revision}\n${fixture.draft}`;
    assert.match(await write(revision), /remove any sentence that repeats it/);
    assert.match(await write(revision.replace(/I'd like to [^.]+\. /, "")), /Read your email aloud/);
  });
}

test("empty or malformed submissions return a specific 400 without feedback", async () => {
  const malformed = await POST(new Request("http://localhost/api/english-email", { method: "POST", body: "{" }));
  assert.equal(malformed.status, 400);
  assert.match((await malformed.json()).error, /JSON object/);
  const cases = [
    [undefined, /JSON object/],
    [[], /JSON object/],
    [{}, /practice set/],
    [{ set: "guided" }, /reading or writing/],
    [{ set: "guided", skill: "reading", answers: ["", "", ""] }, /three reading answers/],
    [{ set: "transfer", skill: "reading", answers: "text" }, /three reading answers/],
    [{ set: "transfer", skill: "writing", draft: "" }, /four words/],
    [{ set: "guided", skill: "writing", draft: [] }, /four words/],
  ] as const;
  for (const [input, message] of cases) {
    const response = await submit(input);
    assert.equal(response.status, 400);
    assert.equal(response.headers.get("Cache-Control"), "no-store");
    const data = await response.json();
    assert.deepEqual(Object.keys(data), ["error"]);
    assert.match(data.error, message);
  }
});
