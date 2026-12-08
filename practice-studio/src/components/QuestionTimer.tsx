"use client";

import { Numeral } from "@/components/ui/Numeral";
import React from "react";
import { AnimatePresence, m } from "motion/react";
import { AlarmClock, Clock, Pause, Play, TimerReset } from "lucide-react";
import { formatTimerClock, isOverTimerCap, MAX_ATTEMPT_DURATION_MS } from "@/lib/telemetryTimer";
import { IconButton } from "@/components/ui/shadcn/Button";
import { timerTone, warningTone } from "@/lib/statusTone";
import { fade, presence } from "@/lib/motion";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/shadcn/Tooltip";

export interface QuestionTimerProps {
  /** Current question's recorded duration plus active attempt elapsed time (ms). */
  questionMs: number;
  /** Whole drill/lab total recorded plus active elapsed time (ms). */
  totalMs: number;
  /** Whether the session timer is paused. */
  isPaused?: boolean;
  /** Toggle pause/resume for the session timer. */
  onTogglePause?: () => void;
  /** Reset this question's visible timer back to 00:00 (omitted when locked or unsupported). */
  onResetTimer?: () => void;
}

/** Quiet meta-line timer: this question's time + pause toggle + optional reset; the drill/lab total floats on hover/focus of the clock. */
export const QuestionTimer: React.FC<QuestionTimerProps> = ({
  questionMs,
  totalMs,
  isPaused = false,
  onTogglePause,
  onResetTimer,
}) => {
  const questionClock = formatTimerClock(questionMs);
  const totalClock = formatTimerClock(totalMs);
  // Over the 10-minute attempt cap the clock keeps counting real time; it turns red
  // and adds a text cue so colour is never the only signal. Recording stays capped.
  const isOver = isOverTimerCap(questionMs);
  const overLabel = `over ${MAX_ATTEMPT_DURATION_MS / 60_000} min`;
  const pauseActionLabel = isPaused ? "Resume timer" : "Pause timer";
  const pauseTooltipLabel = isPaused ? "Resume timer (p)" : "Pause timer (p)";

  return (
    <div className="inline-flex items-center gap-space-2 ml-auto shrink-0">
      <span
        className={`inline-flex items-center gap-space-1 text-xs transition-colors ${
          isPaused ? warningTone.text : isOver ? timerTone.overtime : "text-muted"
        }`}
        data-over-cap={isOver ? "true" : undefined}
      >
        <Tooltip>
          <TooltipTrigger asChild>
            <span
              className="relative inline-flex rounded-sm cursor-default focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/50 dark:focus-visible:ring-accent/60"
              tabIndex={0}
              aria-label={isOver ? `Total ${totalClock}, this question is ${overLabel}` : `Total ${totalClock}`}
            >
              {isOver ? (
                <AlarmClock className="size-space-3_5 shrink-0" aria-hidden="true" />
              ) : (
                <Clock className="size-space-3_5 shrink-0" aria-hidden="true" />
              )}
            </span>
          </TooltipTrigger>
          <TooltipContent
            side="bottom"
            sideOffset={8}
            className="rounded-full px-space-3 py-space-1 font-sans tabular-nums whitespace-nowrap"
          >
            Total {totalClock}
          </TooltipContent>
        </Tooltip>
        <AnimatePresence initial={false}>
          {isPaused && (
            <m.span key="paused" variants={fade} {...presence}>
              Paused
            </m.span>
          )}
        </AnimatePresence>
        {isOver && <span className="font-medium">{overLabel}</span>}
        <Numeral variant="lg" className="leading-none">{questionClock}</Numeral>
      </span>

      <span className="inline-flex items-center gap-space-0 sm:gap-space-0_5 -my-space-2_5 -mr-space-2_5 sm:my-0 sm:mr-0">
        <Tooltip>
          <TooltipTrigger asChild>
            <IconButton
              hitArea="timer"
              size="timer"
              tone={isPaused ? "timerPaused" : "timer"}
              onClick={onTogglePause}
              aria-label={pauseActionLabel}
              aria-pressed={isPaused}
            >
              {isPaused ? (
                <Play className="size-space-3" aria-hidden="true" />
              ) : (
                <Pause className="size-space-3" aria-hidden="true" />
              )}
            </IconButton>
          </TooltipTrigger>
          <TooltipContent side="bottom">{pauseTooltipLabel}</TooltipContent>
        </Tooltip>

        {onResetTimer && (
          <Tooltip>
            <TooltipTrigger asChild>
              <IconButton
                hitArea="timer"
                size="timer"
                tone="timerQuiet"
                onClick={onResetTimer}
                aria-label="Reset question timer"
              >
                <TimerReset className="size-space-3" aria-hidden="true" />
              </IconButton>
            </TooltipTrigger>
            <TooltipContent side="bottom">Reset this question&apos;s timer</TooltipContent>
          </Tooltip>
        )}
      </span>
    </div>
  );
};
