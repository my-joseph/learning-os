import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { ENG_T01_C01_U04 } from "../src/lib/english/units/ENG-T01-C01-U04";
import { evaluateEnglishAnswers, isAcceptedEvidence } from "../src/lib/english/evaluate";
import { GET, POST } from "../src/app/api/english/[unit]/route";
import { subjectOf, drillHref, resolveLandingDrill } from "../src/lib/routes";

function post(body: unknown) {
  return POST(new Request("http://localhost/api/english/ENG-T01-C01-U04", {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
  }), { params: { unit: "ENG-T01-C01-U04" } });
}

describe("English Stage B Unit 4", () => {
  it("keeps the public contract separate from server-only answers", async () => {
    const response = await GET(new Request("http://localhost/api/english/ENG-T01-C01-U04"), { params: { unit: "ENG-T01-C01-U04" } });
    assert.equal(response.status, 200);
    const body = await response.text();
    for (const item of ENG_T01_C01_U04.items) for (const trap of item.traps) assert.ok(!body.includes(trap));
    const publicBody = JSON.parse(body);
    for (const item of publicBody.items) assert.ok(!("key" in item || "traps" in item || "accepted" in item));
    assert.deepEqual(Object.keys(publicBody.items[0]).sort(), ["id", "options", "prompt", "skill", "stimulusId", "version"]);
  });

  it("meets the content contract and keeps every profile sentence original", () => {
    const items = ENG_T01_C01_U04.items;
    const mc = items.filter((item) => item.skill === "reading-detail");
    const evidence = items.find((item) => item.skill === "reading-evidence");
    assert.equal(mc.length, 4);
    assert.ok(evidence);
    for (const item of mc) {
      assert.equal(item.options.length, 3);
      assert.equal(new Set(item.options).size, 3);
      assert.equal(item.traps.length, 2);
      assert.equal(new Set(item.traps).size, item.traps.length);
      const counts = item.options.map((option) => option.trim().split(/\s+/).length);
      assert.ok(Math.max(...counts) - Math.min(...counts) <= 2);
    }
    assert.ok(new Set(mc.map((item) => Number(item.key))).size >= 2);
    assert.ok(evidence?.accepted?.length);
    assert.equal(ENG_T01_C01_U04.stimulus.text, "Hi! I'm Maya Chen. I'm from Thailand. I'm an artist. I live in Chiang Mai. I paint pictures of flowers. Nice to meet you!");
    assert.equal(evidence?.prompt, "Copy the sentence that tells you where this person is from.");
    assert.deepEqual(items.map((item) => item.prompt), [
      "What is the name in this profile?",
      "Which city is in the profile?",
      "What is the job in the profile?",
      "Which sentence is in the profile?",
      "Copy the sentence that tells you where this person is from.",
    ]);
    assert.deepEqual(mc.map((item) => item.traps), [
      ["Check the spelling of each name in the profile.", "Read the profile again and find the full name."],
      ["Read the profile again. Which sentence is about a city?", "Check the city name in the profile word by word."],
      ["Read the profile again. Which sentence is about a job?", "Check the job word in the profile carefully."],
      ["Read each sentence in the profile. Which one matches?", "Compare this sentence with each sentence in the profile."],
    ]);
    for (const item of mc) for (const trap of item.traps) assert.doesNotMatch(trap.toLowerCase(), /not in (this|the) profile|does not talk|no city|isn't in/, `${item.id} trap must not confirm an option is absent (elimination by trial)`);
    assert.deepEqual(evidence?.traps, ["Copy the words exactly as they are in the profile."]);
    for (const accepted of evidence?.accepted ?? []) assert.ok(ENG_T01_C01_U04.stimulus.text.includes(accepted));
    assert.doesNotMatch(ENG_T01_C01_U04.stimulus.text, /\b(he|she)\s+\w+s\b/i);
    const profileSentences = ENG_T01_C01_U04.stimulus.text.match(/[^.!?]+[.!?]/g) ?? [];
    assert.equal(profileSentences.filter((sentence) => sentence.trim().toLowerCase() !== "hi!").length, 6, "The approved stimulus has six profile sentences after its greeting");
    const itemsForLeakCheck = [ENG_T01_C01_U04.stimulus.text, ...items.flatMap((item) => [item.prompt, ...item.options])];
    for (const text of itemsForLeakCheck) assert.doesNotMatch(text, /\b[A-Z][a-z]+\s+(lives|takes|paints|works|likes|has|does)\b|\b(?:he|she)\s+\w+s\b/i);
    assert.ok(items.every((item) => !item.prompt.includes("Maya") && !item.prompt.includes("Chen")), "Prompts must not name the person");
    const ignored = new Set(["i", "a", "an", "the", "of", "my", "for", "to", "in"]);
    const words = (text: string) => (text.toLowerCase().match(/[a-z]+/g) ?? []).filter((word) => !ignored.has(word));
    for (const item of mc) {
      const wrongOptions = item.options.filter((_, index) => index !== Number(item.key));
      const firstWords = new Set(words(wrongOptions[0]));
      assert.ok(!words(wrongOptions[1]).some((word) => firstWords.has(word)), `${item.id} wrong options share a content word`);
    }
    for (const item of items) {
      const promptWords = new Set(words(item.prompt));
      for (const other of items) {
        if (other.id === item.id) continue;
        const keyText = other.skill === "reading-evidence" ? String(other.key) : other.options[Number(other.key)];
        assert.ok(!words(keyText).some((word) => promptWords.has(word)), `${item.id} prompt reveals a key token from ${other.id}`);
      }
    }
    for (const item of items) for (const trap of item.traps) {
      for (const other of items) {
        const keyText = other.skill === "reading-evidence" ? String(other.key) : other.options[Number(other.key)];
        assert.ok(!trap.toLowerCase().includes(keyText.toLowerCase()), `${item.id} trap names another key`);
      }
      assert.doesNotMatch(trap.toLowerCase(), /another profile|different profile|last two lines|camera/);
    }
  });

  it("grades current selections and normalizes evidence punctuation and long forms", () => {
    const answers = ENG_T01_C01_U04.items.map((item) => item.skill === "reading-evidence" ? item.accepted![0] : item.key);
    assert.equal(evaluateEnglishAnswers(ENG_T01_C01_U04, answers).filter((item) => item.correct).length, 5);
    const changed = [...answers];
    changed[0] = ENG_T01_C01_U04.items[0].options.findIndex((_, optionIndex) => optionIndex !== ENG_T01_C01_U04.items[0].key);
    const result = evaluateEnglishAnswers(ENG_T01_C01_U04, changed);
    assert.equal(result[0].correct, false);
    assert.ok(result.slice(1).every((item) => item.correct));
    const evidence = ENG_T01_C01_U04.items.find((item) => item.skill === "reading-evidence")!;
    const accepted = evidence.accepted![0];
    assert.equal(isAcceptedEvidence(`  ${accepted.toUpperCase().replace(/\.$/, "")}  `, evidence.accepted!), true);
    assert.equal(isAcceptedEvidence("I’m from Thailand.", evidence.accepted!), true);
    assert.equal(isAcceptedEvidence("I'm from Thailand .", evidence.accepted!), true);
    assert.equal(isAcceptedEvidence("I am from Thailand.", evidence.accepted!), false);
    assert.equal(isAcceptedEvidence("I'm from Thailand!!", evidence.accepted!), true);
    assert.equal(isAcceptedEvidence("   ", evidence.accepted!), false);
    const evidenceWrong = [...answers];
    evidenceWrong[4] = "I am from Thailand.";
    assert.equal(evaluateEnglishAnswers(ENG_T01_C01_U04, evidenceWrong)[4].feedback, "Copy the words exactly as they are in the profile.");
    assert.equal(isAcceptedEvidence("I live in Bangkok.", evidence.accepted!), false);
  });

  it("keeps bank content out of the client component and limits page props", () => {
    const clientSource = readFileSync("src/components/english/EnglishUnitClient.tsx", "utf8");
    const pageSource = readFileSync("src/app/english/[unit]/page.tsx", "utf8");
    const englishImports = [...clientSource.matchAll(/^import\s+(.*?)\s+from\s+[\"'](@\/lib\/english\/[^\"']+)[\"'];?/gm)];
    assert.ok(englishImports.length > 0);
    assert.ok(englishImports.every(([, clause, source]) => clause.startsWith("type ") && source === "@/lib/english/types"), "Client component may import only types from the English namespace");
    assert.match(pageSource, /<EnglishUnitClient unitCode=\{unit\.code\}\s*\/>/);
    assert.doesNotMatch(pageSource, /key:|traps:|accepted:/);
    for (const item of ENG_T01_C01_U04.items) {
      for (const hidden of [...item.traps, ...(item.accepted ?? [])]) {
        assert.ok(!clientSource.includes(hidden));
        assert.ok(!pageSource.includes(hidden));
      }
    }
  });

  it("returns feedback only from POST and rejects malformed requests", async () => {
    const answers = ENG_T01_C01_U04.items.map((item) => item.skill === "reading-evidence" ? item.accepted![0] : item.key);
    const good = await post({ answers });
    assert.equal(good.status, 200);
    assert.equal(good.headers.get("Cache-Control"), "no-store");
    assert.match(await good.text(), /5 of 5 correct/);
    const invalidBodies = [
      { answers: answers.slice(1) }, { answers, extra: true },
      { answers: ["999", ...answers.slice(1)] }, { answers: ["", ...answers.slice(1)] },
      { answers: [...answers.slice(0, 4), "x".repeat(501)] }, { answers: [3, ...answers.slice(1)] },
      { answers: [...answers.slice(0, 4), ""] }, { answers: [...answers.slice(0, 4), "   "] }, [answers], "answers",
    ];
    for (const body of invalidBodies) {
      const response = await post(body);
      assert.equal(response.status, 400);
      assert.equal(response.headers.get("Cache-Control"), "no-store");
    }
    for (const raw of ["{not json", "null", "42"]) {
      const response = await POST(new Request("http://localhost/api/english/ENG-T01-C01-U04", { method: "POST", headers: { "content-type": "application/json" }, body: raw }), { params: { unit: "ENG-T01-C01-U04" } });
      assert.equal(response.status, 400, `raw body ${raw}`);
    }
    const tooLarge = new Request("http://localhost/api/english/ENG-T01-C01-U04", {
      method: "POST", headers: { "content-type": "application/json" }, body: `${JSON.stringify({ answers })}${" ".repeat(10_240)}`,
    });
    const tooLargeResponse = await POST(tooLarge, { params: { unit: "ENG-T01-C01-U04" } });
    assert.equal(tooLargeResponse.status, 400);
    assert.equal(tooLargeResponse.headers.get("Cache-Control"), "no-store");
    const unknownGet = await GET(new Request("http://localhost/api/english/ENG-T01-C01-U99"), { params: { unit: "ENG-T01-C01-U99" } });
    assert.equal(unknownGet.status, 404);
    assert.equal(unknownGet.headers.get("Cache-Control"), "no-store");
    const unknownPost = await POST(new Request("http://localhost/api/english/ENG-T01-C01-U99", { method: "POST", body: "{}" }), { params: { unit: "ENG-T01-C01-U99" } });
    assert.equal(unknownPost.status, 404);
    assert.equal(unknownPost.headers.get("Cache-Control"), "no-store");
  });

  it("does not classify English codes as math or code and preserves route helpers", () => {
    assert.equal(subjectOf("ENG-T01-C01-U04"), null);
    assert.equal(drillHref("ENG-T01-C01-U04"), "/");
    assert.equal(resolveLandingDrill([{ drillId: "ENG-T01-C01-U04" }]), null);
    assert.equal(subjectOf("DRL-MTH-T01-C04-01"), "math");
    assert.equal(subjectOf("DRL-PRG-T01-C01-U01-01"), "code");
    assert.equal(drillHref("DRL-MTH-T01-C04-01", "Q03"), "/math/DRL-MTH-T01-C04-01?q=Q03");
    assert.equal(drillHref("DRL-PRG-T01-C01-U01-01"), "/code/DRL-PRG-T01-C01-U01-01");
  });
});
