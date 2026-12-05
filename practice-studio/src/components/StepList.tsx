"use client";

import React from "react";
import { ListChecks } from "lucide-react";
import type { Step } from "@/types/drill";
import { StepRow } from "./StepRow";
import { MathBlock } from "./MathRender";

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

const groupOf = (step: Step | undefined): string => (typeof step?.group === "string" ? step.group.trim() : "");

/**
 * The box of a run, only when the run ends at the group's real last step. The boundary comes from the FULL step list
 * with the same trimmed labels as `segmentSteps`, so a half-revealed group never shows its box early.
 */
function segmentState(steps: readonly Step[], segment: Segment): readonly string[] | undefined {
  if (groupOf(steps[segment.end]) === segment.group && segment.end < steps.length) return undefined;
  return steps[segment.end - 1]?.state;
}

/**
 * The one step renderer used by MathItemView (via ProblemAssistSection) and WorkedExampleView.
 * - `group`: each contiguous run is an outer card with its heading at the top left and the step cards inside.
 *   The heading is plain text (not collapsible); the card appears with its first shown step and grows as steps
 *   are revealed. Steps without a group are a plain list of step cards.
 * - `op` / `work`: each step card draws its ghost line(s) above the result (see StepRow).
 * - `state`: the "Current equations" box under a group's last step. It shows only once that step is shown, is not a
 *   step (not counted, not selectable, no "Diverged here"), and an ungrouped list never shows it.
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
          <GroupCard key={segment.start} heading={segment.group} state={segmentState(steps, segment)}>
            {rows}
          </GroupCard>
        );
      })}
    </div>
  );
};

/** Outer card for one `group` run; its heading names the section (aria-labelledby). */
const GroupCard: React.FC<{ heading: string; state?: readonly string[]; children: React.ReactNode }> = ({
  heading,
  state,
  children,
}) => {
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
      {state && state.length > 0 && <StateBox heading={heading} lines={state} />}
    </section>
  );
};

/** "Current equations" box: every equation still in play and every value found so far (display only). */
const StateBox: React.FC<{ heading: string; lines: readonly string[] }> = ({ heading, lines }) => (
  <div
    data-step-state=""
    className="mt-space-3 min-w-0 max-w-full select-none rounded-xl border border-dashed border-border bg-surface-raised p-space-3"
  >
    <div className="flex items-center gap-space-1_5 text-xs font-semibold text-muted">
      <ListChecks className="size-space-3_5 shrink-0" aria-hidden="true" />
      <span>Current equations</span>
    </div>
    <ul role="list" aria-label={`Current equations after ${heading}`} className="m-0 min-w-0 list-none p-0 text-center text-sm text-foreground">
      {lines.map((line, i) => (
        <li key={i} className="min-w-0 max-w-full">
          <MathBlock latex={line} />
        </li>
      ))}
    </ul>
  </div>
);
