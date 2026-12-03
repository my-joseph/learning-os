import { NextResponse } from "next/server";
import { sets } from "@/app/english/email-introductions/sets";

const rubric = {
  guided: {
    purpose: /\b(visit|see|attend|go to|come to|check out)\b.*\b(garden|club)\b/,
    detail: /\b(after lunch|following lunch|once lunch (is|was) (over|finished))\b/,
    proof: "Could I visit the garden club this Friday?",
    connection: /\b(lila)\b.*\b(class|classmate|study|studies|school)\b|\b(class|classmate|study|studies|school)\b.*\b(lila)\b/,
    request: /\b(visit|attend|come to|go to|join)\b.*\b(library|club)\b/,
    recipient: "sen",
    connectionTip: "Explain how you know the person you have in common.",
    requestTip: "Ask the recipient directly about visiting the club.",
  },
  transfer: {
    purpose: /\b(borrow|lend|loan|use)\b.*\bcamera\b|\bcamera\b.*\b(borrow|lend|loan)\b/,
    detail: /^(?:(?:it|leo|he) (?:should|must|can) (?:return it|be returned) )?(?:(?:on|by|next) )?monday$/,
    proof: "Could I borrow a camera for our school fair?",
    connection: /\bomar\b.*\bart\b|\bart\b.*\bomar\b/,
    request: /\b(help|volunteer|give a hand|lend a hand|assist)\b.*\bfair\b|\bfair\b.*\b(help|volunteer|assist)\b/,
    recipient: "cole",
    connectionTip: "Explain where you know the person you have in common from.",
    requestTip: "Ask the recipient directly if you can help at the fair.",
  },
};

function normalize(text: string) {
  return text.toLowerCase().replace(/[’]/g, "'").replace(/[^a-z0-9' ]/g, " ").replace(/ +/g, " ").trim();
}

function answers(value: unknown): value is string[] {
  return Array.isArray(value) && value.length === 3 &&
    value.every((answer) => typeof answer === "string" && answer.length <= 500 && /[a-z]/i.test(answer));
}

function evaluateReading(key: keyof typeof rubric, [purpose, detail, evidence]: string[]) {
  const anchor = rubric[key];
  const quote = normalize(evidence);
  const hasEvidence = quote.length > 0 && ` ${normalize(anchor.proof)} `.includes(` ${quote} `) && anchor.purpose.test(quote);
  return [
    { criterion: "Purpose", met: anchor.purpose.test(normalize(purpose)), correction: "State what the sender wants from the recipient." },
    { criterion: "Detail", met: anchor.detail.test(normalize(detail)), correction: "Recheck the timing in the email." },
    { criterion: "Evidence", met: hasEvidence, correction: "Quote the words in the email that express the request." },
  ];
}

function evaluateWriting(key: keyof typeof rubric, draft: string) {
  const anchor = rubric[key];
  const lines = draft.split(/\n/).map((line) => line.trim()).filter(Boolean);
  const clauses = lines.flatMap((line) => line.split(/(?<=[.!?])\s+/));
  const introduction = clauses.find((line) => /\b(?:my name is|i am|i['’]m|this is)\s+(?!a\b|an\b|the\b|not\b|here\b|writing\b)[a-z]+/i.test(line));
  const connection = clauses.find((line) => anchor.connection.test(normalize(line)));
  const request = clauses.find((line) => anchor.request.test(normalize(line)) &&
    /\b(could|can|may|would|please|is it possible|i'd like|i would like|i hope)\b/i.test(line));
  const greeting = lines.findIndex((line) => new RegExp(`^(dear|hello|hi|good (morning|afternoon))\\b.*\\b${anchor.recipient}\\b`, "i").test(line));
  const closing = lines.findIndex((line) => /^(thanks|thank you|kind regards|regards|best|sincerely|all the best)\b[^.!?]*$/i.test(line));
  const organised = greeting >= 0 && closing > greeting + 1 && closing < lines.length - 1;
  const lowercaseI = clauses.find((line) => /(?:^|\s)i(?:['’]m)?\b/.test(line));
  const content = [introduction, connection, request].filter(Boolean).length;
  const clearLanguage = clauses.some((line) => /\b(?:i|we|your|my|could|can|may)\b/i.test(line) &&
    /\b(?:am|is|are|study|know|met|take|go|help|volunteer|visit|attend|assist)\b/i.test(normalize(line)) &&
    normalize(line).split(" ").length >= 4);
  const evidence = (lowercaseI ?? request ?? connection ?? introduction ?? lines[0]).slice(0, 220);
  return {
    content,
    organisation: Number(organised),
    language: Number(clearLanguage),
    evidence,
    correction: !introduction ? "Introduce yourself with your fictional name."
      : !connection ? anchor.connectionTip
      : !request ? anchor.requestTip
      : !organised ? "Add a greeting for the recipient and sign your name on a new line after the closing."
      : lowercaseI ? "Capitalize the pronoun I in your email."
      : "Make the subject line more specific about what you are asking for.",
  };
}

export async function POST(request: Request) {
  const headers = { "Cache-Control": "no-store" };
  const input = await request.json().catch(() => null);
  if (!input || (input.set !== "guided" && input.set !== "transfer")) {
    return NextResponse.json({ error: "Choose a practice set." }, { status: 400, headers });
  }
  const key: keyof typeof sets = input.set;
  if (input.skill === "reading" && answers(input.answers)) {
    return NextResponse.json({ reading: evaluateReading(key, input.answers) }, { headers });
  }
  if (input.skill === "writing" && typeof input.draft === "string" && input.draft.length <= 2500 &&
    (input.draft.match(/[a-z]+/gi)?.length ?? 0) >= 4) {
    return NextResponse.json({ writing: evaluateWriting(key, input.draft) }, { headers });
  }
  return NextResponse.json({ error: "Complete the reading answers or enter an email of at least four words." }, { status: 400, headers });
}
