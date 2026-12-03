"use client";

import React, { useState, type FormEvent } from "react";
import { AlertTriangle, Check, CheckCircle2, XCircle } from "lucide-react";
import { FormattedText } from "@/components/FormattedText";
import { Heading } from "@/components/ui/Heading";
import { ListDot } from "@/components/ui/ListDot";
import { Numeral } from "@/components/ui/Numeral";
import { Badge } from "@/components/ui/shadcn/Badge";
import { Button } from "@/components/ui/shadcn/Button";
import { Card } from "@/components/ui/shadcn/Card";
import { Input } from "@/components/ui/shadcn/Input";
import { Textarea } from "@/components/ui/shadcn/Textarea";
import { cn } from "@/lib/cn";
import { statusTone, warningTone } from "@/lib/statusTone";
import type {
  AssessmentEvaluation,
  PublicAssessmentForm,
  PublicMcItem,
  PublicOpenClozeItem,
  SkillTag,
} from "@/lib/englishAssessment/types";

const OPTION_LETTERS = ["A", "B", "C"] as const;

const SKILL_LABELS: Record<SkillTag, string> = {
  "main-message": "Main message",
  detail: "Detail",
  vocabulary: "Vocabulary",
  grammar: "Grammar",
};

function countDraftWords(text: string): number {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).filter(Boolean).length;
}

