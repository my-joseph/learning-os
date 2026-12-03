import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ENG_T01_C01_U04 } from "../src/lib/english/units/ENG-T01-C01-U04";
import { evaluateEnglishAnswers, isAcceptedEvidence } from "../src/lib/english/evaluate";
import { GET, POST } from "../src/app/api/english/[unit]/route";
import { subjectOf, drillHref, resolveLandingDrill } from "../src/lib/routes";

const publicItems = ENG_T01_C01_U04.items.map(({ id, version, skill, stimulusId, prompt, options }) => ({
  id, version, skill, stimulusId, prompt, options,
}));

function post(body: unknown) {
  return POST(new Request("http://localhost/api/english/ENG-T01-C01-U04", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  }), { params: { unit: "ENG-T01-C01-U04" } });
}

describe("English Stage B Unit 4", () => {
  it("keeps the public contract separate from server-only answers", async () => {
    const response = await GET(new Request("http://localhost/api/english/ENG-T01-C01-U04"), {
      params: { unit: "ENG-T01-C01-U04" },
    });
    assert.equal(response.status, 200);
    const body = await response.text();
    for (const item of ENG_T01_C01_U04.items) {
      for (const trap of item.traps) assert.ok(!body.includes(trap));
    }
    const publicBody = JSON.parse(body);
    for (const item of publicBody.items) assert.ok(!("key" in item || "traps" in item || "accepted" in item));
    assert.deepEqual(Object.keys(publicBody.items[0]).sort(), ["id", "options", "prompt", "skill", "stimulusId", "version"]);
  });

  it("meets the content contract", () => {
    const items = ENG_T01_C01_U04.items;
    const mc = items.filter((item) => item.skill === "reading-detail");
    const evidence = items.find((item) => item.skill === "reading-evidence");
    assert.equal(mc.length, 4);
    assert.ok(evidence);
    for (const item of mc) {
      assert.equal(item.options.length, 3);
      assert.equal(new Set(item.options).size, 3);
      assert.equal(item.traps.length, 2);
      const counts = item.options.map((option) => option.trim().split(/\s+/).length);
      assert.ok(Math.max(...counts) - Math.min(...counts) <= 2);
    }
    assert.ok(new Set(mc.map((item) => Number(item.key))).size >= 2);
    assert.ok(evidence?.accepted?.length);
    for (const accepted of evidence.accepted ?? []) assert.ok(ENG_T01_C01_U04.stimulus.text.includes(accepted));
    assert.doesNotMatch(ENG_T01_C01_U04.stimulus.text, /\b(he|she)\s+\w+s\b/i);
    assert.ok((ENG_T01_C01_U04.stimulus.text.match(/[.!?](?:\s|$)/g) ?? []).length <= 6);
    assert.notEqual(ENG_T01_C01_U04.stimulus.text, "Hi! I'm Lucas Reyes. I'm from Chile. I'm a teacher in Santiago. I paint pictures of the sea. My email address is lucas.reyes@example.com.");
    for (let index = 0; index < items.length; index += 1) {
      const item = items[index];
      for (const trap of item.traps) {
        for (let other = 0; other < items.length; other += 1) {
          const keyText = items[other].skill === "reading-evidence" ? String(items[other].key) : items[other].options[Number(items[other].key)];
          if (other !== index) assert.ok(!trap.toLowerCase().includes(keyText.toLowerCase()));
        }
      }
    }
  });

  it("grades current selections, including flexible evidence punctuation", () => {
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
    assert.equal(isAcceptedEvidence("I live in Bangkok.", evidence.accepted!), false);
  });

  it("returns feedback only from POST and rejects malformed requests", async () => {
    const answers = ENG_T01_C01_U04.items.map((item) => item.skill === "reading-evidence" ? item.accepted![0] : item.key);
    const good = await post({ answers });
    assert.equal(good.status, 200);
    assert.match(await good.text(), /5 of 5 correct/);
    const invalidBodies = [
      { answers: answers.slice(1) },
      { answers, extra: true },
      { answers: ["999", ...answers.slice(1)] },
      { answers: ["", ...answers.slice(1)] },
      { answers: [...answers.slice(0, 4), "x".repeat(501)] },
      { answers: [3, ...answers.slice(1)] },
    ];
    for (const body of invalidBodies) assert.equal((await post(body)).status, 400);
    const tooLarge = new Request("http://localhost/api/english/ENG-T01-C01-U04", {
      method: "POST", headers: { "content-type": "application/json" }, body: `{"answers":["${"x".repeat(10_240)}"]}`,
    });
    assert.equal((await POST(tooLarge, { params: { unit: "ENG-T01-C01-U04" } })).status, 400);
    assert.equal((await GET(new Request("http://localhost/api/english/ENG-T01-C01-U99"), { params: { unit: "ENG-T01-C01-U99" } })).status, 404);
    assert.equal((await POST(new Request("http://localhost/api/english/ENG-T01-C01-U99", { method: "POST", body: "{}" }), { params: { unit: "ENG-T01-C01-U99" } })).status, 404);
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
