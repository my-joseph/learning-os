"use client";

import Link from "next/link";
import React, { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Check, X } from "lucide-react";
import { FormattedText } from "@/components/FormattedText";
import { Heading } from "@/components/ui/Heading";
import { Button } from "@/components/ui/shadcn/Button";
import { Card } from "@/components/ui/shadcn/Card";
import { inputVariants } from "@/components/ui/shadcn/Input";
import { readSentenceHandoff } from "@/lib/english/sentenceHandoff";
import { makeToken } from "@/lib/english/words/timing";

const API = "/api/english/sentences";
const CHIP = "h-auto min-h-touch max-w-full whitespace-normal break-words text-left";

interface Caps {
  minutes: number;
  maxOrder: number;
  maxWriting: number;
  minWords: number;
  maxWords: number;
  maxWritingChars: number;
}

interface WritingChecks {
  containsWord: boolean;
  wordCount: boolean;
  english: boolean;
  ownSentence: boolean;
}

type CardData =
  | { kind: "confirm"; itemId: string; sentence: string }
  | { kind: "order"; itemId: string; chunks: string[] }
  | { kind: "write"; itemId: string; word: string; scene: string }
  | { kind: "ordered"; matched: boolean; sentence: string }
  | { kind: "written"; checks: WritingChecks }
  | { kind: "done"; reason: "time" | "finished" | "no_words" };

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error("Sentence Builder request failed");
  return response.json() as Promise<T>;
}

function OrderCard({ item, busy, onCheck }: {
  item: Extract<CardData, { kind: "order" }>;
  busy: boolean;
  onCheck: (order: number[]) => void;
}) {
  const [order, setOrder] = useState<number[]>([]);
  const bank = useRef<Array<HTMLButtonElement | null>>([]);
  const chosen = useRef<Array<HTMLButtonElement | null>>([]);
  const check = useRef<HTMLButtonElement | null>(null);
  const focusAfter = useRef<{ bank: number } | { chosen: number } | "check" | null>(null);
  const available = item.chunks.map((_, index) => index).filter((index) => !order.includes(index));

  useEffect(() => {
    const focus = focusAfter.current;
    if (focus === "check") check.current?.focus();
    else if (focus && "bank" in focus) bank.current[focus.bank]?.focus();
    else if (focus) chosen.current[focus.chosen]?.focus();
    focusAfter.current = null;
  }, [order]);

  function add(index: number) {
    const following = available[available.indexOf(index) + 1] ?? available.find((id) => id !== index);
    focusAfter.current = following === undefined ? "check" : { bank: following };
    setOrder([...order, index]);
  }

  function move(event: React.KeyboardEvent, position: number, index: number) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const target = position + (event.key === "ArrowLeft" ? -1 : 1);
    if (target < 0 || target >= order.length) return;
    const next = order.filter((id) => id !== index);
    next.splice(target, 0, index);
    focusAfter.current = { chosen: index };
    setOrder(next);
  }

  return <>
    <p className="text-sm text-foreground-secondary">Choose the chunks in sentence order. Select a placed chunk to remove it, or move it with the arrow keys.</p>
    <section className="space-y-2" aria-label="Your sentence">
      <h3 className="text-sm font-medium">Your sentence</h3>
      <ol className="flex min-h-20 flex-wrap content-center items-center gap-2 rounded-lg border border-dashed border-border-control bg-surface-panel p-3" aria-live="polite">
        {order.length === 0 && <li className="text-sm text-foreground-secondary">Your chunks will appear here.</li>}
        {order.map((index, position) => <li key={index} className="max-w-full">
          <Button ref={(node) => { chosen.current[index] = node; }} variant="outline" size="sm" disabled={busy}
            className={CHIP} aria-label={`Remove ${item.chunks[index]}, chunk ${position + 1}`}
            onKeyDown={(event) => move(event, position, index)}
            onClick={() => {
              focusAfter.current = { bank: index };
              setOrder(order.filter((id) => id !== index));
            }}>
            <FormattedText text={item.chunks[index]} />
            <X className="size-3.5 shrink-0" aria-hidden="true" />
          </Button>
        </li>)}
      </ol>
    </section>
    <div role="group" aria-label="Available chunks" className="flex flex-wrap gap-2">
      {available.map((index) => <Button key={index} ref={(node) => { bank.current[index] = node; }} variant="outline"
        className={CHIP} disabled={busy} onClick={() => add(index)}><FormattedText text={item.chunks[index]} /></Button>)}
    </div>
    <Button ref={check} onClick={() => onCheck(order)} disabled={busy || order.length !== item.chunks.length}>Check order</Button>
  </>;
}

