"use client";

import React, { useState, type FormEvent } from "react";
import { AlertCircle, Check, ChevronDown, Lightbulb, X } from "lucide-react";
import { FormattedText } from "@/components/FormattedText";
import { Heading } from "@/components/ui/Heading";
import { ListDot } from "@/components/ui/ListDot";
import { Numeral } from "@/components/ui/Numeral";
import { Badge } from "@/components/ui/shadcn/Badge";
import { Button } from "@/components/ui/shadcn/Button";
import { Card } from "@/components/ui/shadcn/Card";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/shadcn/Collapsible";
import { Input } from "@/components/ui/shadcn/Input";
import { Textarea } from "@/components/ui/shadcn/Textarea";
import { compareProfileDrafts } from "@/lib/englishProfile/diff";
import type {
  PublicProfileSet,
  ReadingFeedback,
  WritingComparison,
  WritingFeedback,
} from "@/lib/englishProfile/types";
import { cn } from "@/lib/cn";
import { statusTone, warningTone } from "@/lib/statusTone";

type Skill = "reading" | "writing";
type DraftSubmission = { draft: string; feedback: WritingFeedback };

const OPTION_LETTERS = ["A", "B", "C"] as const;

function HintDisclosure({ id, hint }: { id: string; hint: string }) {
  const [open, setOpen] = useState(false);
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <CollapsibleTrigger asChild>
        <Button variant="assist" size="assistInline" aria-controls={id}>
          <Lightbulb className="size-3.5" aria-hidden="true" />
          <span>{open ? "Hide hint" : "Show hint"}</span>
          <ChevronDown
            className={cn("size-3.5 transition-transform", open && "rotate-180")}
            aria-hidden="true"
          />
        </Button>
      </CollapsibleTrigger>
      <CollapsibleContent id={id} className="pt-space-2">
        <div
          className={cn(
            "rounded-r-md bg-surface-raised px-space-3 py-space-2 text-xs text-foreground-secondary",
            warningTone.leftBorder,
          )}
        >
          <FormattedText text={hint} />
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}

