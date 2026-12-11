"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Check, CircleHelp, X } from "lucide-react";
import { NewWordButton, WORD_ADDED_EVENT } from "@/components/english/NewWordDialog";
import { useReviewGate } from "@/components/english/ReviewGate";
import { Button } from "@/components/ui/shadcn/Button";
import { Card } from "@/components/ui/shadcn/Card";
import { Heading } from "@/components/ui/Heading";
import { saveSentenceHandoff } from "@/lib/english/sentenceHandoff";
import { statusTone } from "@/lib/statusTone";
import { buildQueue, feedbackFor, requeueMissed, SPEED_INTRO, timeUp, type Feedback, type QueueEntry } from "@/lib/english/words/sessionModel";
import { CALIBRATION_WORDS, getDeviceId, ItemTimer, makeToken } from "@/lib/english/words/timing";
import type {
  AnswerBody, AnswerMode, MeetCard, PublicWordItem, WordAnswerResponse, WordItemResponse, WordListResponse, WordPlan, WordSummary,
} from "@/lib/english/words/types";

const API = "/api/english/words";
const LIST_LABEL = { slipping: "Slipping words", exhausted: "Words out of fresh items", missing: "Words with no item yet" } as const;
type ListKey = keyof typeof LIST_LABEL;
type View = "home" | "run" | "calibrate" | "summary";
type Phase = "asking" | "slip" | "answered";
interface Stats { answered: number; correct: number; slips: number; alternatives: number; wrong: number; met: number; speed: number; timeBox: boolean }
const NO_STATS: Stats = { answered: 0, correct: 0, slips: 0, alternatives: 0, wrong: 0, met: 0, speed: 0, timeBox: false };

class BridgeRequestError extends Error {
  code?: string;
  constructor(status: number, code?: string) {
    super(String(status));
    this.code = code;
  }
}

