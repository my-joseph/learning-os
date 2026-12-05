import { SentenceSessionClient } from "@/components/english/SentenceSessionClient";

export const dynamic = "force-dynamic";

export default function EnglishSentencesPage({
  searchParams,
}: {
  searchParams: { from?: string };
}) {
  return <SentenceSessionClient fromWords={searchParams.from === "words"} />;
}