export function ProfilePractice({ publicSet }: { publicSet: PublicProfileSet }) {
  const isGuided = publicSet.set === "guided";

  // Reading state
  const [answers, setAnswers] = useState<(number | null)[]>(() =>
    publicSet.questions.map(() => null),
  );
  const [evidence, setEvidence] = useState("");
  const [readingResult, setReadingResult] = useState<ReadingFeedback>();

  // Writing state (1 initial submission + at most 1 revision)
  const [draft, setDraft] = useState("");
  const [first, setFirst] = useState<DraftSubmission>();
  const [revision, setRevision] = useState<DraftSubmission>();

  const [pending, setPending] = useState<Skill>();
  const [error, setError] = useState<{ skill: Skill; message: string }>();

  const allMcSelected = answers.every((choice) => choice !== null);
  const readingReady = allMcSelected && evidence.trim().length > 0;
  const writingLocked = Boolean(revision);

  const comparison: WritingComparison | undefined =
    first && revision
      ? compareProfileDrafts(first.draft, first.feedback, revision.draft, revision.feedback)
      : undefined;

  async function submitReading(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || !readingReady) return;
    setPending("reading");
    setError(undefined);
    try {
      const response = await fetch("/api/english-profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          set: publicSet.set,
          skill: "reading",
          answers,
          evidence: evidence.trim(),
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error ?? "Feedback is unavailable. Try again.");
      setReadingResult(data.reading);
    } catch (cause) {
      setError({
        skill: "reading",
        message: cause instanceof Error ? cause.message : "Feedback is unavailable. Try again.",
      });
    } finally {
      setPending(undefined);
    }
  }

  async function submitWriting(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || writingLocked) return;
    const submittedDraft = draft.trim();
    if (!submittedDraft) return;
    setPending("writing");
    setError(undefined);
    try {
      const response = await fetch("/api/english-profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          set: publicSet.set,
          skill: "writing",
          draft: submittedDraft,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error ?? "Demo checks are unavailable. Try again.");
      if (first) {
        setRevision({ draft: submittedDraft, feedback: data.writing });
      } else {
        setFirst({ draft: submittedDraft, feedback: data.writing });
      }
    } catch (cause) {
      setError({
        skill: "writing",
        message: cause instanceof Error ? cause.message : "Demo checks are unavailable. Try again.",
      });
    } finally {
      setPending(undefined);
    }
  }

  return (
    <div className="space-y-space-6">
      <Card variant="assistPanel" asChild>
        <section aria-labelledby="reading-title" className="space-y-space-4">
          <div className="flex flex-wrap items-center justify-between gap-space-2">
            <Heading variant="section" id="reading-title">
              Reading
            </Heading>
            <Badge variant="outline">Demo checks</Badge>
          </div>

          <FormattedText
            text={publicSet.passage}
            block
            className="rounded-lg border border-border bg-surface-raised p-space-4"
          />

          <form onSubmit={submitReading} className="space-y-space-5">
            {publicSet.questions.map((question, qIndex) => {
              const selected = answers[qIndex];
              const feedbackItem = readingResult?.items[qIndex];
              return (
                <fieldset key={question.id} className="space-y-space-2">
                  <legend className="text-sm font-semibold text-foreground">
                    <FormattedText text={question.prompt} />
                  </legend>
                  <div role="radiogroup" aria-label={question.prompt} className="space-y-space-2">
                    {question.options.map((option, oIndex) => {
                      const isSelected = selected === oIndex;
                      let optionTone = "border-border bg-surface-raised hover:border-border-control";
                      let badgeTone = "bg-surface-hover text-foreground-control";
                      if (feedbackItem && isSelected) {
                        optionTone = feedbackItem.correct
                          ? statusTone.correct.choiceCard
                          : statusTone.wrong.choiceCard;
                        badgeTone = feedbackItem.correct
                          ? statusTone.correct.solidBadge
                          : statusTone.wrong.solidBadge;
                      } else if (isSelected) {
                        optionTone = "border-accent-field bg-accent-tint/40";
                        badgeTone = "bg-accent-primary text-accent-on-primary";
                      }
                      return (
                        <Button
                          key={option}
                          type="button"
                          role="radio"
                          aria-checked={isSelected}
                          variant="choice"
                          size="choiceStack"
                          disabled={pending === "reading"}
                          className={optionTone}
                          onClick={() => {
                            setAnswers((prev) =>
                              prev.map((val, idx) => (idx === qIndex ? oIndex : val)),
                            );
                          }}
                        >
                          <span className="flex items-center gap-space-3">
                            <Badge variant="choice" className={badgeTone}>
                              {OPTION_LETTERS[oIndex]}
                            </Badge>
                            <span className="text-sm text-foreground">
                              <FormattedText text={option} />
                            </span>
                          </span>
                        </Button>
                      );
                    })}
                  </div>

                  {isGuided && question.hint && (
                    <HintDisclosure id={`hint-${question.id}`} hint={question.hint} />
                  )}

                  {feedbackItem && (
                    <div
                      role="status"
                      className={cn(
                        "flex items-start gap-space-2 rounded-lg p-space-3 text-xs",
                        feedbackItem.correct
                          ? statusTone.correct.softCard
                          : statusTone.wrong.softCard,
                      )}
                    >
                      {feedbackItem.correct ? (
                        <Check
                          className={cn("mt-0.5 size-4 shrink-0", statusTone.correct.text)}
                          aria-hidden="true"
                        />
                      ) : (
                        <X
                          className={cn("mt-0.5 size-4 shrink-0", statusTone.wrong.text)}
                          aria-hidden="true"
                        />
                      )}
                      <span
                        className={
                          feedbackItem.correct ? statusTone.correct.text : statusTone.wrong.text
                        }
                      >
                        {feedbackItem.message}
                      </span>
                    </div>
                  )}
                </fieldset>
              );
            })}

            <div className="space-y-space-2">
              <label htmlFor="evidence-input" className="block text-sm font-semibold text-foreground">
                <FormattedText text={publicSet.evidenceItem.prompt} />
              </label>
              <Input
                id="evidence-input"
                value={evidence}
                maxLength={500}
                required
                readOnly={pending === "reading"}
                placeholder={publicSet.evidenceItem.placeholder}
                onChange={(event) => setEvidence(event.currentTarget.value)}
              />
              {isGuided && publicSet.evidenceItem.hint && (
                <HintDisclosure
                  id={`hint-${publicSet.evidenceItem.id}`}
                  hint={publicSet.evidenceItem.hint}
                />
              )}
              {readingResult && (
                <div
                  role="status"
                  className={cn(
                    "flex items-start gap-space-2 rounded-lg p-space-3 text-xs",
                    readingResult.evidence.correct
                      ? statusTone.correct.softCard
                      : statusTone.wrong.softCard,
                  )}
                >
                  {readingResult.evidence.correct ? (
                    <Check
                      className={cn("mt-0.5 size-4 shrink-0", statusTone.correct.text)}
                      aria-hidden="true"
                    />
                  ) : (
                    <X
                      className={cn("mt-0.5 size-4 shrink-0", statusTone.wrong.text)}
                      aria-hidden="true"
                    />
                  )}
                  <span
                    className={
                      readingResult.evidence.correct
                        ? statusTone.correct.text
                        : statusTone.wrong.text
                    }
                  >
                    {readingResult.evidence.message}
                  </span>
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-space-3">
              <Button
                type="submit"
                variant="resultPrimary"
                size="resultAction"
                disabled={!!pending || !readingReady}
              >
                {pending === "reading" ? "Checking reading…" : "Submit reading"}
              </Button>
              {readingResult && (
                <span className="text-sm font-semibold text-foreground">
                  Demo checks · Reading{" "}
                  <Numeral variant="sm">
                    {readingResult.score}/{readingResult.total}
                  </Numeral>
                </span>
              )}
            </div>

            {error?.skill === "reading" && (
              <p role="alert" className={cn("text-sm", statusTone.wrong.text)}>
                {error.message}
              </p>
            )}
          </form>
        </section>
      </Card>

      <Card variant="assistPanel" asChild>
        <section aria-labelledby="writing-title" className="space-y-space-4">
          <div className="flex flex-wrap items-center justify-between gap-space-2">
            <Heading variant="section" id="writing-title">
              Writing
            </Heading>
            <Badge variant="outline">Demo checks</Badge>
          </div>

          <FormattedText text={publicSet.writing.prompt} block />

          {isGuided && (
            <div className="space-y-space-2 rounded-lg border border-border bg-surface-raised p-space-3">
              <p className="text-xs font-semibold text-foreground">Profile steps</p>
              <ul className="space-y-space-1 text-xs text-foreground-secondary">
                {publicSet.writing.checklist.map((step) => (
                  <li key={step} className="flex items-start gap-space-2">
                    <ListDot kind="info" />
                    <span>{step}</span>
                  </li>
                ))}
              </ul>
              {publicSet.writing.hint && (
                <HintDisclosure id="hint-writing" hint={publicSet.writing.hint} />
              )}
            </div>
          )}

          <form onSubmit={submitWriting} className="space-y-space-3">
            <label htmlFor="profile-draft" className="block space-y-space-1">
              <span className="text-sm font-semibold text-foreground">
                {writingLocked
                  ? "Your revised profile (1 revision complete)"
                  : first
                    ? "Revise your profile (1 revision allowed)"
                    : "Your profile (4–6 sentences)"}
              </span>
              <Textarea
                id="profile-draft"
                rows={6}
                required
                maxLength={2000}
                readOnly={pending === "writing" || writingLocked}
                placeholder="Write 4–6 sentences using fictional details"
                value={draft}
                onChange={(event) => setDraft(event.currentTarget.value)}
              />
            </label>

            <div className="flex flex-wrap items-center justify-between gap-space-2">
              <Button
                type="submit"
                variant="resultPrimary"
                size="resultAction"
                disabled={
                  !!pending ||
                  writingLocked ||
                  draft.trim().length === 0 ||
                  draft.trim() === first?.draft
                }
              >
                {pending === "writing"
                  ? "Running demo checks…"
                  : writingLocked
                    ? "Revision submitted"
                    : first
                      ? "Submit revision"
                      : "Submit profile"}
              </Button>
              <span className="text-xs tabular-nums text-foreground-secondary">
                {draft.length} / 2,000 characters
              </span>
            </div>

            {error?.skill === "writing" && (
              <p role="alert" className={cn("text-sm", statusTone.wrong.text)}>
                {error.message}
              </p>
            )}
          </form>

          <div aria-live="polite" className="space-y-space-4">
            {first && (
              <WritingFeedbackCard title="First draft" result={first.feedback} />
            )}
            {revision && (
              <WritingFeedbackCard title="Revised draft" result={revision.feedback} />
            )}
            {comparison && <RevisionComparisonCard comparison={comparison} />}
          </div>
        </section>
      </Card>
    </div>
  );
}

function WritingFeedbackCard({ title, result }: { title: string; result: WritingFeedback }) {
  const passedChecks = result.checks.filter((check) => check.passed).length;

  return (
    <Card variant="assistStep" className="space-y-space-3">
      <div className="flex flex-wrap items-center justify-between gap-space-2">
        <h3 className="text-sm font-semibold text-foreground">
          {title} · {result.label}
        </h3>
        <span className="text-xs text-foreground-secondary">
          Content <Numeral variant="sm">{result.contentScore}/4</Numeral> · Checks{" "}
          <Numeral variant="sm">
            {passedChecks}/{result.checks.length}
          </Numeral>
        </span>
      </div>

      <p className="text-sm text-foreground">{result.summary}</p>

      {result.corrections.length > 0 && (
        <div className={cn("space-y-space-1_5 rounded-lg p-space-3", warningTone.softCard)}>
          <p className={cn("text-xs font-semibold", warningTone.text)}>
            Actionable notes (up to 2)
          </p>
          <ul className="space-y-space-1 text-xs text-foreground">
            {result.corrections.map((note) => (
              <li key={note} className="flex items-start gap-space-2">
                <ListDot kind="task" />
                <span>{note}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <ul className="space-y-space-2">
        {result.checks.map((check) => (
          <li
            key={check.id}
            className={cn(
              "space-y-space-1 rounded-lg p-space-3 text-xs",
              check.passed ? statusTone.correct.softCard : statusTone.wrong.softCard,
            )}
          >
            <div className="flex items-center gap-space-2">
              {check.passed ? (
                <Check
                  className={cn("size-4 shrink-0", statusTone.correct.text)}
                  aria-hidden="true"
                />
              ) : (
                <AlertCircle
                  className={cn("size-4 shrink-0", statusTone.wrong.text)}
                  aria-hidden="true"
                />
              )}
              <span
                className={cn(
                  "font-semibold",
                  check.passed ? statusTone.correct.text : statusTone.wrong.text,
                )}
              >
                {check.label}
              </span>
            </div>
            {check.quote && (
              <blockquote className="break-words text-foreground-secondary">
                “{check.quote}”
              </blockquote>
            )}
            <p className="text-foreground">{check.detail}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function RevisionComparisonCard({ comparison }: { comparison: WritingComparison }) {
  return (
    <Card variant="assistStep" className="space-y-space-3">
      <div className="flex flex-wrap items-center justify-between gap-space-2">
        <h3 className="text-sm font-semibold text-foreground">What changed</h3>
        <span className="text-xs text-foreground-secondary">{comparison.summary}</span>
      </div>

      <ul className="grid gap-space-1_5 sm:grid-cols-2">
        {comparison.checkChanges.map((change) => {
          const isPositive = change.status === "fixed" || change.status === "still_passing";
          const statusLabel =
            change.status === "fixed"
              ? "Fixed"
              : change.status === "regressed"
                ? "Regressed"
                : change.status === "still_passing"
                  ? "Still passing"
                  : "Needs work";
          return (
            <li
              key={change.id}
              className="flex items-center justify-between gap-space-2 rounded-md border border-border bg-surface-panel px-space-2_5 py-space-1_5 text-xs"
            >
              <span className="text-foreground">{change.label}</span>
              <span className={isPositive ? statusTone.correct.text : statusTone.wrong.text}>
                {statusLabel}
              </span>
            </li>
          );
        })}
      </ul>

      {(comparison.removedLines.length > 0 || comparison.addedLines.length > 0) && (
        <div className="space-y-space-2 text-xs">
          {comparison.removedLines.length > 0 && (
            <div className="space-y-space-1">
              <p className="font-semibold text-foreground-secondary">Removed or updated</p>
              {comparison.removedLines.map((line, index) => (
                <p
                  key={`${line}-${index}`}
                  className={cn("rounded-md px-space-2_5 py-space-1", statusTone.wrong.softCard)}
                >
                  − {line}
                </p>
              ))}
            </div>
          )}
          {comparison.addedLines.length > 0 && (
            <div className="space-y-space-1">
              <p className="font-semibold text-foreground-secondary">Added or revised</p>
              {comparison.addedLines.map((line, index) => (
                <p
                  key={`${line}-${index}`}
                  className={cn("rounded-md px-space-2_5 py-space-1", statusTone.correct.softCard)}
                >
                  + {line}
                </p>
              ))}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
