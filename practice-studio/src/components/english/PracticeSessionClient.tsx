"use client";

import Link from "next/link";
import React, { useEffect, useRef, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { Heading } from "@/components/ui/Heading";
import { Button } from "@/components/ui/shadcn/Button";
import { Card } from "@/components/ui/shadcn/Card";
import { PracticeFeedback, PracticeItemCard } from "@/components/english/PracticeItemCard";
import type {
  AnswerPayload, AnswerResult, PracticeChannel, PracticeMode, PublicItem, ResultsCounts, SessionStart, SessionSummary, UnitRow,
} from "@/lib/english/practiceTypes";

const API = "/api/english/practice";
/** Shorter than the bridge's own 15 s limit, so a silent wait ends in a calm retry rather than a hang. */
export const PRACTICE_TIMEOUT_MS = 12_000;
const LOST = new Set(["lost", "timeout", "unavailable", "internal"]);
const LABEL: Record<PracticeMode, string> = { reading: "Reading", writing: "Writing", combined: "Reading → Writing" };

type Reply<T> = { ok: true; data: T } | { ok: false; code: string };
type Phase = "loading" | "units-error" | "pick" | "starting" | "item" | "submitting" | "lost" | "feedback" | "summary" | "gone";
interface Run {
  mode: PracticeMode;
  unitCode: string;
  sessions: Array<{ channel: PracticeChannel; sessionId: string }>;
  index: number;
  item: PublicItem | null;
  cursor: number;
  total: number;
}
interface PendingAnswer { sessionId: string; itemId: string; payload: AnswerPayload }
interface Totals { reading?: SessionSummary; writing?: SessionSummary }

function unitTitle(row: UnitRow): string {
  const m = /^ENG-T\d+-C(\d+)-U(\d+)$/.exec(row.unitCode);
  const place = m ? `Chapter ${Number(m[1])} · Unit ${Number(m[2])}` : "Unit";
  return `${place}: ${row.archetypes.map((a) => a.name).join(", ")}`;
}

async function post<T>(body: Record<string, unknown> | null, timeoutMs: number): Promise<Reply<T>> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(API, {
      method: body ? "POST" : "GET", cache: "no-store", signal: controller.signal,
      ...(body ? { headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {}),
    });
    const data = (await response.json()) as Record<string, unknown>;
    if (response.ok) return { ok: true, data: data as T };
    return { ok: false, code: typeof data.error === "string" ? data.error : "lost" };
  } catch {
    return { ok: false, code: "lost" };
  } finally {
    clearTimeout(timer);
  }
}

function Axis({ title, summary }: { title: string; summary: SessionSummary }) {
  const graded = summary.correctCount + summary.incorrectCount;
  return <section aria-label={title} className="space-y-1 rounded-lg border border-border bg-surface-panel p-4">
    <h3 className="text-base font-medium">{title}</h3>
    <p className="text-sm text-foreground-secondary">{summary.answeredItems} of {summary.totalItems} answered</p>
    {graded > 0 && <p className="text-base">{summary.correctCount} of {graded} correct</p>}
    {summary.selfCheckedCount > 0 && <p className="text-base">{summary.selfCheckedCount} checked by you</p>}
  </section>;
}

function ResultAxes({ counts }: { counts: ResultsCounts }) {
  const rows = (["reading", "writing"] as const).map((channel) => [channel, counts.byAxis[`grammar:${channel}`]] as const);
  return <div className="grid gap-3 sm:grid-cols-2">
    {rows.map(([channel, axis]) => <section key={channel} aria-label={`${LABEL[channel]} so far`} className="space-y-1 rounded-lg border border-border bg-surface-panel p-4">
      <h3 className="text-base font-medium">{LABEL[channel]}</h3>
      {axis ? <>
        {axis.gradedTotal > 0 && <p className="text-base">{axis.gradedCorrect} of {axis.gradedTotal} correct</p>}
        {axis.selfChecked > 0 && <p className="text-base">{axis.selfChecked} checked by you</p>}
      </> : <p className="text-sm text-foreground-secondary">Nothing saved yet.</p>}
    </section>)}
  </div>;
}

