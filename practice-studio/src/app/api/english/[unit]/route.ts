import { evaluateEnglishUnit, publicEnglishUnit } from "@/lib/english/evaluate";
import { ENG_T01_C01_U04 } from "@/lib/english/units/ENG-T01-C01-U04";
import type { EnglishServerUnit } from "@/lib/english/types";

const UNITS: Record<string, EnglishServerUnit> = { [ENG_T01_C01_U04.code]: ENG_T01_C01_U04 };
const MAX_BODY_BYTES = 10 * 1024;

function getUnit(code: string): EnglishServerUnit | null {
  return Object.hasOwn(UNITS, code) ? UNITS[code] : null;
}

export async function GET(_request: Request, context: { params: { unit: string } }) {
  const unit = getUnit(context.params.unit);
  if (!unit) return Response.json({ error: "Unit not found." }, { status: 404, headers: { "Cache-Control": "no-store" } });
  return Response.json(publicEnglishUnit(unit), { headers: { "Cache-Control": "no-store" } });
}

export async function POST(request: Request, context: { params: { unit: string } }) {
  const unit = getUnit(context.params.unit);
  if (!unit) return Response.json({ error: "Unit not found." }, { status: 404, headers: { "Cache-Control": "no-store" } });
  const length = Number(request.headers.get("content-length") ?? 0);
  if (length > MAX_BODY_BYTES) return Response.json({ error: "Invalid answers." }, { status: 400 });

  let raw: string;
  try {
    raw = await request.text();
  } catch {
    return Response.json({ error: "Invalid answers." }, { status: 400 });
  }
  if (new TextEncoder().encode(raw).byteLength > MAX_BODY_BYTES) return Response.json({ error: "Invalid answers." }, { status: 400 });

  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return Response.json({ error: "Invalid answers." }, { status: 400 });
  }
  if (!body || typeof body !== "object" || Array.isArray(body) || Object.keys(body).length !== 1 || !("answers" in body)) {
    return Response.json({ error: "Invalid answers." }, { status: 400 });
  }
  const answers = (body as { answers?: unknown }).answers;
  if (!Array.isArray(answers) || answers.length !== unit.items.length) {
    return Response.json({ error: "Invalid answers." }, { status: 400 });
  }
  for (let index = 0; index < answers.length; index += 1) {
    const answer = answers[index];
    const item = unit.items[index];
    if (item.skill === "reading-evidence") {
      if (typeof answer !== "string" || answer.trim().length === 0 || answer.length > 500) {
        return Response.json({ error: "Invalid answers." }, { status: 400 });
      }
    } else if (typeof answer !== "number" || !Number.isInteger(answer) || answer < 0 || answer >= item.options.length) {
      return Response.json({ error: "Invalid answers." }, { status: 400 });
    }
  }

  return Response.json(evaluateEnglishUnit(unit, answers), { headers: { "Cache-Control": "no-store" } });
}
