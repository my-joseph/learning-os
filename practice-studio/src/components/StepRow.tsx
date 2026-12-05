"use client";

import React from "react";
import { Flag } from "lucide-react";
import { Button } from "@/components/ui/shadcn/Button";
import { Card } from "@/components/ui/shadcn/Card";
import { Step } from "@/types/drill";
import { statusTone } from "@/lib/statusTone";
import { MathBlock, normalizeLatex } from "./MathRender";
import { GhostMath } from "./GhostMath";
import { buildGhost, buildWorkGhosts } from "@/lib/stepGhost";
import { FormattedText } from "./FormattedText";

interface StepRowProps {
  step: Step;
  index: number;
  /** The line before this step (the previous step's latex). With `step.op` it makes the ghost line. */
  previousLatex?: string | null;
  isDiverged?: boolean;
  onMarkDiverged?: () => void;
}

/**
 * One step: a label line "Step N: explanation" above the card (row action right-aligned on that line),
 * then a card holding only the working line(s) centred and the result centred under them (last line).
 * A step with no `latex` is ONE card that holds the "Step N: explanation" line (no separate label).
 * Ghost order: `op` first, then each `work` line in order. Ghost lines have the same size and colour as the result.
 */
export const StepRow: React.FC<StepRowProps> = ({
  step,
  index,
  previousLatex = null,
  isDiverged = false,
  onMarkDiverged,
}) => {
  const hasLatex = Boolean(step.latex && step.latex.trim());
  // No op ghost unless the step has `op` and the previous line splits cleanly into two sides.
  const opGhost = step.op && previousLatex ? buildGhost(normalizeLatex(previousLatex), step.op) : null;
  const workGhosts = buildWorkGhosts(step.work, normalizeLatex);
  const rowClass = `group step-row ${isDiverged ? "step-row-active" : ""} mb-space-3 last:mb-0 transition-opacity duration-color`;
  const cardBorder = isDiverged ? statusTone.wrong.borderSoft : "group-hover:border-border-control";

  const label = (
    <div className="flex flex-wrap items-start justify-between gap-x-space-3 gap-y-space-1_5">
      <div
        className={`min-w-0 basis-full sm:basis-0 sm:flex-1 text-xs transition-colors ${
          isDiverged
            ? "text-foreground"
            : "text-foreground-subtle dark:text-foreground-control group-hover:text-foreground dark:group-hover:text-foreground"
        }`}
      >
        <span className="font-sans tabular-nums font-normal text-muted mr-space-1_5">
          Step {index + 1}:
        </span>
        <FormattedText text={step.explain} density="compact" />
      </div>
      {onMarkDiverged && (
        <Button
          variant="assistFlag"
          size="assistFlag"
          onClick={(e) => {
            e.stopPropagation();
            onMarkDiverged();
          }}
          className={
            isDiverged
              ? `opacity-visible ${statusTone.wrong.border} ${statusTone.wrong.text} bg-surface-panel`
              : `opacity-hidden group-hover:opacity-visible group-focus-within:opacity-visible focus:opacity-visible max-sm:hidden max-sm:group-hover:inline-flex max-sm:group-focus-within:inline-flex border-border text-muted ${statusTone.wrong.hoverText} ${statusTone.wrong.hoverBorderSoft}`
          }
        >
          <Flag className="size-space-3_5 shrink-0" />
          <span>{isDiverged ? `Diverged at step ${index + 1}` : "Diverged here"}</span>
        </Button>
      )}
    </div>
  );

  // Explain-only step (no latex): ONE card that holds the "Step N: explanation" line, as before.
  if (!hasLatex) {
    return (
      <div data-action={Boolean(onMarkDiverged) || undefined} className={rowClass}>
        <Card variant="assistStep" className={cardBorder}>
          {label}
        </Card>
      </div>
    );
  }

  return (
    // Hover focuses a step; other steps in the list dim via globals.css.
    <div data-latex data-action={Boolean(onMarkDiverged) || undefined} className={`${rowClass} flex flex-col gap-space-1_5`}>
      {label}
      <Card variant="assistStep" className={`p-space-4 ${cardBorder}`}>
        <div className="min-w-0 overflow-x-auto overflow-y-hidden scrollbar-hidden text-center text-sm text-foreground">
          {opGhost && <GhostMath ghost={opGhost} />}
          {workGhosts.map((line, i) => (
            <GhostMath key={i} ghost={line} />
          ))}
          <MathBlock latex={step.latex!} />
        </div>
      </Card>
    </div>
  );
};
