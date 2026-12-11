import assert from "node:assert/strict";
import path from "node:path";
import { it } from "node:test";
import { GET } from "../src/app/api/english/curriculum/route";

it("GET /api/english/curriculum lists the real English titles and unit pages, with no ids or answers", async () => {
  process.env.LEARNINGOS_ROOT = path.resolve(process.cwd(), "..");
  const response = GET();
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("Cache-Control"), "no-store");
  const body = await response.json() as { topics: Array<{ code: string; chapters: Array<{ code: string; units: Array<{ code: string; title: string }> }> }>; pages: string[] };
  assert.ok(body.topics.length >= 1);
  const unit = body.topics.flatMap((t) => t.chapters).flatMap((c) => c.units).find((u) => u.code === "ENG-T01-C01-U04");
  assert.equal(unit?.title, "Write a profile");
  assert.deepEqual(body.pages, ["ENG-T01-C01-U04"]);
  const text = JSON.stringify(body);
  for (const name of ["answerIndex", "answerText", "acceptedAnswers", "explanation", "trapTag", "42b3818f"]) assert.equal(text.includes(name), false, name);
  assert.deepEqual(Object.keys(body).sort(), ["pages", "topics"]);
});
