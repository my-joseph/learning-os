import { NextResponse } from "next/server";
import {
  evaluateProfileReading,
  evaluateProfileWriting,
  getPublicProfileSet,
  isProfileSetKey,
} from "@/lib/englishProfile/serverBank";

const NO_STORE_HEADERS = { "Cache-Control": "no-store" };

const READING_ALLOWED_KEYS = new Set(["set", "skill", "answers", "evidence"]);
const WRITING_ALLOWED_KEYS = new Set(["set", "skill", "draft"]);

function hasOnlyAllowedKeys(obj: Record<string, unknown>, allowed: Set<string>): boolean {
  return Object.keys(obj).every((key) => allowed.has(key));
}

function isValidReadingAnswers(value: unknown): value is number[] {
  return (
    Array.isArray(value) &&
    value.length === 4 &&
    value.every((choice) => typeof choice === "number" && Number.isInteger(choice) && choice >= 0 && choice <= 2)
  );
}

function isValidEvidence(value: unknown): value is string {
  return (
    typeof value === "string" &&
    value.trim().length > 0 &&
    value.length <= 500 &&
    /[a-z]/i.test(value)
  );
}

function isValidDraft(value: unknown): value is string {
  return (
    typeof value === "string" &&
    value.length <= 2000 &&
    value.trim().length > 0 &&
    /[a-z]/i.test(value)
  );
}

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const requestedSet = searchParams.get("set");
  if (requestedSet === null) {
    return NextResponse.json(
      {
        sets: {
          guided: getPublicProfileSet("guided"),
          transfer: getPublicProfileSet("transfer"),
        },
      },
      { headers: NO_STORE_HEADERS },
    );
  }
  if (!isProfileSetKey(requestedSet)) {
    return NextResponse.json(
      { error: "Choose a valid practice set (guided or transfer)." },
      { status: 400, headers: NO_STORE_HEADERS },
    );
  }
  return NextResponse.json(
    { set: getPublicProfileSet(requestedSet) },
    { headers: NO_STORE_HEADERS },
  );
}

export async function POST(request: Request) {
  const badRequest = (error: string) =>
    NextResponse.json({ error }, { status: 400, headers: NO_STORE_HEADERS });

  const input: unknown = await request.json().catch(() => null);
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    return badRequest("Send a JSON object with a practice set and skill.");
  }

  const record = input as Record<string, unknown>;
  if (!isProfileSetKey(record.set)) {
    return badRequest("Choose a valid practice set (guided or transfer).");
  }

  if (record.skill === "reading") {
    if (!hasOnlyAllowedKeys(record, READING_ALLOWED_KEYS)) {
      return badRequest("Unexpected field in reading submission.");
    }
    if (!isValidReadingAnswers(record.answers)) {
      return badRequest("Select one answer (A, B, or C) for all four multiple-choice items.");
    }
    if (!isValidEvidence(record.evidence)) {
      return badRequest("Copy a non-empty sentence from the profile (up to 500 characters).");
    }
    return NextResponse.json(
      { reading: evaluateProfileReading(record.set, record.answers, record.evidence) },
      { headers: NO_STORE_HEADERS },
    );
  }

  if (record.skill === "writing") {
    if (!hasOnlyAllowedKeys(record, WRITING_ALLOWED_KEYS)) {
      return badRequest("Unexpected field in writing submission.");
    }
    if (!isValidDraft(record.draft)) {
      return badRequest("Enter a profile between 1 and 2,000 characters.");
    }
    return NextResponse.json(
      { writing: evaluateProfileWriting(record.draft) },
      { headers: NO_STORE_HEADERS },
    );
  }

  return badRequest("Choose reading or writing.");
}
