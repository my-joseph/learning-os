import { evaluateEnglishUnit, publicEnglishUnit } from "@/lib/english/evaluate";
import { getEnglishUnit } from "@/lib/english/units";

const MAX_BODY_BYTES = 10 * 1024;
const jsonNoStore = (body: unknown, status = 200) => Response.json(body, { status, headers: { "Cache-Control": "no-store" } });

export async function GET(_request: Request, context: { params: { unit: string } }) {
  const unit = getEnglishUnit(context.params.unit);
  if (!unit) return jsonNoStore({ error: "Unit not found." }, 404);
  return jsonNoStore(publicEnglishUnit(unit));
}

export async function POST(request: Request, context: { params: { unit: string } }) {
  const unit = getEnglishUnit(context.params.unit);
  if (!unit) return jsonNoStore({ error: "Unit not found." }, 404);
  const length = Number(request.headers.get("content-length") ?? 0);
  if (length > MAX_BODY_BYTES) return jsonNoStore({ error: "Invalid answers." }, 400);

  let raw: string;
  try {
    raw = await request.text();
  } catch {
    return jsonNoStore({ error: "Invalid answers." }, 400);
  }
  if (new TextEncoder().encode(raw).byteLength > MAX_BODY_BYTES) return jsonNoStore({ error: "Invalid answers." }, 400);

  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return jsonNoStore({ error: "Invalid answers." }, 400);
  }
  if (!body || typeof body !== "object" || Array.isArray(body) || Object.keys(body).length !== 1 || !("answers" in body)) {
    return jsonNoStore({ error: "Invalid answers." }, 400);
  }
  const answers = (body as { answers?: unknown }).answers;
  if (!Array.isArray(answers) || answers.length !== unit.items.length) {
    return jsonNoStore({ error: "Invalid answers." }, 400);
  }
  for (let index = 0; index < answers.length; index += 1) {
    const answer = answers[index];
    const item = unit.items[index];
    if (item.skill === "reading-evidence") {
      if (typeof answer !== "string" || answer.trim().length === 0 || answer.length > 500) {
        return jsonNoStore({ error: "Invalid answers." }, 400);
      }
    } else if (typeof answer !== "number" || !Number.isInteger(answer) || answer < 0 || answer >= item.options.length) {
      return jsonNoStore({ error: "Invalid answers." }, 400);
    }
  }

  return jsonNoStore(evaluateEnglishUnit(unit, answers));
}
