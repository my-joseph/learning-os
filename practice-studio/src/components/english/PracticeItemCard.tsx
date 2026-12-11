"use client";

import React, { useState } from "react";
import { Check, X } from "lucide-react";
import { ChoiceOptionGroup } from "@/components/ChoiceOptionGroup";
import { FormattedText } from "@/components/FormattedText";
import { Button } from "@/components/ui/shadcn/Button";
import { inputVariants } from "@/components/ui/shadcn/Input";
import { cn } from "@/lib/cn";
import type { AnswerPayload, PublicItem } from "@/lib/english/practiceTypes";
import { statusTone } from "@/lib/statusTone";

const MAX_TYPED = 200;
const MAX_DRAFT = 1200;
const CHIP = "h-auto min-h-touch max-w-full whitespace-normal break-words text-left";
const ROW = "flex min-h-touch cursor-pointer items-start gap-3 rounded-lg border border-border-control bg-surface-panel p-3 text-base transition-colors motion-reduce:transition-none has-[:checked]:border-accent has-[:checked]:bg-surface-selected has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent";

interface FormProps {
  item: PublicItem;
  busy: boolean;
  onSubmit: (payload: AnswerPayload) => void;
  /** Guided writing only: the draft lives in the page component so it can be shown next to the example, and it is never sent. */
  draft: string;
  onDraft: (text: string) => void;
  /** Half-made input of this question (choice, picks, fields, text, order, ticks), kept by the page for this visit only and never sent. */
  saved?: unknown;
  onSave?: (value: unknown) => void;
}

/** Form state that starts from what the learner had before leaving this question, and reports every change. */
function useKept<T>(initial: () => T, props: Pick<FormProps, "saved" | "onSave">, valid: (value: unknown) => value is T): [T, (value: T) => void] {
  const [value, set] = useState<T>(() => (valid(props.saved) ? props.saved : initial()));
  return [value, (next) => { set(next); props.onSave?.(next); }];
}
const isNum = (v: unknown): v is number | null => v === null || typeof v === "number";
const isArr = <T,>(ok: (x: unknown) => boolean) => (v: unknown): v is T[] => Array.isArray(v) && v.every(ok);
const isText = (v: unknown): v is string => typeof v === "string";
const isRecord = (v: unknown): v is Record<string, string> => !!v && typeof v === "object" && !Array.isArray(v) && Object.values(v).every(isText);

function Choice(props: Pick<FormProps, "item" | "busy" | "onSubmit" | "saved" | "onSave">) {
  const { item, busy, onSubmit } = props;
  const [choice, setChoice] = useKept<number | null>(() => null, props, isNum);
  const options = (item.options ?? []).map((label, index) => ({ id: String.fromCharCode(65 + index), label }));
  return <>
    {item.passage && <blockquote className="rounded-lg border border-border bg-surface-panel p-4 text-base leading-relaxed"><FormattedText text={item.passage} /></blockquote>}
    {item.statement && <p className="text-base font-medium"><FormattedText text={item.statement} /></p>}
    <ChoiceOptionGroup
      options={options}
      selectedValue={choice === null ? "" : options[choice]?.id ?? ""}
      onSelect={(id) => setChoice(options.findIndex((option) => option.id === id))}
      disabled={busy}
    />
    <Button disabled={busy || choice === null} onClick={() => choice !== null && onSubmit({ answer: choice })}>Check answer</Button>
  </>;
}

function Matching(props: Pick<FormProps, "item" | "busy" | "onSubmit" | "saved" | "onSave">) {
  const { item, busy, onSubmit } = props;
  const left = item.left ?? [];
  const right = item.right ?? [];
  const [picks, setPicks] = useKept<Array<number | null>>(() => left.map(() => null), props,
    (v): v is Array<number | null> => isArr<number | null>(isNum)(v) && v.length === left.length);
  const chosen = picks.filter((pick): pick is number => pick !== null);
  const ready = chosen.length === left.length && new Set(chosen).size === right.length;
  return <>
    <ul className="space-y-3">
      {left.map((text, row) => <li key={row} className="space-y-1">
        <label htmlFor={`match-${row}`} className="block text-base"><FormattedText text={text} /></label>
        <select id={`match-${row}`} disabled={busy} value={picks[row] ?? ""} className={inputVariants({ className: "block text-base" })}
          onChange={(event) => setPicks(picks.map((pick, i) => (i === row ? (event.target.value === "" ? null : Number(event.target.value)) : pick)))}>
          <option value="">Choose a reply</option>
          {right.map((reply, index) => <option key={index} value={index} disabled={picks.includes(index) && picks[row] !== index}>{reply}</option>)}
        </select>
      </li>)}
    </ul>
    <p className="text-sm text-foreground-secondary">Each reply is used once.</p>
    <Button disabled={busy || !ready} onClick={() => onSubmit({ answer: picks })}>Check answer</Button>
  </>;
}

