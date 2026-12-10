"use client";

import React, { useEffect, useMemo, useState } from "react";
import { Check, CircleHelp, X } from "lucide-react";
import { Button } from "@/components/ui/shadcn/Button";
import { useReviewGate } from "@/components/english/ReviewGate";
import { Card } from "@/components/ui/shadcn/Card";
import { Heading } from "@/components/ui/Heading";
import type { EnglishEvaluation, EnglishPublicUnit } from "@/lib/english/types";

const CHECKLIST = [
  "I said my name, where I'm from or live, and my job.",
  "I added one thing I like or do.",
  "Every sentence starts with a capital letter and ends with . ? or !",
  "I used a or an before my job.",
];

function wordDiff(before: string, after: string) {
  const left = before.trim().split(/\s+/).filter(Boolean);
  const right = after.trim().split(/\s+/).filter(Boolean);
  const rows = Array.from({ length: left.length + 1 }, () => Array<number>(right.length + 1).fill(0));
  for (let i = left.length - 1; i >= 0; i -= 1) for (let j = right.length - 1; j >= 0; j -= 1) {
    rows[i][j] = left[i] === right[j] ? rows[i + 1][j + 1] + 1 : Math.max(rows[i + 1][j], rows[i][j + 1]);
  }
  const words: { text: string; changed: boolean; added: boolean }[] = [];
  let i = 0; let j = 0;
  while (i < left.length && j < right.length) {
    if (left[i] === right[j]) { words.push({ text: right[j], changed: false, added: false }); i += 1; j += 1; }
    else if (rows[i + 1][j] >= rows[i][j + 1]) { words.push({ text: left[i], changed: true, added: false }); i += 1; }
    else { words.push({ text: right[j], changed: true, added: true }); j += 1; }
  }
  while (i < left.length) { words.push({ text: left[i], changed: true, added: false }); i += 1; }
  while (j < right.length) { words.push({ text: right[j], changed: true, added: true }); j += 1; }
  return words;
}

