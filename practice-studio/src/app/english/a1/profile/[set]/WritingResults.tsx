"use client";

import React, { useState } from "react";
import { AlertCircle, Check, ChevronDown } from "lucide-react";
import { ListDot } from "@/components/ui/ListDot";
import { Numeral } from "@/components/ui/Numeral";
import { Card } from "@/components/ui/shadcn/Card";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/shadcn/Collapsible";
import { compareProfileDrafts } from "@/lib/englishProfile/diff";
import type { WritingComparison, WritingFeedback } from "@/lib/englishProfile/types";
import { cn } from "@/lib/cn";
import { statusTone, warningTone } from "@/lib/statusTone";

export type DraftSubmission = { draft: string; feedback: WritingFeedback };

/**
 * Writing feedback area. Before a revision it shows the first result. After a revision the
 * NEW result comes first (with what changed), and the first draft is kept below, collapsed.
 */
export function WritingResults({
  first,
  revision,
}: {
  first?: DraftSubmission;
  revision?: DraftSubmission;
}) {
  const [showFirst, setShowFirst] = useState(false);
  if (!first) return <div aria-live="polite" />;

  if (!revision) {
    return (
      <div aria-live="polite" className="space-y-space-4">
        <WritingFeedbackCard title="Your first profile" result={first.feedback} />
      </div>
    );
  }

  const comparison = compareProfileDrafts(
    first.draft,
    first.feedback,
    revision.draft,
    revision.feedback,
  );

  return (
    <div aria-live="polite" className="space-y-space-4">
      <RevisionComparisonCard comparison={comparison} />
      <WritingFeedbackCard title="Your new profile · latest result" result={revision.feedback} />
      <Collapsible open={showFirst} onOpenChange={setShowFirst}>
        <CollapsibleTrigger asChild>
          <button
            type="button"
            className="flex items-center gap-space-2 text-xs font-semibold text-foreground-secondary"
          >
            <span>{showFirst ? "Hide your first profile result" : "Show your first profile result"}</span>
            <ChevronDown
              className={cn("size-3.5 transition-transform", showFirst && "rotate-180")}
              aria-hidden="true"
            />
          </button>
        </CollapsibleTrigger>
        <CollapsibleContent className="pt-space-2">
          <WritingFeedbackCard title="Your first profile" result={first.feedback} />
        </CollapsibleContent>
      </Collapsible>
    </div>
  );
}

export function WritingFeedbackCard({ title, result }: { title: string; result: WritingFeedback }) {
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
          <p className={cn("text-xs font-semibold", warningTone.text)}>What to fix (up to 2)</p>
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
                {check.label} · {check.passed ? "Met" : "Not met yet"}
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

export function RevisionComparisonCard({ comparison }: { comparison: WritingComparison }) {
  const fixed = comparison.checkChanges.filter((change) => change.status === "fixed");
  const open = comparison.checkChanges.filter(
    (change) => change.status === "still_needs_work" || change.status === "regressed",
  );
  const kept = comparison.checkChanges.filter((change) => change.status === "still_passing");

  return (
    <Card variant="assistStep" className="space-y-space-3">
      <div className="flex flex-wrap items-center justify-between gap-space-2">
        <h3 className="text-sm font-semibold text-foreground">What changed</h3>
        <span className="text-xs text-foreground-secondary">{comparison.summary}</span>
      </div>

      <div className="grid gap-space-3 sm:grid-cols-2">
        <ChangeList
          title="Fixed"
          empty="No check changed from not met to met."
          items={fixed.map((change) => change.label)}
          positive
        />
        <ChangeList
          title="Still open"
          empty="Nothing is open. All checks are met."
          items={open.map((change) =>
            change.status === "regressed" ? `${change.label} (not met now)` : change.label,
          )}
        />
      </div>
      {kept.length > 0 && (
        <p className="text-xs text-foreground-secondary">
          Still met: {kept.map((change) => change.label).join(" · ")}
        </p>
      )}

      {(comparison.removedLines.length > 0 || comparison.addedLines.length > 0) && (
        <div className="space-y-space-2 text-xs">
          {comparison.removedLines.length > 0 && (
            <div className="space-y-space-1">
              <p className="font-semibold text-foreground-secondary">Before</p>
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
              <p className="font-semibold text-foreground-secondary">After</p>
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

function ChangeList({
  title,
  items,
  empty,
  positive,
}: {
  title: string;
  items: string[];
  empty: string;
  positive?: boolean;
}) {
  return (
    <div
      className={cn(
        "space-y-space-1 rounded-lg p-space-3 text-xs",
        positive ? statusTone.correct.softCard : statusTone.wrong.softCard,
      )}
    >
      <p className={cn("font-semibold", positive ? statusTone.correct.text : statusTone.wrong.text)}>
        {title}
      </p>
      {items.length === 0 ? (
        <p className="text-foreground-secondary">{empty}</p>
      ) : (
        <ul className="space-y-space-1 text-foreground">
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
