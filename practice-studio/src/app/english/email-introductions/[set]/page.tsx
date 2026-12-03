import Link from "next/link";
import { notFound } from "next/navigation";
import { FormattedText } from "@/components/FormattedText";
import { Heading } from "@/components/ui/Heading";
import { Button } from "@/components/ui/shadcn/Button";
import { sets } from "../sets";
import { EmailPractice } from "./EmailPractice";

export default function EnglishEmailPage({ params }: { params: { set: string } }) {
  const key = params.set;
  if (key !== "guided" && key !== "transfer") notFound();
  const set = sets[key];

  return (
    <main className="mx-auto max-w-3xl space-y-space-6 px-space-4 py-space-8 text-foreground">
      <header className="space-y-space-2">
        <Button asChild variant="exampleBack" size="exampleBack">
          <Link href="/" prefetch={false}>Back to Practice Studio</Link>
        </Button>
        <Heading className="text-2xl">Email Introductions</Heading>
        <p className="text-foreground-secondary">English A2 · Connections</p>
      </header>
      <nav aria-label="Practice sets" className="flex flex-wrap gap-space-2">
        {(["guided", "transfer"] as const).map((option) => (
          <Button key={option} asChild size="resultAction" variant={key === option ? "resultPrimary" : "resultOutline"}>
            <Link href={option === "guided" ? "/english/email-introductions/guided" : "/english/email-introductions/transfer"}
              prefetch={false} aria-current={key === option ? "page" : undefined}>
              <FormattedText text={sets[option].title} />
            </Link>
          </Button>
        ))}
      </nav>
      <p className="text-sm text-foreground-secondary">Local demo. Use fictional details. Refreshing or switching sets clears your work.</p>
      {set.guidance && <FormattedText text={set.guidance} block />}
      <EmailPractice key={key} set={key} passage={set.passage} detail={set.detail} writing={set.writing} />
    </main>
  );
}
