import fs from "node:fs";
import path from "node:path";
import { getProgressDir } from "@/lib/paths";

export const dynamic = "force-dynamic";

/**
 * DEMO ONLY ("DEMO: tree test children, drop before merge"). Answers `{enabled:false}` unless ENGLISH_TREE_DEMO=1.
 * The sample word comes from the gitignored local file `<progress>/_english/demo_word.txt`, else ENGLISH_TREE_DEMO_WORD;
 * it is never part of the repo.
 */
export function GET() {
  const headers = { "Cache-Control": "no-store" };
  if (process.env.ENGLISH_TREE_DEMO !== "1") return Response.json({ enabled: false }, { headers });
  let word = (process.env.ENGLISH_TREE_DEMO_WORD ?? "").trim();
  try {
    const file = path.join(getProgressDir(), "_english", "demo_word.txt");
    if (fs.existsSync(file)) word = fs.readFileSync(file, "utf8").trim().slice(0, 40);
  } catch { /* no local word: the Set children still show, the Word drills group does not */ }
  return Response.json({ enabled: true, ...(word ? { word } : {}) }, { headers });
}
