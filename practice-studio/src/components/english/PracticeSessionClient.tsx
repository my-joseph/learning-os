"use client";

import React, { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Heading } from "@/components/ui/Heading";
import { Button } from "@/components/ui/shadcn/Button";
import { Card } from "@/components/ui/shadcn/Card";
import { PracticeFeedback, PracticeItemCard } from "@/components/english/PracticeItemCard";
import { useReviewGate } from "@/components/english/ReviewGate";
import type { ReviewChannel } from "@/lib/english/reviewRows";
import { PracticeQuestionTimer } from "@/components/english/PracticeQuestionTimer";
import { QuestionNav } from "@/components/english/QuestionNav";
import type {
  AnswerPayload, AnswerResult, ItemReply, PracticeChannel, PracticeMode, PublicItem, ResultsCounts, SessionStart, SessionSummary, UnitRow,
} from "@/lib/english/practiceTypes";
import { practiceHref, readLastPractice, resolvePracticeTarget, type PracticeChannelParam } from "@/lib/english/practiceTarget";
import { summarizeChannelCounts } from "@/lib/english/practiceResults";

const API = "/api/english/practice";
/** Shorter than the bridge's own 15 s limit, so a silent wait ends in a calm retry rather than a hang. */
export const PRACTICE_TIMEOUT_MS = 12_000;
export const ENGLISH_SYNC_TIMEOUT_MS = 48_000;
const LOST = new Set(["lost", "timeout", "unavailable", "internal"]);
const LABEL: Record<PracticeMode, string> = { reading: "Reading", writing: "Writing", combined: "Mixed" };

type Reply<T> = { ok: true; data: T } | { ok: false; code: string };
type Phase = "resolving" | "units-error" | "none" | "failed" | "starting" | "item" | "submitting" | "lost" | "feedback" | "summary" | "gone";
interface Run {
  mode: PracticeMode;
  unitCode: string;
  sessions: Array<{ channel: PracticeChannel; sessionId: string }>;
  index: number;
  item: PublicItem | null;
  cursor: number;
  total: number;
  /** Questions per session, so a position maps to a session and a place in it. */
  sizes: number[];
  /** Questions in earlier sessions of a combined run, so the numbering is one run (Question 1, 2, 3…). */
  offset: number;
  /** Questions in the whole run, across both sessions of a combined run. */
  grand: number;
}
/** An answered question kept on the page so it can be read again: its item, the server's feedback and the guided draft. */
interface Answered { index: number; item: PublicItem; result: AnswerResult; draft: string }
interface PendingAnswer { sessionId: string; itemId: string; payload: AnswerPayload }
interface Totals { reading?: SessionSummary; writing?: SessionSummary }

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

/** Ids of one session, in order, with the answered ones. Without `progress` only the cursor's id is known; the ones before it count as answered earlier. */
function sessionIds(start: SessionStart, base: number): { ids: Array<string | null>; done: string[] } {
  const list = start.progress;
  const known = Array.isArray(list) && list.length === start.totalItems;
  const ids: Array<string | null> = known ? list.map((row) => row.itemId) : Array.from({ length: start.totalItems }, () => null);
  if (start.item && !start.done && ids[start.cursor] === null) ids[start.cursor] = start.item.itemId;
  const done = new Set<string>(known ? list.filter((row) => row.answered).map((row) => row.itemId) : []);
  const upTo = start.done ? start.totalItems : start.cursor;
  for (let k = 0; !known && k < ids.length; k += 1) {
    if (ids[k] === null && k < upTo) ids[k] = `~${base + k}`;
    if (ids[k] !== null && k < upTo) done.add(ids[k]!);
  }
  return { ids, done: Array.from(done) };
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
  const rows = (["reading", "writing"] as const).map((channel) => [channel, summarizeChannelCounts(counts, channel)] as const);
  return <div className="grid gap-3 sm:grid-cols-2">
    {rows.map(([channel, axis]) => <section key={channel} aria-label={`${LABEL[channel]} so far`} className="space-y-1 rounded-lg border border-border bg-surface-panel p-4">
      <h3 className="text-base font-medium">{LABEL[channel]}</h3>
      {axis ? <>
        {axis.gradedTotal > 0 && <p className="text-base">{axis.gradedCorrect} of {axis.gradedTotal} correct</p>}
        {axis.selfChecked > 0 && <p className="text-base">{axis.selfChecked} checked by you</p>}
        {axis.formChecked > 0 && <p className="text-base">{axis.formChecked} form checked</p>}
      </> : <p className="text-sm text-foreground-secondary">Nothing saved yet.</p>}
    </section>)}
  </div>;
}

