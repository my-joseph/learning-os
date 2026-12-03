"use client";

import { useState, type FormEvent } from "react";
import { FormattedText } from "@/components/FormattedText";
import { Heading } from "@/components/ui/Heading";
import { Button } from "@/components/ui/shadcn/Button";
import { Card } from "@/components/ui/shadcn/Card";
import { Textarea } from "@/components/ui/shadcn/Textarea";
import type { EmailSet } from "../sets";

type Reading = { criterion: string; met: boolean; correction: string }[];
type Writing = { content: number; organisation: number; language: number; evidence: string; correction: string };
type Submission = { draft: string; feedback: Writing };
type Skill = "reading" | "writing";

export function EmailPractice({ set, passage, detail, writing }: {
  set: EmailSet; passage: string; detail: string; writing: string;
}) {
  const [reading, setReading] = useState<Reading>();
  const [draft, setDraft] = useState("");
  const [first, setFirst] = useState<Submission>();
  const [revision, setRevision] = useState<Submission>();
  const [pending, setPending] = useState<Skill>();
  const [error, setError] = useState<{ skill: Skill; message: string }>();
  const questions = ["Why is the sender writing?", detail, "Quote words from the email that support your answer about the purpose."];

  async function submit(event: FormEvent<HTMLFormElement>, skill: Skill) {
    event.preventDefault();
    if (pending) return;
    const fields = new FormData(event.currentTarget);
    const submittedDraft = draft.trim();
    const payload = skill === "reading"
      ? { answers: questions.map((_, index) => fields.get(`answer-${index}`)) }
      : { draft: submittedDraft };
    setPending(skill);
    setError(undefined);
    try {
      const response = await fetch("/api/english-email", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ set, skill, ...payload }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error ?? "Feedback is unavailable. Try again.");
      if (skill === "reading") setReading(data.reading);
      else if (first) setRevision({ draft: submittedDraft, feedback: data.writing });
      else setFirst({ draft: submittedDraft, feedback: data.writing });
    } catch (cause) {
      setError({ skill, message: cause instanceof Error ? cause.message : "Feedback is unavailable. Try again." });
    } finally {
      setPending(undefined);
    }
  }

  return (
    <div className="space-y-space-6">
      <Card variant="assistPanel" asChild>
        <section aria-labelledby="reading-title" className="space-y-space-4">
          <Heading variant="section" id="reading-title">Reading</Heading>
          <FormattedText text={passage} block className="rounded-lg border border-border bg-surface-raised p-space-4" />
          <form onSubmit={(event) => submit(event, "reading")} className="space-y-space-3">
            {questions.map((question, index) => (
              <label key={question} className="block space-y-space-1">
                <FormattedText text={question} />
                <Textarea name={`answer-${index}`} rows={2} maxLength={500} required readOnly={pending === "reading"} />
              </label>
            ))}
            <Button type="submit" variant="resultPrimary" size="resultAction" disabled={!!pending}>
              {pending === "reading" ? "Checking reading…" : "Submit reading"}
            </Button>
            {error?.skill === "reading" && <p role="alert"><FormattedText text={error.message} /></p>}
          </form>
          {reading && (
            <div role="status" className="space-y-space-2">
              <p className="font-semibold">Demo reading feedback · {reading.filter((item) => item.met).length}/3</p>
              <ul className="space-y-space-1">
                {reading.map(({ criterion, met, correction }) => (
                  <li key={criterion}><FormattedText text={`${criterion} · ${met ? "Met" : correction}`} /></li>
                ))}
              </ul>
            </div>
          )}
        </section>
      </Card>
      <Card variant="assistPanel" asChild>
        <section aria-labelledby="writing-title" className="space-y-space-4">
          <Heading variant="section" id="writing-title">Writing</Heading>
          <FormattedText text={writing} block />
          <form onSubmit={(event) => submit(event, "writing")} className="space-y-space-3">
            <label className="block space-y-space-1">
              <span>{first ? "Revise your email" : "Your email"}</span>
              <Textarea rows={7} required maxLength={2500} readOnly={pending === "writing"}
                value={draft} onChange={(event) => setDraft(event.currentTarget.value)} />
            </label>
            <Button type="submit" variant="resultPrimary" size="resultAction"
              disabled={!!pending || draft.trim() === (revision ?? first)?.draft}>
              {pending === "writing" ? "Checking email…" : first ? "Submit revision" : "Submit email"}
            </Button>
            {error?.skill === "writing" && <p role="alert"><FormattedText text={error.message} /></p>}
          </form>
          <div aria-live="polite" className="space-y-space-3">
            {first && <WritingFeedback title="First draft" result={first.feedback} />}
            {revision && <WritingFeedback title="Latest revision" result={revision.feedback} />}
          </div>
        </section>
      </Card>
    </div>
  );
}

function WritingFeedback({ title, result }: { title: string; result: Writing }) {
  return (
    <Card variant="assistStep" className="space-y-space-1">
      <h3 className="font-semibold">{title} · Demo writing feedback</h3>
      <p>Content {result.content}/3 · Organisation {result.organisation}/1 · Language {result.language}/1</p>
      <blockquote className="break-words text-foreground-secondary">“{result.evidence}”</blockquote>
      <FormattedText text={result.correction} block />
    </Card>
  );
}
