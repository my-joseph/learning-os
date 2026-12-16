import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { computeSafePlaceholder } from "../src/lib/redact";
import { parseMathPlaceholder, type MathPlaceholderClassification } from "../src/lib/mathPlaceholder";

type Item = Record<string, unknown>;
const root = path.resolve(process.cwd(), "..");
const snapshotPath = path.join(process.cwd(), "tests/data/math_placeholder_corpus_classifications.json");
const files: string[] = [];
function walk(dir: string) {
  if (!fs.existsSync(dir)) return;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full);
    else if (entry.name.endsWith(".json") && /(?:^|\/)(?:MTH|PHY)-/.test(full)) files.push(full);
  }
}
walk(path.join(root, "drills/data"));
walk(path.join(root, "drills/variants"));

const rows: Record<string, { mathlive: MathPlaceholderClassification; plain: MathPlaceholderClassification }> = {};
for (const file of files) {
  const parsed = JSON.parse(fs.readFileSync(file, "utf8")) as { drillId?: string; problems?: Item[]; variants?: Item[] };
  const items = [...(parsed.problems || []), ...(parsed.variants || [])];
  for (const item of items) {
    const id = `${path.basename(file, ".json")}:${String(item.id || item.variantId || items.indexOf(item))}`;
    const placeholder = computeSafePlaceholder(item, /^PHY-/.test(String(parsed.drillId || "")) ? "MATH" : "MATH");
    const mathlive = parseMathPlaceholder(placeholder, { mode: "mathlive" });
    const plain = parseMathPlaceholder(placeholder, { mode: "plain" });
    rows[id] = { mathlive: mathlive.classification, plain: plain.classification };
  }
}
const actual = { version: 1, items: rows };
if (process.env.UPDATE_MATH_PLACEHOLDER_SNAPSHOT === "1") {
  fs.writeFileSync(snapshotPath, `${JSON.stringify(actual, null, 2)}\n`);
}
const expected = JSON.parse(fs.readFileSync(snapshotPath, "utf8"));
assert.deepEqual(actual, expected);
for (const value of Object.values(rows)) assert.notEqual(value.mathlive, "fallback-malformed");
for (const value of Object.values(rows)) assert.notEqual(value.plain, "fallback-malformed");
console.log(`mathPlaceholder corpus passed: ${Object.keys(rows).length} items`);
