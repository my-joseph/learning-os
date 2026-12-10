import { PracticeSessionClient } from "@/components/english/PracticeSessionClient";
import { parseReviewParam } from "@/lib/english/reviewTarget";
import { parsePracticeParams } from "@/lib/english/practiceTarget";

export const dynamic = "force-dynamic";

type Query = { unit?: string | string[]; channel?: string | string[]; review?: string | string[] };

export default function EnglishPracticePage({ searchParams }: { searchParams?: Query }) {
  // Both values are allowlisted: a bad unit drops both, a bad channel is dropped on its own. Nothing else is read.
  const { unit, channel } = parsePracticeParams(searchParams?.unit, searchParams?.channel);
  // `?review=reading|writing` runs the review practice instead of a unit; any other value is ignored.
  const review = parseReviewParam(searchParams?.review);
  if (review) return <PracticeSessionClient key={`review|${review}`} review={review} />;
  // `key` starts a fresh practice screen when the learner picks another unit or skill in the sidebar.
  return <PracticeSessionClient key={`${unit ?? "any"}|${channel ?? "any"}`} unit={unit} channel={channel} />;
}
