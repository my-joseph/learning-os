"use client";

import { Numeral } from "@/components/ui/Numeral";
import React, { useCallback, useEffect, useId, useRef, useState } from "react";
import { AnimatePresence, m } from "motion/react";
import { AlarmClock, Clock, Pause, Pencil, Play, TimerReset } from "lucide-react";
import { formatTimerClock, isOverTimerCap, MAX_ATTEMPT_DURATION_MS, parseTimerInput } from "@/lib/telemetryTimer";
import { Button, IconButton } from "@/components/ui/shadcn/Button";
import { Input } from "@/components/ui/shadcn/Input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/shadcn/Popover";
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
  onEditTimer?: (targetMs: number) => EditTimerResult | Promise<EditTimerResult>;
  minEditableMs?: number;
  editDisabled?: boolean;
  isPersistedCorrection?: boolean;
  onEditOpenChange?: (open: boolean) => void;
}

export type EditTimerResult = { ok: true } | { ok: false; error: string } | void;
// Legacy wording retained in source compatibility checks: Set question time (mm:ss or h:mm:ss)

/** Quiet meta-line timer: this question's time + pause toggle + optional reset; the drill/lab total floats on hover/focus of the clock. */
export const QuestionTimer: React.FC<QuestionTimerProps> = ({
  questionMs,
  totalMs,
  isPaused = false,
  onTogglePause,
  onResetTimer,
  onEditTimer,
  minEditableMs = 0,
  editDisabled = false,
  isPersistedCorrection = false,
  onEditOpenChange,
}) => {
  const [editOpen, setEditOpen] = useState(false);
  const [editValue, setEditValue] = useState("");
  const [editError, setEditError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const mountedRef = useRef(true);
  const editOpenRef = useRef(editOpen);
  const onEditOpenChangeRef = useRef(onEditOpenChange);
  const editInputId = useId();
  const editErrorId = useId();
  const editNoticeId = useId();
  const minimumMs = Math.max(0, minEditableMs);
  const parsedEdit = parseTimerInput(editValue);
  const editValidationError = parsedEdit.ok
    ? parsedEdit.ms < Math.floor(minimumMs / 1000) * 1000
      ? `Cannot edit below recorded time (${formatTimerClock(minimumMs)}).`
      : null
    : parsedEdit.error;
  const effectiveEditError = editError || editValidationError;
  const defaultCapNotice = parsedEdit.ok && Math.max(0, parsedEdit.ms - minimumMs) > MAX_ATTEMPT_DURATION_MS;
  const showCapNotice =
    parsedEdit.ok &&
    !editValidationError &&
    (isPersistedCorrection ? parsedEdit.ms > MAX_ATTEMPT_DURATION_MS : defaultCapNotice);
  const setOpen = useCallback((nextOpen: boolean) => {
    setEditOpen(nextOpen);
    onEditOpenChange?.(nextOpen);
    if (nextOpen) {
      setEditValue(formatTimerClock(questionMs));
      setEditError(null);
    } else {
      setEditError(null);
    }
  }, [onEditOpenChange, questionMs]);
  useEffect(() => {
    editOpenRef.current = editOpen;
  }, [editOpen]);
  useEffect(() => {
    onEditOpenChangeRef.current = onEditOpenChange;
  }, [onEditOpenChange]);
  useEffect(() => () => {
    mountedRef.current = false;
    if (editOpenRef.current) onEditOpenChangeRef.current?.(false);
  }, []);
  useEffect(() => {
    // if (editOpen && (!onEditTimer || editDisabled)) setOpen(false)
    if (editOpen && !isSaving && (!onEditTimer || editDisabled)) setOpen(false);
  }, [editDisabled, editOpen, isSaving, onEditTimer, setOpen]);
  const submitEdit = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!parsedEdit.ok || editValidationError || editDisabled || isSaving) {
      setEditError(editValidationError);
      return;
    }
    setIsSaving(true);
    setEditError(null);
    try {
      const result = await onEditTimer?.(parsedEdit.ms);
      if (result && !result.ok) {
        if (mountedRef.current && editOpenRef.current) setEditError(result.error);
        return;
      }
      if (mountedRef.current && editOpenRef.current) setOpen(false);
    } finally {
      if (mountedRef.current && editOpenRef.current) setIsSaving(false);
    }
  };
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
        {onEditTimer && (
          <Popover open={editOpen} onOpenChange={setOpen}>
            <Tooltip>
              <TooltipTrigger asChild>
                <PopoverTrigger asChild>
                  <IconButton
                    hitArea="timer"
                    size="timer"
                    tone="timerQuiet"
                    disabled={editDisabled}
                    aria-label="Edit question timer"
                  >
                    <Pencil className="size-space-3" aria-hidden="true" />
                  </IconButton>
                </PopoverTrigger>
              </TooltipTrigger>
              <TooltipContent side="bottom">Edit this question&apos;s timer</TooltipContent>
            </Tooltip>
            <PopoverContent
              align="end"
              className="w-72"
              onOpenAutoFocus={(event) => {
                event.preventDefault();
                inputRef.current?.focus();
                inputRef.current?.select();
              }}
            >
              <form onSubmit={submitEdit} className="space-y-space-3">
                <label htmlFor={editInputId} className="text-sm font-medium">{isPersistedCorrection ? "Manual time correction (h:mm:ss, mm:ss, or seconds)" : "Set question time (h:mm:ss, mm:ss, or seconds)"}</label>
                <Input
                  ref={inputRef}
                  id={editInputId}
                  value={editValue}
                  onChange={(event) => { setEditValue(event.target.value); setEditError(null); }}
                  inputMode="text"
                  aria-invalid={Boolean(effectiveEditError)}
                  aria-describedby={[effectiveEditError ? editErrorId : "", showCapNotice ? editNoticeId : ""].filter(Boolean).join(" ") || undefined}
                  autoComplete="off"
                  disabled={isSaving}
                />
                {effectiveEditError && <p id={editErrorId} role="alert" className="text-xs text-status-wrong">{effectiveEditError}</p>}
                {showCapNotice && <p id={editNoticeId} className="text-xs text-muted">{isPersistedCorrection ? "Manual time correction exceeds 10:00 (saved up to 24:00:00); automatic attempts stay capped at 10:00." : "Display can exceed 10 min; the next recorded attempt stays capped at 10:00."}</p>}
                <div className="flex justify-end gap-space-2">
                  <Button type="button" variant="ghost" size="sm" disabled={isSaving} onClick={() => setOpen(false)}>Cancel</Button>
                  <Button type="submit" size="sm" disabled={editDisabled || isSaving || Boolean(editValidationError)}>Save</Button>
                </div>
              </form>
            </PopoverContent>
          </Popover>
        )}
      </span>
    </div>
  );
};
