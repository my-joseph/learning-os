import React from "react";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Heading } from "@/components/ui/Heading";
import { Button } from "@/components/ui/shadcn/Button";
import { getPublicAssessmentForm, isAssessmentFormId } from "@/lib/englishAssessment/serverBank";
import { ConnectionsAssessment } from "./ConnectionsAssessment";

const FORM_LABELS = {
  pre: "Pre-assessment",
  post: "Post-assessment",
} as const;

export default function ConnectionsAssessmentPage({ params }: { params: { form: string } }) {
  const formId = params.form;
  if (!isAssessmentFormId(formId)) notFound();
  const publicForm = getPublicAssessmentForm(formId);

  return (
    <main className="mx-auto max-w-3xl space-y-space-6 px-space-4 py-space-8 text-foreground">
      <header className="space-y-space-2">
        <Button asChild variant="exampleBack" size="exampleBack">
          <Link href="/" prefetch={false}>Back to Practice Studio</Link>
        </Button>
        <Heading className="text-2xl">{publicForm.title}</Heading>
        <p className="text-foreground-secondary">{publicForm.subtitle}</p>
      </header>
      <nav aria-label="Assessment forms" className="flex flex-wrap gap-space-2">
        {(["pre", "post"] as const).map((option) => (
          <Button
            key={option}
            asChild
            size="resultAction"
            variant={formId === option ? "resultPrimary" : "resultOutline"}
          >
            <Link
              href={`/english/assessment/connections/${option}`}
              prefetch={false}
              aria-current={formId === option ? "page" : undefined}
            >
              {FORM_LABELS[option]}
            </Link>
          </Button>
        ))}
      </nav>
      <p className="text-sm text-foreground-secondary">{publicForm.instructions}</p>
      <ConnectionsAssessment key={formId} form={publicForm} />
    </main>
  );
}
