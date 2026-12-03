import { NextResponse } from "next/server";
import { evaluateAssessmentSubmission, validateSubmissionPayload } from "@/lib/englishAssessment/evaluate";
import { getPublicAssessmentForm, isAssessmentFormId } from "@/lib/englishAssessment/serverBank";

const NO_STORE_HEADERS = { "Cache-Control": "no-store" } as const;

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const form = searchParams.get("form");
  if (!isAssessmentFormId(form)) {
    return NextResponse.json(
      { error: "Choose assessment form 'pre' or 'post'." },
      { status: 400, headers: NO_STORE_HEADERS },
    );
  }
  return NextResponse.json(
    { form: getPublicAssessmentForm(form) },
    { headers: NO_STORE_HEADERS },
  );
}

export async function POST(request: Request) {
  const input = await request.json().catch(() => null);
  const validation = validateSubmissionPayload(input);
  if (!validation.ok) {
    return NextResponse.json(
      { error: validation.error },
      { status: 400, headers: NO_STORE_HEADERS },
    );
  }

  const evaluation = evaluateAssessmentSubmission(
    validation.form,
    validation.readingAnswers,
    validation.writingText,
  );
  return NextResponse.json(evaluation, { headers: NO_STORE_HEADERS });
}