export function EnglishUnitClient({ unitCode }: { unitCode: string }) {
  const [unit, setUnit] = useState<EnglishPublicUnit | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [retryLoad, setRetryLoad] = useState(0);
  const [answers, setAnswers] = useState<(number | string | null)[]>([]);
  const [results, setResults] = useState<EnglishEvaluation | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState(false);
  const [draft, setDraft] = useState("");
  const [rewrite, setRewrite] = useState("");
  const [checks, setChecks] = useState<boolean[]>(CHECKLIST.map(() => false));
  const { setQuestionOpen } = useReviewGate();
  const questionOpen = unit !== null && results === null;
  useEffect(() => { setQuestionOpen(questionOpen); }, [questionOpen, setQuestionOpen]);
  useEffect(() => () => setQuestionOpen(false), [setQuestionOpen]);
  useEffect(() => {
    let active = true;
    setLoadError(false);
    fetch(`/api/english/${encodeURIComponent(unitCode)}`, { cache: "no-store" })
      .then(async (response) => { if (!response.ok) throw new Error("load"); return response.json() as Promise<EnglishPublicUnit>; })
      .then((data) => { if (active) { setUnit(data); setAnswers(data.items.map(() => null)); } })
      .catch(() => { if (active) setLoadError(true); });
    return () => { active = false; };
  }, [unitCode, retryLoad]);

  const answered = unit !== null && answers.length === unit.items.length && answers.every((answer) => answer !== null && answer !== "");
  const diff = useMemo(() => wordDiff(draft, rewrite), [draft, rewrite]);
  function updateAnswer(index: number, value: number | string) {
    setAnswers((previous) => previous.map((answer, itemIndex) => itemIndex === index ? value : answer));
    setResults((previous) => previous ? { ...previous, results: previous.results.filter((result) => result.id !== unit?.items[index]?.id) } : null);
    setCheckError(false);
  }
  async function submitAnswers() {
    if (!unit || !answered || checking) return;
    setChecking(true); setCheckError(false);
    try {
      const response = await fetch(`/api/english/${encodeURIComponent(unitCode)}`, {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ answers }),
      });
      if (!response.ok) throw new Error("check");
      setResults(await response.json() as EnglishEvaluation);
    } catch { setCheckError(true); } finally { setChecking(false); }
  }
  if (loadError) return <main className="text-foreground"><Card role="alert" className="mx-auto max-w-practice space-y-4 p-6"><Heading>Could not load this unit</Heading><Button type="button" variant="primary" onClick={() => setRetryLoad((value) => value + 1)}>Retry</Button></Card></main>;
  if (!unit) return <main className="text-foreground"><p role="status" className="mx-auto max-w-practice text-foreground-secondary">Loading…</p></main>;

  return <main className="text-foreground">
    <div className="mx-auto flex max-w-practice flex-col gap-6">
      <header className="space-y-2">
        <p className="font-mono text-xs text-foreground-secondary"><a href="/english/practice" className="underline underline-offset-2">English</a> · Chapter 1 · Unit 4 · <a href="/english/words" className="underline underline-offset-2">My words</a></p>
        <Heading className="text-2xl sm:text-3xl">{unit.title}</Heading>
        <p className="text-sm text-foreground-secondary">Your answers and writing stay on this page. A refresh clears them.</p>
      </header>
      <Card className="space-y-4 p-5 sm:p-6">
        <Heading variant="section">Read the profile</Heading>
        <p className="text-sm text-foreground-secondary">Read the profile. Then choose or write your answers.</p>
        <blockquote className="rounded-xl border border-border bg-surface-panel p-4 text-base leading-relaxed">{unit.stimulus.text}</blockquote>
        <form onSubmit={(event) => { event.preventDefault(); void submitAnswers(); }} className="space-y-5">
          {unit.items.map((item, index) => {
            const result = results?.results.find((entry) => entry.id === item.id);
            return <fieldset key={item.id} disabled={checking} className="space-y-2">
              <legend className="mb-2 space-y-1 text-sm"><span className="block font-sans tabular-nums text-foreground-secondary">Question {index + 1}</span><span className="block font-semibold">{item.prompt}</span></legend>
              {item.skill === "reading-evidence" ? <label className="block space-y-1.5 text-sm">
                <span className="sr-only">{item.prompt}</span>
                <input aria-label={item.prompt} value={typeof answers[index] === "string" ? answers[index] as string : ""} maxLength={500} onChange={(event) => updateAnswer(index, event.target.value)}
                  className="min-h-touch w-full rounded-lg border border-border-control bg-surface-raised px-3 text-base text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" />
              </label> : <div className="grid gap-2 sm:grid-cols-3">
                {item.options.map((option, optionIndex) => <label key={option} className={`flex min-h-touch cursor-pointer items-center gap-3 rounded-xl border px-3 py-2 text-sm focus-within:ring-2 focus-within:ring-accent ${answers[index] === optionIndex ? "border-accent bg-accent-tint dark:bg-accent-tint/40" : "border-border-control bg-surface-raised"}`}>
                  <input aria-label={option} type="radio" name={item.id} value={optionIndex} checked={answers[index] === optionIndex} onChange={() => updateAnswer(index, optionIndex)} className="size-4 accent-accent-primary" />
                  <span>{option}</span>
                </label>)}
              </div>}
              {result && <p role="status" className={`flex items-center gap-2 text-sm ${result.correct ? "text-status-correct-text" : "text-status-wrong"}`}>
                {result.correct ? <Check aria-hidden="true" className="size-4" /> : <X aria-hidden="true" className="size-4" />}
                <span>{result.correct ? "Correct." : `Not correct. ${result.feedback}`}</span>
              </p>}
            </fieldset>;
          })}
          {!answered && <p className="text-sm text-foreground-secondary">Answer all {unit.items.length} questions to check.</p>}
          {checkError && <p role="alert" className="text-sm text-status-wrong">Could not check. Your answers are kept. Try again.</p>}
          {results?.results.length === unit.items.length && <p aria-live="polite" className="font-semibold">{results.score}</p>}
          <Button type="submit" variant="primary" disabled={!answered || checking}>{checking ? "Checking…" : results ? "Check again" : "Check answers"}</Button>
        </form>
      </Card>
      <Card className="space-y-5 p-5 sm:p-6">
        <div className="space-y-2"><Heading variant="section">Write your profile</Heading>
          <p className="text-sm leading-relaxed">Write a profile for the art class. Use 4–6 sentences and these five steps below. Made-up details are fine. Do not write a real email address or phone number.</p>
          <ol className="list-decimal space-y-1 pl-5 text-sm text-foreground-secondary"><li>Greeting and name</li><li>Where I am from or where I live</li><li>My job</li><li>One thing I like or do</li><li>A friendly end</li></ol>
        </div>
        <label className="block space-y-2 text-sm font-semibold" htmlFor="draft-one">Draft 1
          <textarea id="draft-one" value={draft} onChange={(event) => { const next = event.target.value; setDraft(next); setRewrite((current) => current === draft ? next : current); }} rows={5} className="block min-h-32 w-full rounded-xl border border-border-control bg-surface-raised p-3 font-normal leading-relaxed text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" />
        </label>
        <section aria-labelledby="check-yourself-title" className="space-y-2"><Heading id="check-yourself-title" variant="section">Check it yourself</Heading>
          <div className="space-y-2">{CHECKLIST.map((item, index) => <label key={item} className="flex min-h-touch items-start gap-3 rounded-lg py-2 text-sm">
            <input type="checkbox" checked={checks[index]} onChange={(event) => setChecks((previous) => previous.map((value, itemIndex) => itemIndex === index ? event.target.checked : value))} className="mt-0.5 size-4 accent-accent-primary" /><span>{item}</span>
          </label>)}</div>
        </section>
        <label className="block space-y-2 text-sm font-semibold" htmlFor="rewrite">Rewrite
          <textarea id="rewrite" value={rewrite} onChange={(event) => setRewrite(event.target.value)} rows={5} className="block min-h-32 w-full rounded-xl border border-border-control bg-surface-raised p-3 font-normal leading-relaxed text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" />
        </label>
        <section aria-labelledby="diff-title" className="space-y-2"><Heading id="diff-title" variant="section">Word changes</Heading>
          <p className="text-sm text-foreground-secondary">Words you removed have a line. New words are underlined.</p>
          <p className="min-h-12 rounded-xl border border-border bg-surface-panel p-3 text-sm leading-relaxed">
            {diff.length ? diff.map((word, index) => word.added ? <ins key={`${index}-${word.text}`} className="underline decoration-accent decoration-2 underline-offset-2">{word.text} </ins> : <span key={`${index}-${word.text}`} className={word.changed ? "text-foreground-secondary" : ""}>{word.changed ? <del>{word.text}</del> : word.text} </span>)
              : <span className="inline-flex items-center gap-2 text-foreground-secondary"><CircleHelp aria-hidden="true" className="size-4" />Write a draft to see word changes.</span>}
          </p>
        </section>
      </Card>
    </div>
  </main>;
}