export function PracticeSessionClient({ timeoutMs = PRACTICE_TIMEOUT_MS, initialUnit }: { timeoutMs?: number; initialUnit?: string }) {
  const [phase, setPhase] = useState<Phase>("loading");
  const [units, setUnits] = useState<UnitRow[]>([]);
  const [unitCode, setUnitCode] = useState(initialUnit ?? "");
  const [mode, setMode] = useState<PracticeMode>("reading");
  const [run, setRun] = useState<Run | null>(null);
  const [answered, setAnswered] = useState<{ item: PublicItem; result: AnswerResult } | null>(null);
  const [draft, setDraft] = useState("");
  const [totals, setTotals] = useState<Totals>({});
  const [counts, setCounts] = useState<ResultsCounts | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const pending = useRef<PendingAnswer | null>(null);
  const inFlight = useRef(false);
  const heading = useRef<HTMLSpanElement>(null);

  useEffect(() => { heading.current?.focus(); }, [phase, run?.item?.itemId]);

  async function loadUnits() {
    setPhase("loading");
    const reply = await post<{ units: UnitRow[] }>(null, timeoutMs);
    if (!reply.ok) return setPhase("units-error");
    setUnits(reply.data.units);
    setUnitCode((current) => (current && reply.data.units.some((row) => row.unitCode === current) ? current : reply.data.units[0]?.unitCode || ""));
    setPhase("pick");
  }

  useEffect(() => { void loadUnits(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const unit = units.find((row) => row.unitCode === unitCode);
  const modeOk = (m: PracticeMode) => !!unit && (m === "combined" ? unit.combinedReadingWriting : unit.selectableChannels.includes(m));
  const busy = phase === "starting" || phase === "submitting";
  /** An answer that may or may not have been recorded: nothing may restart the session until it is settled. */
  const unsettled = phase === "submitting" || phase === "lost";

  async function begin() {
    if (!unit || inFlight.current) return;
    inFlight.current = true;
    setPhase("starting");
    setNotice(null);
    setTotals({});
    setDraft("");
    try {
      if (mode === "combined") {
        const reply = await post<{ sessions: Record<PracticeChannel, SessionStart> }>({ cmd: "start_combined", unitCode }, timeoutMs);
        if (!reply.ok) throw new Error(reply.code);
        const { reading, writing } = reply.data.sessions;
        const first = reading.done ? writing : reading;
        const next: Run = {
          mode, unitCode, sessions: [{ channel: "reading", sessionId: reading.sessionId }, { channel: "writing", sessionId: writing.sessionId }],
          index: reading.done ? 1 : 0, item: first.item, cursor: first.cursor, total: first.totalItems,
        };
        setRun(next);
        if (first.done) await showSummary(next);
        else setPhase("item");
      } else {
        const reply = await post<SessionStart>({ cmd: "start", unitCode, skillChannel: mode }, timeoutMs);
        if (!reply.ok) throw new Error(reply.code);
        const start = reply.data;
        const next: Run = { mode, unitCode, sessions: [{ channel: mode, sessionId: start.sessionId }], index: 0, item: start.item, cursor: start.cursor, total: start.totalItems };
        setRun(next);
        if (start.done) await showSummary(next);
        else setPhase("item");
      }
    } catch (error) {
      setNotice(error instanceof Error && error.message === "channel_not_ready"
        ? "That part is not ready yet. Choose another."
        : "Could not start this practice. Try again.");
      setPhase("pick");
    } finally {
      inFlight.current = false;
    }
  }

  /** Counts for the finished session or pair, with the two axes kept apart. A replaced session falls back to the saved counts. */
  async function showSummary(current: Run) {
    if (current.mode === "combined") {
      const reply = await post<{ reading: SessionSummary; writing: SessionSummary }>({
        cmd: "combined_summary", readingSessionId: current.sessions[0].sessionId, writingSessionId: current.sessions[1].sessionId,
      }, timeoutMs);
      if (reply.ok) { setTotals({ reading: reply.data.reading, writing: reply.data.writing }); return setPhase("summary"); }
      return void (await showSavedCounts());
    }
    return setPhase("summary");
  }

  async function showSavedCounts() {
    const reply = await post<ResultsCounts>({ cmd: "summary" }, timeoutMs);
    setCounts(reply.ok ? reply.data : null);
    setPhase("gone");
  }

  /** Sends the answer. A lost reply is retried by the learner with the very same body; the engine records it once. */
  async function send() {
    const sent = pending.current;
    if (!sent || inFlight.current) return;
    inFlight.current = true;
    setPhase("submitting");
    setNotice(null);
    try {
      const reply = await post<AnswerResult>({ cmd: "answer", sessionId: sent.sessionId, itemId: sent.itemId, ...sent.payload }, timeoutMs);
      if (reply.ok) {
        pending.current = null;
        const item = run?.item;
        if (item) setAnswered({ item, result: reply.data });
        setTotals((t) => ({ ...t, [reply.data.sessionSummary.skillChannel]: reply.data.sessionSummary }));
        setPhase("feedback");
      } else if (LOST.has(reply.code)) {
        setPhase("lost");
      } else if (reply.code === "unknown_session" || reply.code === "session_expired") {
        pending.current = null;
        await showSavedCounts();
      } else if (reply.code === "empty_answer") {
        pending.current = null;
        setNotice("Write an answer first.");
        setPhase("item");
      } else {
        pending.current = null;
        setNotice("This question moved on. Reload it to continue.");
        setPhase("item");
        await resync();
      }
    } finally {
      inFlight.current = false;
    }
  }

  async function resync() {
    const current = run?.sessions[run.index];
    if (!run || !current) return;
    const reply = await post<{ item: PublicItem | null; cursor: number; totalItems: number; done: boolean }>({ cmd: "item", sessionId: current.sessionId }, timeoutMs);
    if (!reply.ok) return reply.code === "unknown_session" || reply.code === "session_expired" ? void (await showSavedCounts()) : undefined;
    setRun({ ...run, item: reply.data.item, cursor: reply.data.cursor, total: reply.data.totalItems });
    if (reply.data.done) return void (await finishSession(run));
    setPhase("item");
  }

  function submit(payload: AnswerPayload) {
    const current = run?.sessions[run.index];
    if (!run?.item || !current || inFlight.current) return;
    pending.current = { sessionId: current.sessionId, itemId: run.item.itemId, payload };
    void send();
  }

  async function finishSession(current: Run) {
    if (current.mode === "combined" && current.index === 0) {
      const writing = current.sessions[1];
      const reply = await post<{ item: PublicItem | null; cursor: number; totalItems: number; done: boolean }>({ cmd: "item", sessionId: writing.sessionId }, timeoutMs);
      if (!reply.ok) return void (await showSavedCounts());
      const next = { ...current, index: 1, item: reply.data.item, cursor: reply.data.cursor, total: reply.data.totalItems };
      setRun(next);
      setAnswered(null);
      setDraft("");
      return reply.data.done ? void (await showSummary(next)) : setPhase("item");
    }
    await showSummary(current);
  }

  async function next() {
    if (!run || !answered || inFlight.current) return;
    const { result } = answered;
    setAnswered(null);
    setDraft("");
    if (result.done) return void (await finishSession(run));
    setRun({ ...run, item: result.nextItem, cursor: result.cursor, total: result.totalItems });
    setPhase("item");
  }

  function backToPicker() {
    if (unsettled || inFlight.current) return;
    pending.current = null;
    setRun(null);
    setAnswered(null);
    setCounts(null);
    setDraft("");
    setNotice(null);
    void loadUnits();
  }

  const channel = run?.sessions[run.index]?.channel;
  const title = phase === "summary" ? "Session finished"
    : phase === "gone" ? "This practice has moved on"
      : run && channel && phase !== "pick" ? `${LABEL[channel]}: question ${Math.min(run.cursor + 1, run.total)} of ${run.total}`
        : "Reading and writing practice";

  return <main className="text-foreground">
    <div className="mx-auto flex max-w-practice flex-col gap-6">
      <header className="space-y-2">
        <Button asChild variant="ghost" size="sm" className="-ml-3 text-foreground-secondary">
          <Link href="/english"><ArrowLeft className="size-4" aria-hidden="true" /> English</Link>
        </Button>
        <Heading className="text-2xl sm:text-3xl">Practice</Heading>
      </header>
      {phase === "loading" && <p role="status" className="text-sm text-foreground-secondary">Loading…</p>}
      {phase === "units-error" && <div role="alert" className="space-y-2">
        <p className="text-sm text-foreground-secondary">Could not load practice units.</p>
        <Button variant="outline" onClick={() => void loadUnits()}>Retry</Button>
      </div>}
      {phase !== "loading" && phase !== "units-error" && <Card className="space-y-5 p-4 sm:p-6" aria-busy={busy}>
        <Heading variant="section" className="text-xl"><span ref={heading} tabIndex={-1} className="focus:outline-none">{title}</span></Heading>
        {notice && <p role="alert" className="text-sm text-foreground-secondary">{notice}</p>}

        {(phase === "pick" || phase === "starting") && (units.length === 0
          ? <p className="text-sm text-foreground-secondary">No practice units are available yet.</p>
          : <>
            <fieldset className="space-y-2" disabled={busy}>
              <legend className="text-sm font-medium">Unit</legend>
              {units.map((row) => <label key={row.unitCode} className="flex min-h-touch cursor-pointer items-start gap-3 rounded-lg border border-border-control bg-surface-panel p-3 text-base transition-colors motion-reduce:transition-none has-[:checked]:border-accent has-[:checked]:bg-surface-selected has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent">
                <input type="radio" name="unit" className="mt-1 size-4 accent-accent" checked={unitCode === row.unitCode}
                  onChange={() => { setUnitCode(row.unitCode); if (!(mode === "combined" ? row.combinedReadingWriting : row.selectableChannels.includes(mode))) setMode("reading"); }} />
                <span>{unitTitle(row)}</span>
              </label>)}
            </fieldset>
            <fieldset className="space-y-2" disabled={busy}>
              <legend className="text-sm font-medium">Practise</legend>
              <div className="flex flex-wrap gap-2">
                {(["reading", "writing", "combined"] as const).map((m) => <label key={m} className="flex min-h-touch cursor-pointer items-center gap-2 rounded-lg border border-border-control bg-surface-panel px-3 py-2 text-base transition-colors motion-reduce:transition-none has-[:checked]:border-accent has-[:checked]:bg-surface-selected has-[:disabled]:opacity-disabled has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent">
                  <input type="radio" name="channel" className="size-4 accent-accent" checked={mode === m} disabled={!modeOk(m)} onChange={() => setMode(m)} />
                  {LABEL[m]}
                </label>)}
              </div>
              {unit && mode !== "combined" && unit.activeSessions[mode] && !unit.activeSessions[mode]!.done && <p className="text-sm text-foreground-secondary">
                You have {unit.activeSessions[mode]!.answeredItems} of {unit.activeSessions[mode]!.totalItems} done today. Start continues from there.
              </p>}
              {mode === "combined" && <p className="text-sm text-foreground-secondary">Reading first, then writing. Each is scored on its own.</p>}
            </fieldset>
            <Button disabled={busy || !modeOk(mode)} onClick={() => void begin()}>{phase === "starting" ? "Starting…" : "Start"}</Button>
          </>)}

        {(phase === "item" || phase === "submitting" || phase === "lost") && run?.item && <>
          <PracticeItemCard key={run.item.itemId} item={run.item} busy={phase !== "item"} onSubmit={submit} draft={draft} onDraft={setDraft} />
          {phase === "submitting" && <p role="status" className="text-sm text-foreground-secondary">Saving your answer…</p>}
          {phase === "lost" && <div role="alert" className="space-y-2">
            <p className="text-sm text-foreground-secondary">We could not confirm that answer. Trying again sends the same answer and it counts once.</p>
            <Button onClick={() => void send()}>Try again</Button>
          </div>}
        </>}

        {phase === "feedback" && answered && <>
          <PracticeFeedback item={answered.item} outcome={answered.result.outcome} reveal={answered.result.reveal}
            explanation={answered.result.explanation} feedback={answered.result.feedback} draft={draft} />
          <Button onClick={() => void next()}>{answered.result.done ? (run?.mode === "combined" && run.index === 0 ? "Continue to writing" : "See results") : "Next question"}</Button>
        </>}

        {phase === "summary" && run && <>
          <div className="grid gap-3 sm:grid-cols-2">
            {run.mode === "combined"
              ? <>{totals.reading && <Axis title="Reading" summary={totals.reading} />}{totals.writing && <Axis title="Writing" summary={totals.writing} />}</>
              : totals[run.mode] && <Axis title={LABEL[run.mode]} summary={totals[run.mode]!} />}
          </div>
          <p className="text-sm text-foreground-secondary">Reading and writing are shown separately on purpose.</p>
        </>}

        {phase === "gone" && <>
          <p className="text-sm text-foreground-secondary">This practice round is no longer open, so we cannot match that last answer. Your saved results are safe.</p>
          {counts ? <ResultAxes counts={counts} /> : <p className="text-sm text-foreground-secondary">We could not load your saved counts right now.</p>}
        </>}

        {(phase === "summary" || phase === "gone" || phase === "item" || phase === "feedback" || phase === "lost" || phase === "submitting") && <div className="flex flex-wrap gap-2">
          <Button variant="outline" disabled={unsettled} onClick={backToPicker}>{phase === "summary" || phase === "gone" ? "Choose another practice" : "Change practice"}</Button>
          {phase === "summary" && <Button asChild variant="ghost"><Link href="/english">Back to English</Link></Button>}
        </div>}
      </Card>}
    </div>
  </main>;
}