function Fields(props: Pick<FormProps, "item" | "busy" | "onSubmit" | "saved" | "onSave">) {
  const { item, busy, onSubmit } = props;
  const fields = item.fields ?? [];
  const [values, setValues] = useKept<Record<string, string>>(() => Object.fromEntries(fields.map((f) => [f.key, ""])), props, isRecord);
  return <>
    {item.sourceText && <blockquote className="rounded-lg border border-border bg-surface-panel p-4 text-base leading-relaxed"><FormattedText text={item.sourceText} /></blockquote>}
    <div className="space-y-3">
      {fields.map((field) => <div key={field.key} className="space-y-1">
        <label htmlFor={`field-${field.key}`} className="block text-sm font-medium">{field.label}</label>
        <input id={`field-${field.key}`} value={values[field.key] ?? ""} maxLength={MAX_TYPED} disabled={busy} autoComplete="off"
          spellCheck={false} autoCorrect="off" className={inputVariants({ className: "block text-base" })}
          onChange={(event) => setValues({ ...values, [field.key]: event.target.value })} />
      </div>)}
    </div>
    <Button disabled={busy || fields.every((f) => !(values[f.key] ?? "").trim())} onClick={() => onSubmit({ answer: values })}>Check answer</Button>
  </>;
}

function Typed(props: Pick<FormProps, "item" | "busy" | "onSubmit" | "saved" | "onSave"> & { label: string }) {
  const { item, busy, onSubmit, label } = props;
  const [text, setText] = useKept<string>(() => "", props, isText);
  return <>
    {item.template && <p className="rounded-lg border border-border bg-surface-panel p-4 text-lg leading-relaxed"><FormattedText text={item.template} /></p>}
    {item.sourceText && <p className="rounded-lg border border-border bg-surface-panel p-4 text-lg leading-relaxed"><FormattedText text={item.sourceText} /></p>}
    <form className="space-y-3" autoComplete="off" onSubmit={(event) => { event.preventDefault(); if (text.trim() && !busy) onSubmit({ answer: text }); }}>
      <label htmlFor="typed-answer" className="block text-sm font-medium">{label}</label>
      <input id="typed-answer" value={text} maxLength={MAX_TYPED} disabled={busy} autoComplete="off" spellCheck={false} autoCorrect="off"
        autoCapitalize="off" className={inputVariants({ className: "block text-base" })} onChange={(event) => setText(event.target.value)} />
      <Button type="submit" disabled={busy || !text.trim()}>Check answer</Button>
    </form>
  </>;
}

function Ordering(props: Pick<FormProps, "item" | "busy" | "onSubmit" | "saved" | "onSave">) {
  const { item, busy, onSubmit } = props;
  const tokens = item.tokens ?? [];
  const [order, setOrder] = useKept<number[]>(() => [], props, (v): v is number[] => isArr<number>((x) => typeof x === "number")(v) && v.length <= tokens.length);
  const available = tokens.map((_, index) => index).filter((index) => !order.includes(index));
  return <>
    <p className="text-sm text-foreground-secondary">Choose the words in order. Select a placed word to take it back.</p>
    <ol aria-label="Your sentence" aria-live="polite" className="flex min-h-20 flex-wrap content-center items-center gap-2 rounded-lg border border-dashed border-border-control bg-surface-panel p-3">
      {order.length === 0 && <li className="text-sm text-foreground-secondary">Your words will appear here.</li>}
      {order.map((index, position) => <li key={index} className="max-w-full">
        <Button variant="outline" size="sm" disabled={busy} className={CHIP} aria-label={`Remove ${tokens[index]}, word ${position + 1}`}
          onClick={() => setOrder(order.filter((id) => id !== index))}>
          <FormattedText text={tokens[index]} /><X className="size-3.5 shrink-0" aria-hidden="true" />
        </Button>
      </li>)}
    </ol>
    <div role="group" aria-label="Available words" className="flex flex-wrap gap-2">
      {available.map((index) => <Button key={index} variant="outline" className={CHIP} disabled={busy} onClick={() => setOrder([...order, index])}>
        <FormattedText text={tokens[index]} />
      </Button>)}
    </div>
    <Button disabled={busy || order.length !== tokens.length} onClick={() => onSubmit({ answer: order })}>Check answer</Button>
  </>;
}

