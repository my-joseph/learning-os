"use client";

import React from "react";
import type { Step } from "@/types/drill";
import { StepRow } from "./StepRow";

interface StepListProps {
  steps: readonly Step[];
  /** Show only the first `count` steps (worked-example reveal). Defaults to all. */
  count?: number;
  /** The line before step 1 (the given equation), so an `op` on step 1 can draw its ghost. Optional. */
  firstLine?: string | null;
  /** Per-step row props (diverged flag and handler in the problem view). */
  rowProps?: (index: number) => { isDiverged?: boolean; onMarkDiverged?: () => void };
}

interface Segment {
  group: string;
  start: number;
  end: number;
}

/** Contiguous runs of steps by `group`; a step without a group is its own plain run (group ""). */
function segmentSteps(shown: readonly Step[]): Segment[] {
  const segments: Segment[] = [];
  shown.forEach((step, index) => {
    const group = typeof step.group === "string" ? step.group.trim() : "";
    const last = segments[segments.length - 1];
    if (last && last.group === group) last.end = index + 1;
    else segments.push({ group, start: index, end: index + 1 });
  });
  return segments;
}

/**
 * The one step renderer used by MathItemView (via ProblemAssistSection) and WorkedExampleView.
 * - `group`: each contiguous run is an outer card with its heading at the top left and the step cards inside.
 *   The heading is plain text (not collapsible); the card appears with its first shown step and grows as steps
 *   are revealed. Steps without a group are a plain list of step cards.
 * - `op` / `work`: each step card draws its ghost line(s) above the result (see StepRow).
 */
export const StepList: React.FC<StepListProps> = ({ steps, count, firstLine = null, rowProps }) => {
  const shown = steps.slice(0, count ?? steps.length);
  const row = (index: number) => (
    <StepRow
      key={index}
      step={shown[index]}
      index={index}
      previousLatex={index > 0 ? shown[index - 1].latex ?? null : firstLine}
      {...(rowProps ? rowProps(index) : {})}
    />
  );
  return (
    // data-step-list: hovering a step dims the other steps across the whole list (globals.css).
    <div data-step-list="">
      {segmentSteps(shown).map((segment) => {
        const rows = [];
        for (let index = segment.start; index < segment.end; index += 1) rows.push(row(index));
        if (!segment.group) return <React.Fragment key={segment.start}>{rows}</React.Fragment>;
        return (
          <GroupCard key={segment.start} heading={segment.group}>
            {rows}
          </GroupCard>
        );
      })}
    </div>
  );
};

/** Outer card for one `group` run; its heading names the section (aria-labelledby). */
const GroupCard: React.FC<{ heading: string; children: React.ReactNode }> = ({ heading, children }) => {
  const headingId = React.useId();
  return (
    <section
      data-step-group-card=""
      aria-labelledby={headingId}
      className="mb-space-3 last:mb-0 rounded-2xl border border-border bg-surface-panel p-space-3"
    >
      <div
        id={headingId}
        role="heading"
        aria-level={4}
        data-step-group=""
        className="pb-space-2 text-sm font-semibold text-foreground"
      >
        {heading}
      </div>
      {children}
    </section>
  );
};
