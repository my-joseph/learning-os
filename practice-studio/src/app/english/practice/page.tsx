import { PracticeSessionClient } from "@/components/english/PracticeSessionClient";

export const dynamic = "force-dynamic";

const UNIT = /^ENG-T\d{2}-C\d{2}-U\d{2}$/;

export default function EnglishPracticePage({ searchParams }: { searchParams?: { unit?: string | string[] } }) {
  const unit = typeof searchParams?.unit === "string" && UNIT.test(searchParams.unit) ? searchParams.unit : undefined;
  // `key` starts a fresh practice screen when the learner picks another unit in the sidebar.
  return <PracticeSessionClient key={unit ?? "any"} initialUnit={unit} />;
}