/** Guided writing: the learner types here and ticks the list. Only the ticks are sent; the text never leaves this page. */
function Guided(props: FormProps) {
  const { item, busy, onSubmit, draft, onDraft } = props;
  const rubric = item.rubric ?? [];
  const [ticks, setTicks] = useKept<boolean[]>(() => rubric.map(() => false), props,
    (v): v is boolean[] => isArr<boolean>((x) => typeof x === "boolean")(v) && v.length === rubric.length);
  return <>
    <div className="space-y-2">
      <label htmlFor="guided-draft" className="block text-sm font-medium">Your writing</label>
      <textarea id="guided-draft" value={draft} onChange={(event) => onDraft(event.target.value)} maxLength={MAX_DRAFT} rows={6}
        autoComplete="off" spellCheck={false} autoCorrect="off" disabled={busy} aria-describedby="guided-private"
        className={inputVariants({ className: "block resize-y text-base" })} />
      <p id="guided-private" className="text-sm text-foreground-secondary">Your writing stays on this page. It is not sent or saved, and it clears when you leave.</p>
    </div>
    <fieldset className="space-y-2" disabled={busy}>
      <legend className="text-sm font-medium">Check your work</legend>
      {rubric.map((line, index) => <label key={index} className={ROW}>
        <input type="checkbox" className="mt-1 size-4 accent-accent" checked={ticks[index]} disabled={busy}
          onChange={() => setTicks(ticks.map((tick, i) => (i === index ? !tick : tick)))} />
        <span><FormattedText text={line} /></span>
      </label>)}
    </fieldset>
    <Button disabled={busy} onClick={() => onSubmit({ checks: ticks })}>Done checking</Button>
  </>;
}

export function PracticeItemCard(props: FormProps) {
  const { item } = props;
  const common = { item, busy: props.busy, onSubmit: props.onSubmit, saved: props.saved, onSave: props.onSave };
  const guided = item.responseType === "short-writing" && Array.isArray(item.rubric);
  return <div className="space-y-4">
    <div className="space-y-1">
      <p className="text-sm text-foreground-secondary">{item.instruction}</p>
      <div className="min-w-0 text-base leading-relaxed text-foreground"><FormattedText text={item.prompt} block /></div>
      {item.context && <p className="text-sm text-foreground-secondary">Setting: <FormattedText text={item.context} /></p>}
    </div>
    {item.responseType === "mc" && <Choice {...common} />}
    {item.responseType === "matching" && <Matching {...common} />}
    {item.responseType === "structured-fields" && <Fields {...common} />}
    {item.responseType === "gap-fill" && <Typed {...common} label="Missing word" />}
    {item.responseType === "ordering" && <Ordering {...common} />}
    {item.responseType === "short-writing" && !guided && <Typed {...common} label="Your sentence" />}
    {guided && <Guided {...props} />}
  </div>;
}

const OUTCOME = {
  correct: { label: "Correct", tone: statusTone.correct, Icon: Check },
  incorrect: { label: "Not quite", tone: statusTone.wrong, Icon: X },
  self_checked: { label: "Checked by you", tone: null, Icon: Check },
} as const;

/** The answer, shown only after it is recorded. Never colour alone: the label and icon carry the result. */
export function PracticeFeedback({ item, outcome, reveal, explanation, feedback, draft }: {
  item: PublicItem;
  outcome: keyof typeof OUTCOME;
  reveal: Record<string, unknown>;
  explanation: string;
  feedback: string | null;
  draft: string;
}) {
  const { label, tone, Icon } = OUTCOME[outcome];
  const text = (key: string) => (typeof reveal[key] === "string" ? (reveal[key] as string) : null);
  const pairs = Array.isArray(reveal.pairs) ? (reveal.pairs as Array<{ left: string; right: string }>) : null;
  const fields = reveal.fields && typeof reveal.fields === "object" ? (reveal.fields as Record<string, string>) : null;
  const example = text("exampleAnswer");
  const answerText = text("answerText");
  return <div className="space-y-4" aria-live="polite">
    <p className={cn("flex items-center gap-2 text-base font-semibold", tone?.text)}><Icon className="size-4 shrink-0" aria-hidden="true" />{label}</p>
    {outcome !== "correct" && <div className="space-y-2 rounded-lg border border-border bg-surface-panel p-4 text-base leading-relaxed">
      {answerText && <p><span className="text-sm text-foreground-secondary">Answer: </span><FormattedText text={answerText} /></p>}
      {pairs && <ul className="space-y-1">{pairs.map((pair, i) => <li key={i}><FormattedText text={pair.left} /> → <FormattedText text={pair.right} /></li>)}</ul>}
      {fields && <ul className="space-y-1">{(item.fields ?? []).map((f) => <li key={f.key}><span className="text-sm text-foreground-secondary">{f.label}: </span>{fields[f.key]}</li>)}</ul>}
    </div>}
    {draft && <div className="space-y-1">
      <p className="text-sm font-medium">Your writing</p>
      <p className="whitespace-pre-wrap rounded-lg border border-border bg-surface-panel p-4 text-base leading-relaxed">{draft}</p>
    </div>}
    {example && <div className="space-y-1">
      <p className="text-sm font-medium">Example</p>
      <p className="whitespace-pre-wrap rounded-lg border border-border bg-surface-panel p-4 text-base leading-relaxed"><FormattedText text={example} /></p>
    </div>}
    {feedback && <p className="text-base"><FormattedText text={feedback} /></p>}
    <p className="text-sm text-foreground-secondary"><FormattedText text={explanation} /></p>
  </div>;
}
