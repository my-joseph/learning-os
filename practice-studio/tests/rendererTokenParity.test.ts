/**
 * Studio side of the shared prose-token fixture (../tests/data/renderer_token_parity.json).
 * The Python side is tests/test_renderer_token_parity.py.
 * Run: npx tsx tests/rendererTokenParity.test.ts
 */
import fs from "node:fs";
import path from "node:path";
import { splitInline } from "../src/lib/mathText";

interface ParityCase {
  name: string;
  text: string;
  segments: string[];
}

const fixture = path.resolve(process.cwd(), "..", "tests", "data", "renderer_token_parity.json");
const cases: ParityCase[] = JSON.parse(fs.readFileSync(fixture, "utf8")).cases;

if (cases.length < 30) throw new Error(`FAIL: fixture has only ${cases.length} cases`);
for (const c of cases) {
  const actual = splitInline(c.text);
  if (actual.join("") !== c.text) throw new Error(`FAIL: ${c.name} loses text`);
  if (JSON.stringify(actual) !== JSON.stringify(c.segments)) {
    throw new Error(`FAIL: ${c.name}: ${JSON.stringify(actual)} != ${JSON.stringify(c.segments)}`);
  }
}
console.log(`rendererTokenParity tests passed (${cases.length} cases)`);
