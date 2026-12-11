"use client";

import React, { useEffect, useRef } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/shadcn/Button";
import { Stepper } from "@/components/Stepper";
import type { StepItem } from "@/lib/stepperModel";
import type { AnswerResult } from "@/lib/english/practiceTypes";

type Outcome = AnswerResult["outcome"];

/** An answered question as a Stepper step, with the shared status tones (never amber for an answer). */
export function answeredStep(number: number, outcome: Outcome): StepItem {
  const [result, word, title] = outcome === "correct" ? (["correct", "correct", "Correct"] as const)
    : outcome === "incorrect" ? (["wrong", "incorrect", "Incorrect"] as const)
      : (["assisted", "checked by you", "Checked"] as const);
  return { key: `q${number}`, circleLabel: String(number), title, result, ariaLabel: `Question ${number}, ${word}` };
}

/** Answered before this page was opened (a resumed session): the server never sends its answer back, so it cannot be re-read. */
export function earlierStep(number: number): StepItem {
  return { key: `q${number}`, circleLabel: String(number), title: "", result: "inProgress", ariaLabel: `Question ${number}, answered earlier`, disabled: true };
}

/** The question being answered now: open, not yet answered. */
export function openStep(number: number): StepItem {
  return { key: `q${number}`, circleLabel: String(number), title: "", result: "notTried", ariaLabel: `Question ${number}, not answered yet` };
}

/** A question whose id the server has not told us yet (an engine that serves one at a time): shown, not clickable. */
export function lockedStep(number: number): StepItem {
  return { key: `q${number}`, circleLabel: String(number), title: "", result: "notTried", ariaLabel: `Question ${number}, not open yet`, disabled: true };
}

/** True for a key press that belongs to text entry or a form control, so the arrow keys must not be taken. */
export function isTypingTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || typeof el.tagName !== "string") return false;
  const tag = el.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  const editable = el.getAttribute?.("contenteditable");
  return el.isContentEditable === true || (editable !== null && editable !== undefined && editable !== "false");
}

export interface QuestionNavProps {
  steps: StepItem[];
  /** The question on screen (0-based). */
  current: number;
  /** False while an answer is being saved: nothing moves until it is settled. */
  enabled: boolean;
  onGo: (index: number) => void;
}

/**
 * ENG practice: Previous and Next buttons around the shared Math Stepper (1 2 3 4…). Any open number can be picked in
 * any order, and Previous, Next and the Left and Right arrow keys move to the nearest open question (one that cannot be
 * opened is stepped over). The arrow keys are left alone while focus is in a text field or form control.
 */
export function QuestionNav({ steps, current, enabled, onGo }: QuestionNavProps) {
  const open = (index: number) => index >= 0 && index < steps.length && !steps[index].disabled;
  /** The nearest open question in a direction: one that cannot be opened (answered earlier, not known yet) is stepped over. */
  const towards = (dir: 1 | -1) => { for (let k = current + dir; k >= 0 && k < steps.length; k += dir) if (open(k)) return k; return -1; };
  const prevAt = towards(-1);
  const nextAt = towards(1);
  const canPrev = enabled && prevAt >= 0;
  const canNext = enabled && nextAt >= 0;
  const latest = useRef({ prevAt, nextAt, canPrev, canNext, onGo });
  latest.current = { prevAt, nextAt, canPrev, canNext, onGo };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      if (isTypingTarget(event.target)) return;
      const { prevAt: before, nextAt: after, canPrev: prev, canNext: next, onGo: go } = latest.current;
      if (event.key === "ArrowLeft" && prev) { event.preventDefault(); go(before); }
      if (event.key === "ArrowRight" && next) { event.preventDefault(); go(after); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const pick = (index: number) => { if (enabled && open(index)) onGo(index); };

  return <div className="flex items-start gap-2">
    <Button variant="outline" aria-label="Go to previous question" disabled={!canPrev} onClick={() => onGo(prevAt)}>
      <ChevronLeft className="size-4" aria-hidden="true" /><span className="max-sm:sr-only">Previous</span>
    </Button>
    <div className="min-w-0 flex-1">
      <Stepper navLabel="Questions" steps={steps} currentIndex={current} isReview={false} onSelect={pick} compact />
    </div>
    <Button variant="outline" aria-label="Go to next question" disabled={!canNext} onClick={() => onGo(nextAt)}>
      <span className="max-sm:sr-only">Next</span><ChevronRight className="size-4" aria-hidden="true" />
    </Button>
  </div>;
}