/**
 * The centre of `/english/practice`: it opens the questions of the unit and skill picked in the sidebar tree
 * (`?unit=&channel=`), with no unit list and no skill choice of its own. With no usable target it first goes to the
 * last practised unit and skill, else the first one that has items.
 */
export function PracticeSessionClient({ timeoutMs = PRACTICE_TIMEOUT_MS, syncTimeoutMs = ENGLISH_SYNC_TIMEOUT_MS, unit, channel, review }: { timeoutMs?: number; syncTimeoutMs?: number; unit?: string; channel?: PracticeChannelParam; review?: ReviewChannel }) {
  const router = useRouter();
  const unitCode = unit ?? "";
  const mode: PracticeMode = review ?? (channel === "mixed" ? "combined" : channel ?? "reading");
  const [phase, setPhase] = useState<Phase>("resolving");
  const [run, setRun] = useState<Run | null>(null);
  const [answered, setAnswered] = useState<{ item: PublicItem; result: AnswerResult } | null>(null);
  const [draft, setDraft] = useState("");
  /** Every question answered in this run, in order. Only answered questions are here, so nothing unanswered can leak. */
  const [history, setHistory] = useState<Answered[]>([]);
  /** The answered question on screen instead of the live one (null = the live question). Never calls the server. */
  const [viewing, setViewing] = useState<number | null>(null);
  const [totals, setTotals] = useState<Totals>({});
  const [counts, setCounts] = useState<ResultsCounts | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [opening, setOpening] = useState(false);
  const [syncState, setSyncState] = useState<Record<string, "idle" | "syncing" | "synced" | "failed" | "empty">>({});
  /** Item ids of the whole run in order (null = not known yet), the answered ones, fetched questions and unsent drafts. */
  const ids = useRef<Array<string | null>>([]);
  const doneIds = useRef(new Set<string>());
  const cache = useRef(new Map<string, PublicItem>());
  const drafts = useRef(new Map<string, string>());
  /** Half-made input per question for every answer form (this visit only, never stored or sent); dropped once the question is answered. */
  const forms = useRef(new Map<string, unknown>());
  const pending = useRef<PendingAnswer | null>(null);
  const inFlight = useRef(false);
  const started = useRef(false);
  const heading = useRef<HTMLSpanElement>(null);
  const syncEpoch = useRef(0);
  const syncController = useRef<AbortController | null>(null);
  const syncInFlight = useRef(false);
  const [syncDetail, setSyncDetail] = useState<Record<string, string>>({});

  useEffect(() => { heading.current?.focus(); }, [phase, run?.item?.itemId, viewing]);

  // Tell the side panel when a question is open (its list of misses stays closed) and when an answer has changed the numbers.
  const { setQuestionOpen, refresh } = useReviewGate();
  useEffect(() => { setQuestionOpen(phase === "item" || phase === "submitting" || phase === "lost"); }, [phase, setQuestionOpen]);
  useEffect(() => () => setQuestionOpen(false), [setQuestionOpen]);
  useEffect(() => { if (phase === "feedback" || phase === "summary") refresh(); }, [phase, refresh]);

  /**
   * Find the target to open and open it. The units list says what has questions, so a URL that names a greyed or unknown
   * unit and skill is never started (it could only fail): it moves to the last practised or first available target
   * instead. That target is always enabled, so the page cannot redirect in a loop. The page is keyed by its target, so
   * the new one starts fresh.
   */
  async function resolveTarget() {
    setPhase("resolving");
    const reply = await post<{ units: UnitRow[] }>(null, timeoutMs);
    if (!reply.ok) return setPhase("units-error");
    const wanted = { unit, channel };
    const target = resolvePracticeTarget(reply.data.units, wanted, readLastPractice());
    if (!target) return setPhase("none");
    if (unit && channel && target.unit === unit && target.channel === channel) return void begin();
    router.replace(practiceHref(target.unit, target.channel));
  }

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    // Review practice has no unit to resolve: it starts the review session for that skill.
    if (review) void begin();
    else void resolveTarget();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const busy = phase === "starting" || phase === "submitting" || opening;
  /** An answer that may or may not have been recorded: nothing may restart the session until it is settled. */
  const unsettled = phase === "submitting" || phase === "lost";

  async function begin() {
    if ((!unit && !review) || inFlight.current) return;
    inFlight.current = true;
    syncInFlight.current = false;
    syncEpoch.current += 1;
    syncController.current?.abort();
    syncController.current = null;
    setSyncState({});
    setSyncDetail({});
    setSyncDetail({});
    setPhase("starting");
    setNotice(null);
    setTotals({});
    setDraft("");
    setHistory([]);
    setViewing(null);
    ids.current = [];
    doneIds.current = new Set();
    cache.current = new Map();
    drafts.current = new Map();
    forms.current = new Map();
    const learn = (starts: SessionStart[]) => {
      let base = 0;
      for (const start of starts) {
        const known = sessionIds(start, base);
        ids.current.push(...known.ids);
        known.done.forEach((id) => doneIds.current.add(id));
        if (start.item) cache.current.set(start.item.itemId, start.item);
        base += start.totalItems;
      }
    };
    try {
      if (review) {
        const reply = await post<SessionStart>({ cmd: "review_practice", skillChannel: review }, timeoutMs);
        if (!reply.ok) throw new Error(reply.code);
        const start = reply.data;
        learn([start]);
        const next: Run = { mode: review, unitCode: "review", sessions: [{ channel: review, sessionId: start.sessionId }], sizes: [start.totalItems], index: 0, item: start.item, cursor: start.cursor, total: start.totalItems, offset: 0, grand: start.totalItems };
        setRun(next);
        if (start.done) await showSummary(next);
        else setPhase("item");
      } else if (mode === "combined") {
        const reply = await post<{ sessions: Record<PracticeChannel, SessionStart> }>({ cmd: "start_combined", unitCode }, timeoutMs);
        if (!reply.ok) throw new Error(reply.code);
        const { reading, writing } = reply.data.sessions;
        const first = reading.done ? writing : reading;
        learn([reading, writing]);
        const next: Run = {
          mode, unitCode, sessions: [{ channel: "reading", sessionId: reading.sessionId }, { channel: "writing", sessionId: writing.sessionId }],
          sizes: [reading.totalItems, writing.totalItems], index: reading.done ? 1 : 0, item: first.item, cursor: first.cursor, total: first.totalItems,
          offset: reading.done ? reading.totalItems : 0, grand: reading.totalItems + writing.totalItems,
        };
        setRun(next);
        if (first.done) await showSummary(next);
        else setPhase("item");
      } else {
        const reply = await post<SessionStart>({ cmd: "start", unitCode, skillChannel: mode }, timeoutMs);
        if (!reply.ok) throw new Error(reply.code);
        const start = reply.data;
        learn([start]);
        const next: Run = { mode, unitCode, sessions: [{ channel: mode, sessionId: start.sessionId }], sizes: [start.totalItems], index: 0, item: start.item, cursor: start.cursor, total: start.totalItems, offset: 0, grand: start.totalItems };
        setRun(next);
        if (start.done) await showSummary(next);
        else setPhase("item");
      }
    } catch (error) {
      const code = error instanceof Error ? error.message : "";
      setNotice(code === "channel_not_ready"
        ? "That part has no questions yet. Choose another one in the sidebar."
        : code === "nothing_to_review"
          ? "Nothing to review right now. Questions you miss come back here."
          : "Could not start this practice. Try again.");
      setPhase("failed");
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
        if (item) {
          setAnswered({ item, result: reply.data });
          const index = (run?.offset ?? 0) + (run?.cursor ?? 0);
          doneIds.current.add(item.itemId);
          forms.current.delete(item.itemId);
          drafts.current.delete(item.itemId);
          ids.current[index] = item.itemId;
          const after = reply.data.nextItem;
          const at = (run?.offset ?? 0) + reply.data.cursor;
          if (after && !reply.data.done && reply.data.cursor < (run?.total ?? 0) && ids.current[at] == null) ids.current[at] = after.itemId;
          if (after) cache.current.set(after.itemId, after);
          setHistory((past) => [...past.filter((entry) => entry.index !== index), { index, item, result: reply.data, draft }]);
        }
        setViewing(null);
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
    const reply = await post<ItemReply>({ cmd: "item", sessionId: current.sessionId }, timeoutMs);
    if (!reply.ok) return reply.code === "unknown_session" || reply.code === "session_expired" ? void (await showSavedCounts()) : undefined;
    const { item } = reply.data;
    if (item) {
      cache.current.set(item.itemId, item);
      ids.current[run.offset + reply.data.cursor] = item.itemId;
    }
    setRun({ ...run, item, cursor: reply.data.cursor, total: reply.data.totalItems });
    if (reply.data.done || !item) return void (await finishRun(run));
    setPhase("item");
  }

  function submit(payload: AnswerPayload) {
    const current = run?.sessions[run.index];
    if (!run?.item || !current || inFlight.current) return;
    pending.current = { sessionId: current.sessionId, itemId: run.item.itemId, payload };
    void send();
  }

  /** Every question is answered: the summary (a combined run asks for its two axes). */
  async function finishRun(current: Run) {
    await showSummary(current);
  }

  /** The question to open after `from`: the next unanswered one, then back to the first unanswered one; null = all answered. */
  function nextUnanswered(from: number): number | null {
    const total = ids.current.length;
    for (let step = 1; step <= total; step += 1) {
      const k = (from + step) % total;
      const id = ids.current[k];
      if (k !== from && id !== null && !doneIds.current.has(id)) return k;
    }
    return null;
  }

  /** Opens an unanswered question by its place in the run. Its text is fetched by item id the first time and then kept. */
  async function open(position: number) {
    if (!run || inFlight.current) return;
    const id = ids.current[position];
    if (!id || doneIds.current.has(id)) return;
    let session = 0;
    let offset = 0;
    while (session < run.sizes.length - 1 && position >= offset + run.sizes[session]) { offset += run.sizes[session]; session += 1; }
    let item = cache.current.get(id) ?? null;
    if (!item) {
      inFlight.current = true;
      setOpening(true);
      try {
        const reply = await post<ItemReply>({ cmd: "item", sessionId: run.sessions[session].sessionId, itemId: id }, timeoutMs);
        if (!reply.ok) {
          if (reply.code === "unknown_session" || reply.code === "session_expired") return void (await showSavedCounts());
          setNotice("Could not open that question. Try again.");
          return;
        }
        item = reply.data.item;
      } finally {
        inFlight.current = false;
        setOpening(false);
      }
      if (!item) { setNotice("That question is already answered."); return; }
      cache.current.set(id, item);
    }
    if (run.item && !doneIds.current.has(run.item.itemId)) drafts.current.set(run.item.itemId, draft);
    setNotice(null);
    setAnswered(null);
    setViewing(null);
    setDraft(drafts.current.get(id) ?? "");
    setRun({ ...run, index: session, offset, total: run.sizes[session], cursor: position - offset, item });
    setPhase("item");
  }

  async function next() {
    if (!run || !answered || inFlight.current) return;
    const target = nextUnanswered(run.offset + run.cursor);
    if (target === null) {
      setAnswered(null);
      setViewing(null);
      setDraft("");
      return void (await finishRun(run));
    }
    await open(target);
  }

  /** Starts the same unit and skill again once a round is over. */
  function again() {
    if (unsettled || inFlight.current) return;
    syncInFlight.current = false;
    pending.current = null;
    syncEpoch.current += 1;
    syncController.current?.abort();
    syncController.current = null;
    setSyncState({});
    setSyncDetail({});
    setRun(null);
    setAnswered(null);
    setCounts(null);
    setDraft("");
    setHistory([]);
    setViewing(null);
    void begin();
  }

  async function syncChannel(channel: PracticeChannel, epoch: number) {
    if (!run || epoch !== syncEpoch.current) return;
    setSyncState((state) => ({ ...state, [channel]: "syncing" }));
    const controller = new AbortController();
    syncController.current = controller;
    const timer = setTimeout(() => controller.abort(), syncTimeoutMs);
    try {
      const response = await fetch("/api/english/sync-notion", { method: "POST", cache: "no-store", signal: controller.signal,
        headers: { "content-type": "application/json" }, body: JSON.stringify({ unitCode: run.unitCode, skillChannel: channel }) });
      const data = await response.json() as Record<string, unknown>;
      if (epoch !== syncEpoch.current) return;
      if (response.ok && (data.pilotSkipped === true || data.dryRun === true || (Number(data.createdCount ?? 0) + Number(data.updatedCount ?? 0) + Number(data.skippedCount ?? 0) > 0 && Number(data.failedCount ?? 0) === 0))) {
        setSyncState((state) => ({ ...state, [channel]: "synced" }));
        setSyncDetail((state) => ({ ...state, [channel]: data.pilotSkipped === true ? "pilot" : data.dryRun === true ? "dry-run" : "synced" }));
      } else if (data.error === "nothing_to_sync") {
        setSyncState((state) => ({ ...state, [channel]: "empty" }));
        setSyncDetail((state) => ({ ...state, [channel]: "No saved results yet to sync" }));
      } else {
        setSyncState((state) => ({ ...state, [channel]: "failed" }));
        setSyncDetail((state) => ({ ...state, [channel]: "Could not sync to Notion. Try again." }));
      }
    } catch {
      if (epoch === syncEpoch.current) {
        setSyncState((state) => ({ ...state, [channel]: "failed" }));
        setSyncDetail((state) => ({ ...state, [channel]: "Could not sync to Notion. Try again." }));
      }
    } finally { clearTimeout(timer); if (syncController.current === controller) syncController.current = null; }
  }

  function syncToNotion() {
    if (!run || syncInFlight.current) return;
    syncInFlight.current = true;
    const epoch = syncEpoch.current;
    const channels = run.mode === "combined" ? (["reading", "writing"] as const) : [run.sessions[0].channel];
    const pendingChannels = channels.filter((channel) => syncState[channel] !== "synced" && syncState[channel] !== "empty");
    void pendingChannels.reduce((promise, channel) => promise.then(() => syncChannel(channel, epoch)), Promise.resolve()).finally(() => { if (epoch === syncEpoch.current) syncInFlight.current = false; });
  }

  const title = phase === "summary" ? "Session finished"
    : phase === "gone" ? "This practice has moved on"
      : review ? `${LABEL[mode]} review` : `${LABEL[mode]} practice`;

  const live = run ? run.offset + run.cursor : 0;
  const entryAt = (k: number) => history.find((entry) => entry.index === k);
  const shown = viewing ?? live;
  const view = viewing !== null ? entryAt(viewing) : undefined;
  const shownItem = view?.item ?? run?.item;
  const navigable = run && shownItem && (phase === "item" || unsettled || phase === "feedback");
  // An earlier answer can only be read if the attempt happened during this visit.
  function adjacentQuestion(direction: -1 | 1): number | null {
    const order = ids.current;
    for (let position = shown + direction; position >= 0 && position < order.length; position += direction) {
      const id = order[position];
      if (entryAt(position) || (id !== null && !doneIds.current.has(id))) return position;
    }
    return null;
  }
  const go = (index: number) => {
    if (inFlight.current) return;
    if (index === live && run?.item && !doneIds.current.has(run.item.itemId)) return setViewing(null);
    if (entryAt(index)) return index === live && phase === "feedback" ? setViewing(null) : setViewing(index);
    void open(index);
  };
  const lastLabel = answered && run ? (() => {
    const target = nextUnanswered(live);
    if (target === null) return "See results";
    return run.mode === "combined" && target >= run.offset + run.total && run.index === 0 ? "Continue to writing" : "Next question";
  })() : "";

  return <main className="text-foreground">
    <div className="mx-auto flex max-w-practice flex-col gap-space-4">
      {phase === "resolving" && <p role="status" className="text-sm text-foreground-secondary">Loading…</p>}
      {phase === "units-error" && <div role="alert" className="space-y-2">
        <p className="text-sm text-foreground-secondary">Could not load practice.</p>
        <Button variant="outline" onClick={() => void resolveTarget()}>Retry</Button>
      </div>}
      {phase === "none" && <p className="text-sm text-foreground-secondary">No practice units are available yet.</p>}
      {phase !== "resolving" && phase !== "units-error" && phase !== "none" && <Card className="space-y-5 p-4 sm:p-6" aria-busy={busy}>
        {navigable ? (
          <div className="flex items-center justify-between gap-space-2 text-xs font-normal text-muted">
            <h1 className="min-w-0 truncate font-sans tabular-nums">
              <span ref={heading} tabIndex={-1} className="focus:outline-none">Question {shown + 1} of {run.grand}</span>
            </h1>
            <PracticeQuestionTimer shownId={shownItem.itemId} activeId={phase === "item" && !opening && viewing === null ? shownItem.itemId : null} />
          </div>
        ) : <Heading><span ref={heading} tabIndex={-1} className="focus:outline-none">{title}</span></Heading>}
        {notice && <p role="alert" className="text-sm text-foreground-secondary">{notice}</p>}
        {phase === "starting" && <p role="status" className="text-sm text-foreground-secondary">Starting…</p>}
        {opening && <p role="status" className="text-sm text-foreground-secondary">Opening question…</p>}
        {phase === "failed" && !notice?.includes("no questions") && !notice?.includes("Nothing to review") && <Button onClick={() => void begin()}>Try again</Button>}

        {view && <PracticeFeedback item={view.item} outcome={view.result.outcome} reveal={view.result.reveal}
          explanation={view.result.explanation} feedback={view.result.feedback} draft={view.draft} />}

        {/* The live question stays mounted while an earlier one is read, so a half-made choice or draft is kept. */}
        <div hidden={viewing !== null} className="space-y-5">
        {(phase === "item" || phase === "submitting" || phase === "lost") && run?.item && <>
          <PracticeItemCard key={run.item.itemId} item={run.item} busy={phase !== "item" || opening} onSubmit={submit} draft={draft} onDraft={setDraft}
            saved={forms.current.get(run.item.itemId)} onSave={(value) => forms.current.set(run.item!.itemId, value)} />
          {phase === "submitting" && <p role="status" className="text-sm text-foreground-secondary">Saving your answer…</p>}
          {phase === "lost" && <div role="alert" className="space-y-2">
            <p className="text-sm text-foreground-secondary">We could not confirm that answer. Trying again sends the same answer and it counts once.</p>
            <Button onClick={() => void send()}>Try again</Button>
          </div>}
        </>}

        {phase === "feedback" && answered && <>
          <PracticeFeedback item={answered.item} outcome={answered.result.outcome} reveal={answered.result.reveal}
            explanation={answered.result.explanation} feedback={answered.result.feedback} draft={draft} />
          <Button disabled={opening} onClick={() => void next()}>{lastLabel}</Button>
        </>}
        </div>

        {phase === "summary" && run && <>
          <div className="grid gap-3 sm:grid-cols-2">
            {run.mode === "combined"
              ? <>{totals.reading && <Axis title="Reading" summary={totals.reading} />}{totals.writing && <Axis title="Writing" summary={totals.writing} />}</>
              : totals[run.mode] && <Axis title={LABEL[run.mode]} summary={totals[run.mode]!} />}
          </div>
          <p className="text-sm text-foreground-secondary">Reading and writing are shown separately on purpose.</p>
          <div className="space-y-2" role="status">
            {(() => {
              const channels = run.mode === "combined" ? (["reading", "writing"] as const) : [run.sessions[0].channel];
              const allDone = channels.every((channel) => syncState[channel] === "synced" || syncState[channel] === "empty");
              const hasSynced = channels.some((channel) => syncState[channel] === "synced");
              const syncing = channels.some((channel) => syncState[channel] === "syncing");
              const retrying = channels.some((channel) => syncState[channel] === "failed");
              const label = allDone && hasSynced ? "Synced to Notion" : syncing ? "Syncing…" : retrying ? (run.mode === "combined" ? "Retry failed sync" : "Retry sync") : "Sync to Notion";
              return <>
                <Button variant={allDone && hasSynced ? "resultSuccess" : "primary"} size={allDone && hasSynced ? "resultAction" : undefined} disabled={syncing || (allDone && hasSynced)} onClick={syncToNotion}>{label}</Button>
                {run.mode === "combined" && <div className="text-sm text-foreground-secondary"><p>Reading: {syncState.reading === "synced" ? `Synced Reading${syncDetail.reading === "dry-run" ? " (dry-run)" : syncDetail.reading === "pilot" ? " (pilot)" : ""}` : syncState.reading === "empty" ? "No saved results yet to sync" : syncState.reading === "failed" ? "Retry Reading" : syncState.reading === "syncing" ? "Syncing Reading…" : "Not synced"}</p><p>Writing: {syncState.writing === "synced" ? `Synced Writing${syncDetail.writing === "dry-run" ? " (dry-run)" : syncDetail.writing === "pilot" ? " (pilot)" : ""}` : syncState.writing === "empty" ? "No saved results yet to sync" : syncState.writing === "failed" ? "Retry Writing" : syncState.writing === "syncing" ? "Syncing Writing…" : "Not synced"}</p></div>}
                {run.mode !== "combined" && syncState[run.sessions[0].channel] === "empty" && <p className="text-sm text-foreground-secondary">No saved results yet to sync</p>}
                {run.mode !== "combined" && syncState[run.sessions[0].channel] === "failed" && <p role="alert" className="text-sm text-foreground-secondary">Could not sync to Notion. Try again.</p>}
              </>;
            })()}
          </div>
        </>}

        {phase === "gone" && <>
          <p className="text-sm text-foreground-secondary">This practice round is no longer open, so we cannot match that last answer. Your saved results are safe.</p>
          {counts ? <ResultAxes counts={counts} /> : <p className="text-sm text-foreground-secondary">We could not load your saved counts right now.</p>}
        </>}

        {(phase === "summary" || phase === "gone") && <div className="flex flex-wrap gap-2">
          <Button variant="outline" disabled={unsettled} onClick={again}>{review ? "Review again" : "Practise this again"}</Button>
        </div>}
      </Card>}
      {navigable && <QuestionNav
        previous={adjacentQuestion(-1)}
        next={adjacentQuestion(1)}
        enabled={!unsettled && !opening}
        onGo={go}
      />}
    </div>
  </main>;
}