export function WritingFeedback({ checks, caps }: { checks: WritingChecks; caps: Caps }) {
  const rows = [
    [checks.wordCount, `${caps.minWords}–${caps.maxWords} words`, `Use ${caps.minWords}–${caps.maxWords} words without filler.`],
    [checks.english, "Uses English characters", "Write the sentence in English."],
    [checks.ownSentence, "No close match to a bank example", "Try a sentence with more of your own wording."],
  ] as const;
  return <ul className="space-y-2 text-sm" aria-label="Writing checks">
    {!checks.containsWord && <li className="flex items-start gap-2">
      <ArrowRight className="size-4 shrink-0" aria-hidden="true" /> Add the word or one of its forms.
    </li>}
    {rows.map(([passed, success, prompt]) => <li key={success} className="flex items-start gap-2">
      {passed ? <Check className="size-4 shrink-0" aria-hidden="true" /> : <ArrowRight className="size-4 shrink-0" aria-hidden="true" />}
      {passed ? success : prompt}
    </li>)}
  </ul>;
}

const TITLES = {
  confirm: "Is this sentence ready to use?",
  order: "Order the chunks",
  write: "Write your own",
  ordered: "Order checked",
  written: "Sentence checked",
  done: "Session finished",
};

export function SentenceSessionClient({ fromWords }: { fromWords: boolean }) {
  const [caps, setCaps] = useState<Caps | null>(null);
  const [card, setCard] = useState<CardData | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const pending = useRef(false);
  const session = useRef<string | null>(null);
  const section = useRef<HTMLSpanElement>(null);

  useEffect(() => { if (card) section.current?.focus(); }, [card]);

  async function loadCaps() {
    setError(false);
    try {
      const response = await read<{ caps: Caps }>(await fetch(API, { cache: "no-store" }));
      setCaps(response.caps);
    } catch {
      setError(true);
    }
  }

  useEffect(() => { void loadCaps(); }, []);

  async function advance(action: string, fields: Record<string, unknown> = {}) {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError(false);
    try {
      const request = (body: object) => fetch(API, {
        method: "POST", headers: { "content-type": "application/json" },
        cache: "no-store", body: JSON.stringify({ session: session.current, ...body }),
      }).then(read<CardData | { kind: "confirmed" }>);

      const first = await request({ action, ...fields });
      const result = first.kind === "confirmed" ? await request({ action: "next" }) : first;
      if (result.kind === "confirmed") throw new Error("Unexpected sentence response");
      setCard(result);
      setText("");
    } catch {
      setError(true);
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  function start() {
    const handoff = fromWords ? readSentenceHandoff() : null;
    if (fromWords && !handoff) {
      setCard({ kind: "done", reason: "time" });
      return;
    }
    session.current ??= handoff?.session ?? makeToken();
    void advance("start", handoff ? { startedAt: handoff.startedAt, wordDue: handoff.wordDue } : {});
  }

  const title = card?.kind === "written" && card.checks.containsWord
    ? "Checked: contains the word"
    : card ? TITLES[card.kind] : "Practise with your words";

  return <main className="min-h-screen bg-background px-4 py-8 text-foreground sm:px-6 sm:py-12">
    <div className="mx-auto flex max-w-practice flex-col gap-6">
      <header className="space-y-2">
        <Button asChild variant="ghost" size="sm" className="-ml-3 text-foreground-secondary">
          <Link href="/english"><ArrowLeft className="size-4" aria-hidden="true" /> English</Link>
        </Button>
        <Heading className="text-2xl sm:text-3xl">Sentence Builder</Heading>
      </header>
      {!caps && !error && <p role="status" className="text-sm text-foreground-secondary">Loading…</p>}
      {caps && <Card className="space-y-5 p-4 sm:p-6" aria-busy={busy}>
        <Heading variant="section" className="text-xl">
          <span ref={section} tabIndex={-1} className="focus:outline-none">{title}</span>
        </Heading>
        {!card && <>
          <p className="text-sm text-foreground-secondary">{fromWords
            ? "Use the time you have left in My words to practise sentences."
            : `Put chunks in order, then write a sentence of your own. You have up to ${caps.minutes} minutes.`}</p>
          <Button disabled={busy} onClick={start}>{fromWords ? "Continue session" : "Start session"}</Button>
        </>}
        {card?.kind === "confirm" && <>
          <p className="text-sm text-foreground-secondary">Confirm this sentence from your word bank before using it for practice.</p>
          <div className="rounded-lg border border-border bg-surface-panel p-4 text-base leading-relaxed">
            <FormattedText text={card.sentence} />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button disabled={busy} onClick={() => void advance("confirm", { itemId: card.itemId, choice: "confirm" })}>This sentence is correct</Button>
            <Button variant="outline" disabled={busy} onClick={() => void advance("confirm", { itemId: card.itemId, choice: "skip" })}>Skip</Button>
          </div>
        </>}
        {card?.kind === "order" && <OrderCard key={card.itemId} item={card} busy={busy}
          onCheck={(order) => void advance("order", { itemId: card.itemId, order })} />}
        {card?.kind === "ordered" && <>
          <p className="text-sm text-foreground-secondary">{card.matched
            ? "Your order works. Here is the original sentence."
            : "The original is different from your sentence."}</p>
          <div className="rounded-lg border border-border bg-surface-panel p-4 text-base leading-relaxed">
            <FormattedText text={card.sentence} />
          </div>
          <Button disabled={busy} onClick={() => void advance("next")}>Continue</Button>
        </>}
        {card?.kind === "write" && <form className="space-y-4" autoComplete="off"
          onSubmit={(event) => { event.preventDefault(); if (text.trim()) void advance("write", { itemId: card.itemId, text }); }}>
          <div className="space-y-1">
            <p className="text-base">Use <strong><FormattedText text={card.word} /></strong> in a sentence.</p>
            {card.scene && <div className="text-sm text-foreground-secondary"><FormattedText text={card.scene} /></div>}
          </div>
          <div className="space-y-2">
            <label htmlFor="own-sentence" className="block text-sm font-medium">Your sentence</label>
            <textarea id="own-sentence" aria-describedby="sentence-length" value={text} onChange={(event) => setText(event.target.value)}
              autoComplete="off" spellCheck={false} autoCorrect="off" maxLength={caps.maxWritingChars} rows={3} disabled={busy}
              className={inputVariants({ className: "block resize-y text-base" })} />
            <p id="sentence-length" className="text-sm text-foreground-secondary">
              {caps.minWords}–{caps.maxWords} words. Your writing is cleared after the check.
            </p>
          </div>
          <Button type="submit" disabled={busy || !text.trim()}>Check sentence</Button>
        </form>}
        {card?.kind === "written" && <>
          <WritingFeedback caps={caps} checks={card.checks} />
          <Button disabled={busy} onClick={() => void advance("next")}>Continue</Button>
        </>}
        {card?.kind === "done" && <>
          <p className="text-sm text-foreground-secondary">{card.reason === "no_words"
            ? "Add a word in English to start practising."
            : card.reason === "time" ? "Your time for this session is up." : "You have reached the end of this round."}</p>
          <Button asChild><Link href="/english">Back to English</Link></Button>
        </>}
      </Card>}
      {error && <div className="space-y-2" role="alert">
        <p className="text-sm text-foreground-secondary">Could not load sentence practice.</p>
        {!caps && <Button variant="outline" onClick={() => void loadCaps()}>Retry</Button>}
        {card && card.kind !== "done" && <Button variant="outline" onClick={() => void advance("next")}>Resume session</Button>}
      </div>}
    </div>
  </main>;
}