async function send<T>(body: object): Promise<T> {
  const response = await fetch(API, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  if (!response.ok) {
    let code: string | undefined;
    try {
      const data = (await response.json()) as { error?: string };
      if (typeof data?.error === "string") code = data.error;
    } catch {
      // Ignore non-JSON error bodies.
    }
    throw new BridgeRequestError(response.status, code);
  }
  return response.json() as Promise<T>;
}

const toneClass: Record<Feedback["tone"], string> = {
  correct: statusTone.correct.text,
  almost: statusTone.assisted.text,
  alternative: statusTone.assisted.text,
  wrong: statusTone.wrong.text,
  neutral: statusTone.notTried.text,
};

function FeedbackLine({ feedback }: { feedback: Feedback }) {
  const icon = feedback.tone === "correct" ? <Check aria-hidden="true" className="size-4" />
    : feedback.tone === "wrong" ? <X aria-hidden="true" className="size-4" /> : <CircleHelp aria-hidden="true" className="size-4" />;
  return <p role="status" aria-live="polite" className={`flex items-start gap-2 text-sm font-semibold ${toneClass[feedback.tone]}`}>
    {icon}<span>{feedback.message}</span>
  </p>;
}

function Shell({ children }: { children: React.ReactNode }) {
  return <main className="text-foreground">
    <div className="mx-auto flex max-w-practice flex-col gap-6">
      <header className="space-y-2">
        <p className="font-mono text-xs text-foreground-secondary">English · My words</p>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Heading className="text-2xl sm:text-3xl">My words</Heading>
        </div>
        <p className="text-sm text-foreground-secondary">A short session of about 10 minutes with the words you collected. It runs on this computer and your records hold no words.</p>
      </header>
      {children}
    </div>
  </main>;
}

function Notice({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return <Card className="space-y-3 p-5 sm:p-6"><Heading variant="section">{title}</Heading>{children && <div className="space-y-2 text-sm text-foreground-secondary">{children}</div>}{action}</Card>;
}

export function WordSessionClient() {
  const [device, setDevice] = useState<string | null>(null);
  const [plan, setPlan] = useState<WordPlan | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [reload, setReload] = useState(0);
  const [openNotice, setOpenNotice] = useState<"no_bank" | "empty_bank" | null>(null);
  const reloadPlan = () => setReload((value) => value + 1);
  // The header "+" (New word) lives outside this page; it announces a saved word here.
  useEffect(() => {
    const onWordAdded = () => setReload((value) => value + 1);
    window.addEventListener(WORD_ADDED_EVENT, onWordAdded);
    return () => window.removeEventListener(WORD_ADDED_EVENT, onWordAdded);
  }, []);
  const [view, setView] = useState<View>("home");
  const [queue, setQueue] = useState<QueueEntry[]>([]);
  const [index, setIndex] = useState(0);
  const [current, setCurrent] = useState<{ item: PublicWordItem; card?: MeetCard } | null>(null);
  const [itemError, setItemError] = useState(false);
  const [submitError, setSubmitError] = useState<boolean | "empty_answer">(false);
  const [retryTick, setRetryTick] = useState(0);
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [hint, setHint] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("asking");
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [stats, setStats] = useState<Stats>(NO_STATS);
  const [speedLeft, setSpeedLeft] = useState<QueueEntry[]>([]);
  const [calibrationCount, setCalibrationCount] = useState(0);
  const [calibrationText, setCalibrationText] = useState("");
  const [calibrationError, setCalibrationError] = useState(false);
  const [summary, setSummary] = useState<WordSummary | null>(null);
  const [summaryError, setSummaryError] = useState(false);
  const [lists, setLists] = useState<Partial<Record<ListKey, string[]>>>({});
  const sessionRef = useRef(makeToken());
  const startedAt = useRef(0);
  const wordDue = useRef(0);
  const timer = useRef<ItemTimer | null>(null);
  const continueRef = useRef<HTMLButtonElement | null>(null);
  const attemptKey = useRef(makeToken());
  const entry = view === "run" ? queue[index] : undefined;
  const { setQuestionOpen } = useReviewGate();
  const questionOpen = view === "run" && current !== null && phase !== "answered";
  useEffect(() => { setQuestionOpen(questionOpen); }, [questionOpen, setQuestionOpen]);
  useEffect(() => () => setQuestionOpen(false), [setQuestionOpen]);

  useEffect(() => { setDevice(getDeviceId(typeof window === "undefined" ? null : window.localStorage)); }, []);
  useEffect(() => {
    if (!device) return;
    let active = true;
    setLoadError(false);
    fetch(`${API}?view=plan&device=${encodeURIComponent(device)}`, { cache: "no-store" })
      .then(async (response) => { if (!response.ok) throw new Error("plan"); return response.json() as Promise<WordPlan>; })
      .then((data) => { if (active) setPlan(data); })
      .catch(() => { if (active) setLoadError(true); });
    return () => { active = false; };
  }, [device, reload]);

  // Load the one item for the current step. The server sends only that item, never the queue's text.
  const entryId = entry?.id;
  useEffect(() => {
    if (!entry) return;
    let active = true;
    setCurrent(null); setItemError(false); setSubmitError(false); setText(""); setSelected(null); setHint(null); setPhase("asking"); setFeedback(null);
    attemptKey.current = makeToken();
    send<WordItemResponse>(entry.mode === "new"
      ? { action: "item", wordId: entry.wordId, stage: 1 }
      : { action: "item", wordId: entry.wordId, itemId: entry.itemId, mode: entry.mode })
      .then((data) => { if (active) { setCurrent(data); timer.current = new ItemTimer(); } })
      .catch((error) => {
        if (!active) return;
        if (error instanceof BridgeRequestError && error.code === "time_box") void openSummary(true);
        else setItemError(true);
      });
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entryId, view, retryTick]);

  useEffect(() => {
    if (view !== "run" && view !== "calibrate") return;
    const flag = () => timer.current?.hidden();
    const onVisibility = () => { if (document.hidden) flag(); };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("blur", flag);
    return () => { document.removeEventListener("visibilitychange", onVisibility); window.removeEventListener("blur", flag); };
  }, [view]);
  useEffect(() => { if (phase === "answered") continueRef.current?.focus(); }, [phase]);

  const openSummary = useCallback(async (box = false) => {
    setView("summary"); setSummary(null); setSummaryError(false); setLists({});
    if (box) setStats((previous) => ({ ...previous, timeBox: true }));
    try { setSummary(await fetch(`${API}?view=summary`, { cache: "no-store" }).then((response) => { if (!response.ok) throw new Error("summary"); return response.json() as Promise<WordSummary>; })); }
    catch { setSummaryError(true); }
  }, []);

  async function begin() {
    if (!plan || busy) return;
    const built = buildQueue(plan);
    const totalMs = (plan.caps.minutes ?? 10) * 60_000;
    let remainingMs = totalMs;
    setBusy(true);
    try {
      const started = await send<{ remainingMs?: number }>({ action: "start" });
      if (typeof started.remainingMs === "number") remainingMs = started.remainingMs;
    } catch (error) {
      if (error instanceof BridgeRequestError && error.code === "time_box") {
        void openSummary(true);
        return;
      }
      setLoadError(true);
      return;
    } finally {
      setBusy(false);
    }
    sessionRef.current = makeToken();
    startedAt.current = Date.now() - Math.max(0, totalMs - remainingMs);
    wordDue.current = 0; setStats(NO_STATS); setIndex(0);
    setSpeedLeft(built.speed);
    if (built.retrieval.length) { setQueue(built.retrieval); setView("run"); } else afterRetrieval(built.speed, false);
  }

  function afterRetrieval(speed: QueueEntry[], expired: boolean) {
    if (!expired && speed.length) {
      if ((plan?.speed?.calibrationNeeded ?? 0) > 0) { setCalibrationCount(0); setCalibrationText(""); setView("calibrate"); timer.current = new ItemTimer(); return; }
      setQueue(speed); setIndex(0); setView("run"); return;
    }
    void openSummary(expired);
  }

  function next() {
    const expired = timeUp(startedAt.current, Date.now(), plan?.caps.minutes ?? 10);
    const following = index + 1;
    if (entry?.mode === "speed") {
      if (following >= queue.length || expired) void openSummary(expired && following < queue.length); else setIndex(following);
      return;
    }
    if (entry?.mode === "due") wordDue.current += 1;
    if (following >= queue.length || expired) {
      afterRetrieval(speedLeft, expired);
    } else setIndex(following);
  }

  async function meetSeen() {
    if (!entry || busy) return;
    setBusy(true); setSubmitError(false);
    try {
      await send({ action: "meet", wordId: entry.wordId, session: sessionRef.current, attemptKey: attemptKey.current });
      setStats((previous) => ({ ...previous, met: previous.met + 1 }));
      next();
    } catch (error) {
      if (error instanceof BridgeRequestError && error.code === "time_box") void openSummary(true);
      else setSubmitError(true);
    } finally { setBusy(false); }
  }

  async function showHint() {
    if (!current || !entry || busy) return;
    try { const data = await send<{ hint: string }>({ action: "hint", wordId: entry.wordId, itemId: current.item.itemId, session: sessionRef.current }); setHint(data.hint); } catch { setHint(""); }
  }

  async function submit() {
    if (!current || !entry || busy || phase === "answered") return;
    const choices = current.item.options;
    const answer = choices ? (selected === null ? "" : choices[selected]) : text;
    if (!answer.trim()) return;
    const timing = timer.current?.finish() ?? { latencyMs: null, totalMs: 0, idle: false, tabSwitch: false };
    const mode: AnswerMode = entry.mode === "speed" ? "speed" : phase === "slip" ? "retry" : "due";
    const body: AnswerBody = {
      action: "answer", wordId: entry.wordId, itemId: current.item.itemId, answer, session: sessionRef.current, attemptKey: attemptKey.current, mode,
      latencyMs: choices ? null : timing.latencyMs, firstTry: mode !== "retry" && !entry.retest, idle: timing.idle, tabSwitch: timing.tabSwitch,
      ...(device ? { device } : {}),
    };
    setBusy(true); setSubmitError(false);
    try {
      const data = await send<WordAnswerResponse>(body);
      attemptKey.current = makeToken();
      timer.current = new ItemTimer();
      if (data.result === "spelling_slip" && mode === "due") {
        setStats((previous) => ({ ...previous, slips: previous.slips + 1 }));
        setFeedback(feedbackFor("spelling_slip", undefined, "due", false)); setPhase("slip"); return;
      }
      const returns = mode === "due" && data.result === "wrong" && !entry.retest;
      if (returns) setQueue((previous) => requeueMissed(previous, index));
      setFeedback(feedbackFor(data.result, data.expected, mode === "retry" ? "retry" : mode, returns));
      setPhase("answered");
      setStats((previous) => ({
        ...previous,
        answered: previous.answered + (mode === "speed" ? 0 : 1), speed: previous.speed + (mode === "speed" ? 1 : 0),
        correct: previous.correct + (mode !== "speed" && data.result === "correct" ? 1 : 0),
        alternatives: previous.alternatives + (data.result === "valid_alternative" ? 1 : 0),
        wrong: previous.wrong + (mode !== "speed" && data.result === "wrong" ? 1 : 0),
      }));
    } catch (error) {
      if (error instanceof BridgeRequestError && error.code === "time_box") void openSummary(true);
      else if (error instanceof BridgeRequestError && error.code === "empty_answer") setSubmitError("empty_answer");
      else setSubmitError(true);
    } finally { setBusy(false); }
  }

  async function calibrate() {
    const typed = calibrationText.trim().toLowerCase();
    const target = CALIBRATION_WORDS[calibrationCount % CALIBRATION_WORDS.length];
    if (!device || typed !== target) { setCalibrationError(true); return; }
    const timing = timer.current?.finish();
    if (!timing || timing.latencyMs === null) { setCalibrationError(true); return; }
    setBusy(true); setCalibrationError(false);
    try {
      await send({ action: "calibrate", device, latencyMs: Math.max(1, timing.latencyMs) });
      const done = calibrationCount + 1;
      setCalibrationText(""); timer.current = new ItemTimer();
      if (done >= (plan?.speed?.calibrationNeeded ?? 3)) { setQueue(speedLeft); setIndex(0); setView("run"); } else setCalibrationCount(done);
    } catch (error) {
      if (error instanceof BridgeRequestError && error.code === "time_box") void openSummary(true);
      else setCalibrationError(true);
    } finally { setBusy(false); }
  }

  async function showWords(key: ListKey) {
    try { const data = await send<WordListResponse>({ action: "words", which: key }); setLists((previous) => ({ ...previous, [key]: data.words.map((row) => row.word) })); }
    catch { setLists((previous) => ({ ...previous, [key]: [] })); }
  }

  if (loadError && !openNotice) return <Shell><Card role="alert" className="space-y-3 p-5"><Heading variant="section">Could not load your words</Heading><p className="text-sm text-foreground-secondary">Check that Practice Studio is running on this computer.</p><Button type="button" variant="primary" onClick={() => setReload((value) => value + 1)}>Retry</Button></Card></Shell>;
  if (!plan) return <Shell><p role="status" className="text-foreground-secondary">Loading…</p></Shell>;

  if (view === "summary") {
    const names = summary?.stageNames ?? {};
    return <Shell>
      {stats.timeBox && <Notice title="Time box reached">About {plan.caps.minutes} minutes are up. Words you did not reach stay due for next time.</Notice>}
      {(stats.answered + stats.met + stats.speed + stats.slips > 0) && <Card className="space-y-3 p-5 sm:p-6">
        <Heading variant="section">This session</Heading>
        <p className="text-sm">{stats.answered} answered · {stats.correct} correct · {stats.slips} spelling slips · {stats.alternatives} other words that work · {stats.wrong} to see again · {stats.met} new words met{stats.speed ? ` · ${stats.speed} speed trials` : ""}</p>
        {stats.slips > 0 && <p className="text-sm text-foreground-secondary">A spelling slip costs nothing: the stage does not change.</p>}
      </Card>}
      {summaryError && <Card role="alert" className="space-y-3 p-5"><p className="text-sm">Could not load your progress.</p><Button type="button" variant="outline" onClick={() => void openSummary()}>Retry</Button></Card>}
      {!summary && !summaryError && <p role="status" className="text-foreground-secondary">Loading your progress…</p>}
      {summary?.state === "ok" && <Card className="space-y-4 p-5 sm:p-6">
        <Heading variant="section">My words by stage</Heading>
        <table className="w-full text-sm"><caption className="sr-only">Number of words in each stage</caption>
          <thead><tr className="text-left text-foreground-secondary"><th scope="col" className="py-1">Stage</th><th scope="col" className="py-1 text-right">Words</th></tr></thead>
          <tbody>{Object.entries(summary.byStage ?? {}).map(([stage, count]) => <tr key={stage} className="border-t border-border"><th scope="row" className="py-2 text-left font-normal">{stage} · {names[stage] ?? ""}</th><td className="py-2 text-right tabular-nums">{count}</td></tr>)}
            <tr className="border-t border-border"><th scope="row" className="py-2 text-left font-normal">Not met yet</th><td className="py-2 text-right tabular-nums">{summary.notStarted}</td></tr></tbody>
        </table>
        <ul className="space-y-1 text-sm">
          <li><strong>Fluent:</strong> {summary.fluent} {summary.usableNotMeasured ? `· ${summary.usableNotMeasured} usable, fluent not yet measured` : ""}</li>
          <li><strong>Slipping:</strong> {summary.slipping} word{summary.slipping === 1 ? "" : "s"} missed recently or dropped a stage</li>
          <li><strong>Out of fresh items:</strong> {(summary.exhausted ?? 0) + (summary.missing ?? 0)} ({summary.exhausted} used up, {summary.missing} with no item yet)</li>
        </ul>
        {summary.needsItems && <p className="rounded-xl border border-border bg-surface-panel p-3 text-sm">Some words cannot earn more evidence yet. They need AI-written items or your own usage checks.</p>}
        {summary.usageChecks?.status === "invalid" && <p role="alert" className={`rounded-xl border border-border bg-surface-panel p-3 text-sm ${statusTone.wrong.text}`}>Your usage_checks.json file could not be read, so stage 4 has no items. Check its format in the English word fluency doc.</p>}
        <div className="flex flex-wrap gap-2">{(Object.keys(LIST_LABEL) as ListKey[]).filter((key) => (summary[key] ?? 0) > 0).map((key) => <Button key={key} type="button" variant="outline" onClick={() => void showWords(key)}>Show: {LIST_LABEL[key]}</Button>)}</div>
        {(Object.keys(lists) as ListKey[]).map((key) => <section key={key} aria-label={LIST_LABEL[key]} className="space-y-1 text-sm"><h3 className="font-semibold">{LIST_LABEL[key]}</h3>{lists[key]?.length ? <ul className="list-disc pl-5">{lists[key]!.map((word) => <li key={word}>{word}</li>)}</ul> : <p className="text-foreground-secondary">None.</p>}</section>)}
      </Card>}
      {summary && summary.state !== "ok" && <Notice title="No words yet">Your word bank is empty.</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="primary" onClick={() => { setPlan(null); setView("home"); setReload((value) => value + 1); }}>Back to start</Button>
        {startedAt.current > 0 && <Button asChild variant="outline">
          <a href="/english/sentences?from=words" onClick={() => saveSentenceHandoff({
            session: sessionRef.current, startedAt: startedAt.current, wordDue: Math.min(wordDue.current, plan.caps.maxDueItems),
          })}>Practise sentences</a>
        </Button>}
      </div>
    </Shell>;
  }

  if (view === "calibrate") {
    const target = CALIBRATION_WORDS[calibrationCount % CALIBRATION_WORDS.length];
    const total = plan.speed?.calibrationNeeded ?? 3;
    return <Shell><Card className="space-y-4 p-5 sm:p-6">
      <Heading variant="section">Set your typing baseline</Heading>
      <p className="text-sm text-foreground-secondary">{SPEED_INTRO} First, copy {total} short words so we can compare you with yourself on this device. Trial {calibrationCount + 1} of {total}.</p>
      <form onSubmit={(event) => { event.preventDefault(); void calibrate(); }} className="space-y-3">
        <p className="text-2xl font-semibold" aria-label={`Copy this word: ${target}`}>{target}</p>
        <label className="block space-y-1.5 text-sm font-semibold">Type the word above
          <input autoFocus value={calibrationText} autoComplete="off" autoCapitalize="none" spellCheck={false} onChange={(event) => { timer.current?.keystroke(); setCalibrationText(event.target.value); setCalibrationError(false); }}
            className="block min-h-touch w-full rounded-lg border border-border-control bg-surface-raised px-3 text-base font-normal text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" />
        </label>
        {calibrationError && <p role="alert" className={`text-sm ${statusTone.wrong.text}`}>Not quite: copy the word exactly, then press Enter.</p>}
        <div className="flex flex-wrap gap-2"><Button type="submit" variant="primary" disabled={busy}>Next</Button>
          <Button type="button" variant="ghost" onClick={() => void openSummary()}>Skip the speed round</Button></div>
      </form></Card></Shell>;
  }

  if (view === "run") {
    const total = queue.length;
    const isMeet = entry?.mode === "new";
    return <Shell>
      <p className="text-sm text-foreground-secondary" aria-live="polite">{entry?.mode === "speed" ? "Speed round" : isMeet ? "New word" : "Recall"} · step {Math.min(index + 1, total)} of {total}</p>
      {itemError && <Card role="alert" className="space-y-3 p-5"><p className="text-sm">Could not load this step. Your earlier answers are saved.</p><div className="flex gap-2"><Button type="button" variant="outline" onClick={() => setRetryTick((value) => value + 1)}>Try again</Button><Button type="button" variant="ghost" onClick={() => void openSummary()}>Stop and see progress</Button></div></Card>}
      {!current && !itemError && <p role="status" className="text-foreground-secondary">Loading…</p>}
      {current && isMeet && <Card className="space-y-4 p-5 sm:p-6">
        <Heading variant="section">Meet a new word</Heading>
        <p className="text-3xl font-semibold" data-testid="meet-word">{current.card?.word}</p>
        {current.card?.sentence && <p className="text-base leading-relaxed"><span className="text-foreground-secondary">Your sentence: </span>{current.card.sentence}</p>}
        {current.card?.useFor && <p className="text-base leading-relaxed"><span className="text-foreground-secondary">You would use it to say: </span>{current.card.useFor}</p>}
        {current.card?.meaningTh && <p className="text-base leading-relaxed"><span className="text-foreground-secondary">Thai: </span>{current.card.meaningTh}</p>}
        {(current.card?.metIn || current.card?.originalLine) && <blockquote className="space-y-1 rounded-xl border border-border bg-surface-panel p-3 text-sm leading-relaxed">
          {current.card.metIn && <p><span className="text-foreground-secondary">Where you met it: </span>{current.card.metIn}</p>}
          {current.card.originalLine && <p><span className="text-foreground-secondary">The original line: </span>{current.card.originalLine}</p>}
          <p className="text-xs text-foreground-secondary">Shown on this computer only.</p>
        </blockquote>}
        {submitError && <p role="alert" className={`text-sm ${statusTone.wrong.text}`}>Could not save that. Nothing was lost: press the button again.</p>}
        <Button type="button" variant="primary" disabled={busy} onClick={() => void meetSeen()} autoFocus>I have seen it</Button>
      </Card>}
      {current && !isMeet && <Card className="space-y-4 p-5 sm:p-6">
        {entry?.mode === "speed" && <p className="text-sm text-foreground-secondary">{SPEED_INTRO}</p>}
        <form onSubmit={(event) => { event.preventDefault(); void submit(); }} className="space-y-4"
          onKeyDown={(event) => { const options = current.item.options; if (options && phase !== "answered" && /^[1-9]$/.test(event.key) && Number(event.key) <= options.length && event.target instanceof HTMLElement && event.target.tagName !== "TEXTAREA") { setSelected(Number(event.key) - 1); timer.current?.activity(); } }}>
          <fieldset disabled={busy || phase === "answered"} className="space-y-3">
            <legend className="whitespace-pre-line text-base font-semibold leading-relaxed" data-testid="prompt">{current.item.prompt}</legend>
            {current.item.options ? <div className="grid gap-2" role="radiogroup" aria-label="Choose one answer">
              {current.item.options.map((option, optionIndex) => <label key={option} className={`flex min-h-touch cursor-pointer items-center gap-3 rounded-xl border px-3 py-2 text-sm focus-within:ring-2 focus-within:ring-accent ${selected === optionIndex ? "border-accent bg-accent-tint dark:bg-accent-tint/40" : "border-border-control bg-surface-raised"}`}>
                <input type="radio" name={current.item.itemId} value={optionIndex} checked={selected === optionIndex} onChange={() => { timer.current?.activity(); setSelected(optionIndex); }} aria-label={option} className="size-4 accent-accent-primary" autoFocus={optionIndex === 0 && phase === "asking"} />
                <span className="tabular-nums text-foreground-secondary">{optionIndex + 1}.</span><span>{option}</span>
              </label>)}
              <p className="text-xs text-foreground-secondary">Use the arrow keys or the number keys, then press Enter.</p>
            </div> : <label className="block space-y-1.5 text-sm font-semibold">Your answer
              <input autoFocus value={text} autoComplete="off" autoCapitalize="none" spellCheck={false} maxLength={200} onChange={(event) => { timer.current?.keystroke(); setText(event.target.value); }} onFocus={() => timer.current?.activity()}
                className="block min-h-touch w-full rounded-lg border border-border-control bg-surface-raised px-3 text-base font-normal text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent" />
            </label>}
          </fieldset>
          {feedback && <FeedbackLine feedback={feedback} />}
          {submitError && <p role="alert" className={`text-sm ${statusTone.wrong.text}`}>{submitError === "empty_answer" ? "Enter an answer before checking." : "Could not save that. Nothing was lost: press the button again."}</p>}
          {hint !== null && <p className="text-sm"><span className="text-foreground-secondary">Thai hint (counts as help): </span>{hint || "No hint available."}</p>}
          <div className="flex flex-wrap gap-2">
            {phase !== "answered" && <Button type="submit" variant="primary" disabled={busy || (current.item.options ? selected === null : !text.trim())}>{phase === "slip" ? "Check again" : "Check"}</Button>}
            {phase !== "answered" && current.item.hasHint && hint === null && entry?.mode !== "speed" && <Button type="button" variant="ghost" onClick={() => void showHint()}>Show Thai hint (counts as help)</Button>}
            {phase === "answered" && <Button type="button" variant="primary" ref={continueRef} onClick={next}>Continue</Button>}
            <Button type="button" variant="ghost" onClick={() => void openSummary()}>Stop and see progress</Button>
          </div>
        </form>
      </Card>}
    </Shell>;
  }

  // Home
  // Keep the notice trigger mounted until its dialog closes, even after the plan refreshes.
  const bankState = openNotice ?? plan.state;
  if (bankState === "no_bank" || bankState === "empty_bank") {
    return <Shell>
      <Notice title={bankState === "no_bank" ? "No words yet" : "Your word list is empty"} action={
        <div className="flex flex-wrap gap-2">
          <NewWordButton variant="primary" onAdded={reloadPlan} onOpenChange={(open) => setOpenNotice(open ? bankState : null)} />
          <Button type="button" variant="outline" onClick={reloadPlan}>Check again</Button>
        </div>
      }>
        {plan.onlyDrafts
          ? <p>Your words are drafts. Finish them in Notion (Drafts view), then they will show up here.</p>
          : <p>Add a word here, or import your existing vocabulary with <code>python -m english_engine.vocab_bank sync</code>.</p>}
      </Notice>
    </Shell>;
  }
  const built = buildQueue(plan);
  return <Shell>
    <Card className="space-y-4 p-5 sm:p-6">
      <Heading variant="section">Today</Heading>
      {plan.nothing ? <p className="text-sm">Nothing is due right now{(plan.outOfItems ?? 0) > 0 ? ", and some words are out of fresh items" : ""}. Come back later, or see how your words are doing.</p> : <ul className="space-y-1 text-sm">
        <li><strong>{built.retrieval.filter((e) => e.mode === "due").length}</strong> word{built.retrieval.filter((e) => e.mode === "due").length === 1 ? "" : "s"} to recall (up to {plan.caps.maxDueItems} a session){(plan.deferred ?? 0) > 0 ? `, ${plan.deferred} more wait for next time` : ""}</li>
        <li><strong>{built.retrieval.filter((e) => e.mode === "new").length}</strong> new word{built.retrieval.filter((e) => e.mode === "new").length === 1 ? "" : "s"} (up to {plan.caps.maxNewPerDay} a day; {plan.caps.newToday} met today)</li>
        {built.speed.length > 0 && <li>An optional speed round for {built.speed.length} word{built.speed.length === 1 ? "" : "s"} you know well</li>}
      </ul>}
      {(plan.outOfItems ?? 0) > 0 && !plan.nothing && <p className="text-sm text-foreground-secondary">{plan.outOfItems} word{plan.outOfItems === 1 ? "" : "s"} cannot be asked yet: out of fresh items.</p>}
      <div className="flex flex-wrap gap-2">
        {!plan.nothing && <Button type="button" variant="primary" disabled={busy} onClick={() => void begin()}>Start session</Button>}
        <Button type="button" variant={plan.nothing ? "primary" : "outline"} onClick={() => void openSummary()}>See my progress</Button>
      </div>
    </Card>
  </Shell>;
}