export function ConnectionsAssessment({ form }: { form: PublicAssessmentForm }) {
  const [mcAnswers, setMcAnswers] = useState<Record<string, number>>({});
  const [clozeAnswers, setClozeAnswers] = useState<Record<string, string>>({});
  const [writingText, setWritingText] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string>();
  const [result, setResult] = useState<AssessmentEvaluation>();

  const part1Items = form.readingItems.filter((item): item is PublicMcItem => item.part === 1);
  const part2Items = form.readingItems.filter((item): item is PublicMcItem => item.part === 2);
  const part3Items = form.readingItems.filter((item): item is PublicMcItem => item.part === 3);
  const part4Items = form.readingItems.filter((item): item is PublicOpenClozeItem => item.part === 4);

  const liveWordCount = countDraftWords(writingText);
  const submitted = result !== undefined;
  const resultByItemId = new Map(result?.reading.items.map((item) => [item.id, item]) ?? []);

  function resetForm() {
    setMcAnswers({});
    setClozeAnswers({});
    setWritingText("");
    setError(undefined);
    setResult(undefined);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || submitted) return;

    const readingAnswers = form.readingItems.map((item) =>
      item.format === "mc" ? mcAnswers[item.id] : (clozeAnswers[item.id] ?? ""),
    );

    const missingReading = form.readingItems.some((item, idx) =>
      item.format === "mc"
        ? typeof readingAnswers[idx] !== "number"
        : String(readingAnswers[idx]).trim().length === 0,
    );
    if (missingReading) {
      setError("Answer all 12 reading items before submitting.");
      return;
    }
    if (!writingText.trim()) {
      setError("Write your email response before submitting.");
      return;
    }
    if (writingText.length > form.writing.maxChars) {
      setError(`Email text must be ${form.writing.maxChars} characters or fewer.`);
      return;
    }

    setPending(true);
    setError(undefined);
    try {
      const response = await fetch("/api/english-assessment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          form: form.form,
          readingAnswers,
          writingText,
        }),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error ?? "Assessment scoring is unavailable. Try again.");
      }
      setResult(data as AssessmentEvaluation);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Assessment scoring is unavailable. Try again.");
    } finally {
      setPending(false);
    }
  }

  function renderMcQuestion(item: PublicMcItem) {
    const selected = mcAnswers[item.id];
    const itemResult = resultByItemId.get(item.id);
    const outcomeTone = itemResult
      ? (itemResult.correct ? statusTone.correct : statusTone.wrong)
      : undefined;

    return (
      <div key={item.id} className="space-y-space-3 rounded-xl border border-border bg-surface-raised p-space-4">
        <div className="flex flex-wrap items-center justify-between gap-space-2">
          <div className="flex items-center gap-space-2">
            <Badge variant="outline">
              <Numeral variant="sm">Q{item.number}</Numeral>
            </Badge>
            <span className="text-xs text-foreground-secondary">{SKILL_LABELS[item.skill]}</span>
          </div>
          {itemResult && (
            <Badge
              variant="status"
              className={itemResult.correct ? statusTone.correct.softCard : statusTone.wrong.softCard}
            >
              {itemResult.correct ? "Correct" : "Incorrect"}
            </Badge>
          )}
        </div>

        {item.context && (
          <FormattedText
            text={item.context}
            block
            className="rounded-lg border border-border bg-surface-panel p-space-3"
          />
        )}

        <FormattedText text={item.prompt} block className="font-semibold text-foreground" />

        <div role="radiogroup" aria-label={`Question ${item.number}`} className="grid grid-cols-1 gap-space-2">
          {item.options.map((option, optIndex) => {
            const isSelected = selected === optIndex;
            const optionOutcome = isSelected && outcomeTone ? outcomeTone : null;
            const buttonTone = optionOutcome
              ? cn(optionOutcome.choiceCard, "text-foreground")
              : isSelected
                ? "bg-surface-hover border-accent-field text-foreground"
                : "bg-surface-panel text-foreground-answer border-border hover:border-foreground-faint dark:hover:border-surface-hover-strong";
            const badgeTone = optionOutcome?.solidBadge ?? (isSelected
              ? "bg-accent-field text-accent-on-primary"
              : "bg-surface-raised text-muted border border-border");
            const disabledStyle = (pending || submitted) && (isSelected ? "cursor-default" : "opacity-secondary cursor-not-allowed");

            return (
              <Button
                key={OPTION_LETTERS[optIndex]}
                variant="choice"
                size="choiceStack"
                type="button"
                role="radio"
                aria-checked={isSelected}
                disabled={pending || submitted}
                onClick={() => setMcAnswers((prev) => ({ ...prev, [item.id]: optIndex }))}
                className={cn(buttonTone, disabledStyle)}
              >
                <div className="flex min-w-0 flex-1 items-center gap-space-2_5">
                  <Badge variant="choice" className={badgeTone}>
                    {OPTION_LETTERS[optIndex]}
                  </Badge>
                  <div className="min-w-0 flex-1 text-left text-xs leading-relaxed sm:text-sm">
                    <FormattedText text={option} />
                  </div>
                </div>
                {isSelected && !submitted && (
                  <Check className="size-space-4 shrink-0 text-accent" aria-hidden="true" />
                )}
              </Button>
            );
          })}
        </div>

        {itemResult && !itemResult.correct && itemResult.trap && (
          <div className={cn("pl-space-3 py-space-1 text-sm text-foreground-secondary", warningTone.leftBorder)}>
            <span className="font-semibold text-foreground">Trap note: </span>
            <FormattedText text={itemResult.trap} />
          </div>
        )}
      </div>
    );
  }

  function renderClozeQuestion(item: PublicOpenClozeItem) {
    const value = clozeAnswers[item.id] ?? "";
    const itemResult = resultByItemId.get(item.id);
    const inputId = `cloze-${item.id}`;

    return (
      <div key={item.id} className="space-y-space-2 rounded-xl border border-border bg-surface-raised p-space-4">
        <div className="flex flex-wrap items-center justify-between gap-space-2">
          <div className="flex items-center gap-space-2">
            <Badge variant="outline">
              <Numeral variant="sm">Q{item.number}</Numeral>
            </Badge>
            <span className="text-xs text-foreground-secondary">{SKILL_LABELS[item.skill]}</span>
          </div>
          {itemResult && (
            <Badge
              variant="status"
              className={itemResult.correct ? statusTone.correct.softCard : statusTone.wrong.softCard}
            >
              {itemResult.correct ? "Correct" : "Incorrect"}
            </Badge>
          )}
        </div>

        <label htmlFor={inputId} className="block space-y-space-2">
          <FormattedText text={item.prompt} block className="font-semibold text-foreground" />
          <Input
            id={inputId}
            value={value}
            onChange={(event) => {
              const nextValue = event.currentTarget.value;
              setClozeAnswers((prev) => ({ ...prev, [item.id]: nextValue }));
            }}
            placeholder="Type one word"
            autoComplete="off"
            spellCheck={false}
            maxLength={100}
            readOnly={pending || submitted}
            disabled={pending || submitted}
          />
        </label>

        {itemResult && !itemResult.correct && itemResult.trap && (
          <div className={cn("pl-space-3 py-space-1 text-sm text-foreground-secondary", warningTone.leftBorder)}>
            <span className="font-semibold text-foreground">Grammar note: </span>
            <FormattedText text={itemResult.trap} />
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-space-6">
      <form onSubmit={handleSubmit} className="space-y-space-6" noValidate>
        <Card variant="assistPanel" asChild>
          <section aria-labelledby="part-1-title" className="space-y-space-4">
            <div className="space-y-space-1">
              <Heading variant="section" id="part-1-title">Part 1 · Main message (Items 1–4)</Heading>
              <p className="text-sm text-foreground-secondary">Read each short message or notice and choose the best option.</p>
            </div>
            <div className="space-y-space-4">{part1Items.map(renderMcQuestion)}</div>
          </section>
        </Card>

        <Card variant="assistPanel" asChild>
          <section aria-labelledby="part-2-title" className="space-y-space-4">
            <div className="space-y-space-1">
              <Heading variant="section" id="part-2-title">Part 2 · Detail (Items 5–8)</Heading>
              <p className="text-sm text-foreground-secondary">Read the passage and answer the four questions.</p>
            </div>
            <div className="space-y-space-2 rounded-xl border border-border bg-surface-raised p-space-4">
              <h3 className="font-semibold text-foreground">{form.detailPassageTitle}</h3>
              <FormattedText text={form.detailPassage} block />
            </div>
            <div className="space-y-space-4">{part2Items.map(renderMcQuestion)}</div>
          </section>
        </Card>

        <Card variant="assistPanel" asChild>
          <section aria-labelledby="part-3-title" className="space-y-space-4">
            <div className="space-y-space-1">
              <Heading variant="section" id="part-3-title">Part 3 · Vocabulary (Items 9–10)</Heading>
              <p className="text-sm text-foreground-secondary">Choose the best word for each gap.</p>
            </div>
            <div className="space-y-space-2 rounded-xl border border-border bg-surface-raised p-space-4">
              <h3 className="font-semibold text-foreground">{form.vocabularyPassageTitle}</h3>
              <FormattedText text={form.vocabularyPassage} block />
            </div>
            <div className="space-y-space-4">{part3Items.map(renderMcQuestion)}</div>
          </section>
        </Card>

        <Card variant="assistPanel" asChild>
          <section aria-labelledby="part-4-title" className="space-y-space-4">
            <div className="space-y-space-1">
              <Heading variant="section" id="part-4-title">Part 4 · Grammar (Items 11–12)</Heading>
              <p className="text-sm text-foreground-secondary">Write one word for each gap in the email.</p>
            </div>
            <div className="space-y-space-2 rounded-xl border border-border bg-surface-raised p-space-4">
              <h3 className="font-semibold text-foreground">{form.grammarPassageTitle}</h3>
              <FormattedText text={form.grammarPassage} block />
            </div>
            <div className="space-y-space-4">{part4Items.map(renderClozeQuestion)}</div>
          </section>
        </Card>

        <Card variant="assistPanel" asChild>
          <section aria-labelledby="part-5-title" className="space-y-space-4">
            <div className="space-y-space-1">
              <Heading variant="section" id="part-5-title">Part 5 · Writing (Email)</Heading>
              <p className="text-sm text-foreground-secondary">Write a short email (25+ words) covering all three points.</p>
            </div>
            <div className="space-y-space-3 rounded-xl border border-border bg-surface-raised p-space-4">
              <FormattedText text={form.writing.prompt} block />
              <ul className="space-y-space-1_5 text-sm text-foreground">
                {form.writing.contentPoints.map((point) => (
                  <li key={point} className="flex items-start gap-space-2">
                    <ListDot kind="task" className="mt-space-1_5" />
                    <span>{point}</span>
                  </li>
                ))}
              </ul>
            </div>
            <label className="block space-y-space-2">
              <div className="flex flex-wrap items-center justify-between gap-space-2">
                <span className="text-sm font-semibold text-foreground">Your email</span>
                <Numeral
                  variant="sm"
                  className={cn(
                    "text-xs",
                    liveWordCount > 0 && liveWordCount < form.writing.minWords
                      ? warningTone.text
                      : "text-foreground-secondary",
                  )}
                >
                  {liveWordCount} {liveWordCount === 1 ? "word" : "words"} · Aim for {form.writing.minWords}+ words
                </Numeral>
              </div>
              <Textarea
                rows={7}
                maxLength={form.writing.maxChars}
                value={writingText}
                onChange={(event) => setWritingText(event.currentTarget.value)}
                readOnly={pending || submitted}
                disabled={pending || submitted}
                placeholder="Subject: ...&#10;&#10;Dear ..."
              />
            </label>
          </section>
        </Card>

        {error && (
          <Card variant="feedback" className={statusTone.wrong.softCard} role="alert">
            <p className={cn("text-sm font-semibold", statusTone.wrong.text)}>{error}</p>
          </Card>
        )}

        <div className="flex flex-wrap items-center gap-space-3">
          {!submitted ? (
            <Button type="submit" variant="resultPrimary" size="resultAction" disabled={pending}>
              {pending ? "Submitting assessment…" : "Submit assessment"}
            </Button>
          ) : (
            <Button type="button" variant="resultOutline" size="resultAction" onClick={resetForm}>
              Retake this form
            </Button>
          )}
        </div>
      </form>

      {result && (
        <div aria-live="polite" className="space-y-space-6">
          <Card variant="assistPanel" asChild>
            <section aria-labelledby="reading-results-title" className="space-y-space-4">
              <div className="flex flex-wrap items-baseline justify-between gap-space-2">
                <Heading variant="section" id="reading-results-title">Reading score</Heading>
                <Numeral variant="lg" className="text-xl text-foreground">
                  {result.reading.score} / {result.reading.total}
                </Numeral>
              </div>

              <div className="grid grid-cols-2 gap-space-2 sm:grid-cols-4">
                {(Object.keys(SKILL_LABELS) as SkillTag[]).map((skill) => {
                  const breakdown = result.reading.bySkill[skill];
                  return (
                    <div key={skill} className="rounded-lg border border-border bg-surface-raised p-space-3">
                      <p className="text-xs text-foreground-secondary">{SKILL_LABELS[skill]}</p>
                      <Numeral variant="lg" className="text-base text-foreground">
                        {breakdown.score} / {breakdown.total}
                      </Numeral>
                    </div>
                  );
                })}
              </div>

              <ul className="space-y-space-2">
                {result.reading.items.map((item) => (
                  <li
                    key={item.id}
                    className="flex items-start justify-between gap-space-3 rounded-lg border border-border bg-surface-raised p-space-3"
                  >
                    <div className="flex min-w-0 items-start gap-space-2">
                      {item.correct ? (
                        <CheckCircle2 className={cn("mt-space-0_5 size-space-4 shrink-0", statusTone.correct.text)} aria-hidden="true" />
                      ) : (
                        <XCircle className={cn("mt-space-0_5 size-space-4 shrink-0", statusTone.wrong.text)} aria-hidden="true" />
                      )}
                      <div className="space-y-space-1">
                        <p className="text-sm font-semibold text-foreground">
                          <Numeral variant="sm">Item {item.number}</Numeral> · {SKILL_LABELS[item.skill]} · {item.correct ? "Correct" : "Incorrect"}
                        </p>
                        {!item.correct && item.trap && (
                          <p className="text-sm text-foreground-secondary">{item.trap}</p>
                        )}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          </Card>

          <Card variant="assistPanel" asChild>
            <section aria-labelledby="writing-results-title" className="space-y-space-4">
              <div className="flex flex-wrap items-center justify-between gap-space-2">
                <Heading variant="section" id="writing-results-title">Writing notes</Heading>
                <Badge variant="secondary">{result.writing.label}</Badge>
              </div>

              {result.writing.underMinWords ? (
                <Card variant="feedback" className={warningTone.softCard}>
                  <div className="flex items-start gap-space-2">
                    <AlertTriangle className={cn("mt-space-0_5 size-space-4 shrink-0", warningTone.text)} aria-hidden="true" />
                    <p className="text-sm text-foreground">{result.writing.wordCountNote}</p>
                  </div>
                </Card>
              ) : (
                <p className="text-sm text-foreground-secondary">{result.writing.wordCountNote}</p>
              )}

              <div className="space-y-space-2">
                <h3 className="text-sm font-semibold text-foreground">Content points</h3>
                <ul className="space-y-space-2">
                  {result.writing.contentPoints.map((point) => (
                    <li key={point.id} className="space-y-space-1_5 rounded-lg border border-border bg-surface-raised p-space-3">
                      <div className="flex flex-wrap items-center justify-between gap-space-2">
                        <span className="text-sm font-semibold text-foreground">{point.label}</span>
                        <Badge
                          variant="status"
                          className={point.met ? statusTone.correct.softCard : statusTone.wrong.softCard}
                        >
                          {point.met ? "Met" : "Not met"}
                        </Badge>
                      </div>
                      {point.quote && (
                        <blockquote className="break-words text-sm text-foreground-secondary">
                          “{point.quote}”
                        </blockquote>
                      )}
                      {!point.met && <p className="text-sm text-foreground-secondary">{point.note}</p>}
                    </li>
                  ))}
                </ul>
              </div>

              <div className="grid grid-cols-1 gap-space-3 sm:grid-cols-2">
                <Card variant="assistStep" className="space-y-space-1">
                  <div className="flex items-center justify-between gap-space-2">
                    <h3 className="text-sm font-semibold text-foreground">Organisation</h3>
                    <Badge variant="outline">{result.writing.organisation.label}</Badge>
                  </div>
                  <p className="text-sm text-foreground-secondary">{result.writing.organisation.note}</p>
                </Card>
                <Card variant="assistStep" className="space-y-space-1">
                  <div className="flex items-center justify-between gap-space-2">
                    <h3 className="text-sm font-semibold text-foreground">Language</h3>
                    <Badge variant="outline">{result.writing.language.label}</Badge>
                  </div>
                  <p className="text-sm text-foreground-secondary">{result.writing.language.note}</p>
                </Card>
              </div>
            </section>
          </Card>
        </div>
      )}
    </div>
  );
}
