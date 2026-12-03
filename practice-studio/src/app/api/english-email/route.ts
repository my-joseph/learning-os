import { NextResponse } from "next/server";
import type { EmailSet } from "@/app/english/email-introductions/sets";

const equipment = "(?:it|(?:the )?(?:camera|equipment))";
const returnAction = `(?:(?:return|bring back|give back) ${equipment}|(?:bring|give) ${equipment} back)`;
const returnBySender = `(?:he|leo) (?:(?:should|must|can|will|has to|needs to) )?${returnAction}`;
const equipmentDue = `${equipment} (?:(?:(?:should|must|can|will) be|is to be|has to be|needs to be) (?:returned|brought back|given back)|is due back)`;

const rubric = {
  guided: {
    purpose: /^(?:visit|see|attend|go to|come to|check out) (?:the |her |your )?garden(?:ing)? club(?: (?:this |on )?friday)?$/,
    detail: /^(?:(?:she|mina) (?:can |could |will )?(?:arrive|get there|come)(?: there)? )?(?:(?:after|following) (?:her |the )?(?:lunch(?:time| break)?|midday meal)|(?:after|once) (?:she|mina) (?:eats|has(?: eaten| finished)?|finishes) lunch|(?:after|once|when) (?:the )?lunch(?: break)? (?:ends|finishes|(?:is|was) (?:over|finished)))$/,
    proof: "Could I visit the garden club this Friday?",
    connection: /\b(lila)\b.*\b(class|classmate|study|studies|school)\b|\b(class|classmate|study|studies|school)\b.*\b(lila)\b/,
    request: /\b(visit|attend|come to|go to|join)\b.*\b(library|club)\b/,
    subjectTopic: /\b(?:library club|(?:library|club) visit|visit(?:ing)? (?:the )?(?:library|club))\b/,
    recipient: "sen",
    connectionTip: "Explain how you know the person you have in common.",
    requestTip: "Ask the recipient directly about visiting the club.",
  },
  transfer: {
    purpose: /^borrow (?:a |the |some |your )?(?:camera|equipment)(?: for (?:(?:the|his|their|our) )?(?:school )?fair)?$/,
    detail: new RegExp(`^(?:(?:${returnBySender}|${equipmentDue}) )?(?:(?:on|by) )?(?:next )?monday$`),
    proof: "Could I borrow a camera for our school fair?",
    connection: /\bomar\b.*\bart\b|\bart\b.*\bomar\b/,
    request: /\b(help|volunteer|give a hand|lend a hand|assist)\b.*\bfair\b|\bfair\b.*\b(help|volunteer|assist)\b/,
    subjectTopic: /\b(?:school fair|(?:help(?:ing)?|volunteer(?:ing)?|assist(?:ing)?) (?:at|with|for) (?:the )?fair|fair (?:help|volunteer(?:ing)?|assistance))\b/,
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

// A purpose can be a short phrase or a reported request about that phrase.
const purposeLead = /^(?:(?:mina|leo|she|he|the sender) (?:(?:is |was )?(?:writing|emailing) (?:in order )?to |(?:wants?|would like|hopes?|plans?) to |(?:is |was )?(?:ask(?:s|ed|ing)|request(?:s|ed|ing)) (?:(?:the (?:recipient|coordinator|organiser|organizer)|mr neri|ms ortiz) )?(?:for permission to |to |(?:if|whether) (?:she|he|they) (?:can|could|may) )?)|(?:to |(?:could|can|may) i ))/;
const negation = /\b(?:no|not|never|cannot|without)\b|n't\b/;

function matchesPurpose(pattern: RegExp, text: string) {
  return !negation.test(text) && pattern.test(text.replace(purposeLead, ""));
}

function evaluateReading(key: EmailSet, [purpose, detail, evidence]: string[]) {
  const anchor = rubric[key];
  const quote = normalize(evidence);
  const hasEvidence = quote.length > 0 && ` ${normalize(anchor.proof)} `.includes(` ${quote} `) && matchesPurpose(anchor.purpose, quote);
  return [
    { criterion: "Purpose", met: matchesPurpose(anchor.purpose, normalize(purpose)), correction: "State what the sender wants from the recipient." },
    { criterion: "Detail", met: anchor.detail.test(normalize(detail)), correction: "Recheck the timing in the email." },
    { criterion: "Evidence", met: hasEvidence, correction: "Quote the words in the email that express the request." },
  ];
}

function evaluateWriting(key: EmailSet, draft: string) {
  const anchor = rubric[key];
  const lines = draft.split(/\n/).map((line) => line.trim()).filter(Boolean);
  const subject = lines[0]?.match(/^subject\s*:\s*(.*)$/i);
  const bodyLines = subject ? lines.slice(1) : lines;
  const specificSubject = subject && anchor.subjectTopic.test(normalize(subject[1]));
  const clauses = bodyLines.flatMap((line) => line.split(/(?<=[.!?])\s+/));
  const introduction = clauses.find((line) => /\b(?:my name is|i am|i['’]m|this is)\s+(?!a\b|an\b|the\b|not\b|here\b|writing\b)[a-z]+/i.test(line));
  const connection = clauses.find((line) => anchor.connection.test(normalize(line)));
  const requestClauses = clauses.filter((line) => anchor.request.test(normalize(line)));
  const request = requestClauses.find((line) =>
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
      : !specificSubject ? "Use a subject line that names what you are asking about."
      : requestClauses.length > 1 ? "Keep the clearest request and remove any sentence that repeats it."
      : "Read your email aloud and shorten any sentence that is hard to say in one breath.",
  };
}

export async function POST(request: Request) {
  const headers = { "Cache-Control": "no-store" };
  const input = await request.json().catch(() => null);
  const badRequest = (error: string) => NextResponse.json({ error }, { status: 400, headers });
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    return badRequest("Send a JSON object with a practice set and skill.");
  }
  if (input.set !== "guided" && input.set !== "transfer") {
    return badRequest("Choose a practice set.");
  }
  const key: EmailSet = input.set;
  if (input.skill === "reading") {
    if (!answers(input.answers)) return badRequest("Enter all three reading answers (up to 500 characters each).");
    return NextResponse.json({ reading: evaluateReading(key, input.answers) }, { headers });
  }
  if (input.skill === "writing") {
    if (typeof input.draft !== "string" || input.draft.length > 2500 ||
      (input.draft.match(/[a-z]+/gi)?.length ?? 0) < 4) {
      return badRequest("Enter an email of at least four words and up to 2,500 characters.");
    }
    return NextResponse.json({ writing: evaluateWriting(key, input.draft) }, { headers });
  }
  return badRequest("Choose reading or writing.");
}
