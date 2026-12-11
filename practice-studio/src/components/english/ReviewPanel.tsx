"use client";

import React, { useEffect, useId, useState } from "react";
import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { Numeral } from "@/components/ui/Numeral";
import { ListRow } from "@/components/ui/ListRow";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { Button } from "@/components/ui/shadcn/Button";
import { Skeleton } from "@/components/ui/shadcn/Skeleton";
import { useReviewGate } from "@/components/english/ReviewGate";
import { reviewHref } from "@/lib/english/reviewTarget";
import { publicDue, publicWrong, type ReviewChannel, type ReviewDue, type ReviewWrong } from "@/lib/english/reviewRows";

const API = "/api/english/practice";
const CHANNELS: readonly ReviewChannel[] = ["reading", "writing"];
const LABEL: Record<ReviewChannel, string> = { reading: "Reading", writing: "Writing" };

async function ask(cmd: string): Promise<Record<string, unknown> | null> {
  try {
    const response = await fetch(API, { method: "POST", cache: "no-store", headers: { "content-type": "application/json" }, body: JSON.stringify({ cmd }) });
    const data = (await response.json()) as Record<string, unknown>;
    return response.ok ? data : null;
  } catch {
    return null;
  }
}

type Load = { state: "loading" } | { state: "error" } | { state: "ready"; due: ReviewDue; wrong: ReviewWrong };

/**
 * The English right panel: how many reviews are due, what the learner keeps getting wrong, and Practise.
 * It is the Math panel's pattern (Due today, then a collapsible "What I get wrong") with the same components and tokens.
 * It shows plain names and counts only. The list stays closed while a question is open, so it can never hint at an answer.
 */
export function EnglishReviewPanel({ embedded = false, onNavigate }: { embedded?: boolean; onNavigate?: () => void }) {
  const { questionOpen, refreshKey } = useReviewGate();
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [expanded, setExpanded] = useState(true);
  const listId = useId();

  useEffect(() => {
    let live = true;
    void (async () => {
      const [due, wrong] = await Promise.all([ask("review_due"), ask("wrong_list")]);
      if (!live) return;
      setLoad(due && wrong ? { state: "ready", due: publicDue(due), wrong: publicWrong(wrong) } : { state: "error" });
    })();
    return () => { live = false; };
  }, [refreshKey]);

  const open = expanded && !questionOpen && load.state === "ready";
  const due = load.state === "ready" ? load.due : null;
  const wrong = load.state === "ready" ? load.wrong : null;
  const channels = CHANNELS.filter((channel) => (due?.byChannel[channel] ?? 0) > 0 || (wrong?.entries.some((row) => row.skillChannel === channel) ?? false));

  const content = (
    <>
      <section aria-labelledby={`${listId}-due`} className="min-w-0 space-y-space-2_5 pb-space-4">
        <h2 id={`${listId}-due`} className="text-sm font-semibold text-foreground">Due today</h2>
        {load.state === "loading" && (
          <div role="status" aria-label="Loading review" className="space-y-space-2_5">
            <Skeleton className="h-space-3_5 w-32 rounded" />
            <Skeleton className="h-10 w-full rounded-xl" />
          </div>
        )}
        {load.state === "error" && <p role="status" className="text-xs text-foreground-secondary">Could not load your review.</p>}
        {due && due.dueCount > 0 && (
          <p className="break-words font-sans text-xs leading-relaxed tabular-nums text-foreground-secondary">
            <Numeral variant="lg" className="leading-none text-foreground">{due.dueCount}</Numeral>
            {" "}due{CHANNELS.filter((channel) => due.byChannel[channel] > 0).map((channel) => ` · ${LABEL[channel].toLowerCase()} ${due.byChannel[channel]}`).join("")}
          </p>
        )}
        {due && due.dueCount === 0 && (
          <p className="text-xs leading-relaxed text-foreground-secondary">
            {channels.length > 0 ? "Nothing due today. You can still practise what you miss." : "Nothing to review yet. Questions you miss come back here."}
          </p>
        )}
        {channels.map((channel) => (
          <Button key={channel} asChild variant="primary" size="compact" className="w-full rounded-xl px-3.5 text-xs">
            <Link href={reviewHref(channel)} prefetch={false} onClick={onNavigate}>
              <span>Practise {LABEL[channel].toLowerCase()}</span>
              <ChevronRight aria-hidden="true" className="size-space-3_5 shrink-0" />
            </Link>
          </Button>
        ))}
      </section>

      <section aria-labelledby={`${listId}-wrong`} className="min-w-0 pt-space-4">
        <h2 id={`${listId}-wrong`}>
          <SectionHeader
            expanded={open}
            controls={listId}
            disabled={questionOpen || load.state !== "ready"}
            onClick={() => setExpanded((value) => !value)}
            className="min-h-touch text-sm font-semibold text-foreground disabled:text-foreground-secondary lg:min-h-control-sm"
          >
            What I get wrong
          </SectionHeader>
        </h2>
        {questionOpen && <p className="px-space-1_5 text-xs text-foreground-secondary">Opens after you answer.</p>}
        <div id={listId} hidden={!open}>
          {open && wrong && (wrong.entries.length === 0 ? (
            <p className="px-space-1_5 text-xs text-foreground-secondary">Nothing you keep getting wrong yet.</p>
          ) : (
            <ul className="divide-y divide-border">
              {wrong.entries.map((row, index) => (
                <ListRow key={`${row.skillChannel}-${row.name}-${index}`} asChild variant="summary" size="md">
                  <li>
                    <div className="min-w-0 space-y-space-0_5 [overflow-wrap:anywhere]">
                      <p className="text-foreground">{row.name}</p>
                      <p className="tabular-nums text-foreground-secondary">
                        {LABEL[row.skillChannel]} · missed {row.misses} {row.misses === 1 ? "time" : "times"}{row.recurring ? " · keeps coming back" : ""}
                      </p>
                    </div>
                  </li>
                </ListRow>
              ))}
            </ul>
          ))}
        </div>
      </section>
    </>
  );

  return embedded
    ? <div className="min-w-0 max-w-full divide-y divide-border overflow-x-hidden">{content}</div>
    : <div aria-label="Review" className="min-w-0 max-w-full divide-y divide-border overflow-x-hidden">{content}</div>;
}
