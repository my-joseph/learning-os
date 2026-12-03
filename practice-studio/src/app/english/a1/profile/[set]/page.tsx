import React from "react";
import Link from "next/link";
import { notFound } from "next/navigation";
import { FormattedText } from "@/components/FormattedText";
import { Heading } from "@/components/ui/Heading";
import { Button } from "@/components/ui/shadcn/Button";
import { getPublicProfileSet, isProfileSetKey } from "@/lib/englishProfile/serverBank";
import { ProfilePractice } from "./ProfilePractice";

export default function EnglishProfilePage({ params }: { params: { set: string } }) {
  const key = params.set;
  if (!isProfileSetKey(key)) notFound();

  const publicSet = getPublicProfileSet(key);
  const setLabels = {
    guided: "Practice with hints",
    transfer: "Practice without hints",
  } as const;

  return (
    <main className="mx-auto max-w-3xl space-y-space-6 px-space-4 py-space-8 text-foreground">
      <header className="space-y-space-2">
        <Button asChild variant="exampleBack" size="exampleBack">
          <Link href="/" prefetch={false}>
            Back to Practice Studio
          </Link>
        </Button>
        <Heading className="text-2xl">Write a Profile</Heading>
        <p className="text-foreground-secondary">English A1 · Chapter 1 · Unit 4</p>
      </header>

      <nav aria-label="Practice sets" className="flex flex-wrap gap-space-2">
        {(["guided", "transfer"] as const).map((option) => (
          <Button
            key={option}
            asChild
            size="resultAction"
            variant={key === option ? "resultPrimary" : "resultOutline"}
          >
            <Link
              href={`/english/a1/profile/${option}`}
              prefetch={false}
              aria-current={key === option ? "page" : undefined}
            >
              {setLabels[option]}
            </Link>
          </Button>
        ))}
      </nav>

      <p className="text-sm text-foreground-secondary">
        These are demo checks on your computer. Use details that are not real. If you refresh the page or change sets, your work is lost.
      </p>

      {publicSet.guidance && <FormattedText text={publicSet.guidance} block />}

      <ProfilePractice key={key} publicSet={publicSet} />
    </main>
  );
}
