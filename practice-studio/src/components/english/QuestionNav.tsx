"use client";

import React, { useEffect, useRef } from "react";
import { ProblemNavFooter } from "@/components/workspace/ProblemNavFooter";
import { isEditableEventTarget } from "@/lib/answerFeedback";

export function QuestionNav({ previous, next, enabled, onGo }: {
  previous: number | null;
  next: number | null;
  enabled: boolean;
  onGo: (index: number) => void;
}) {
  const latest = useRef({ previous, next, enabled, onGo });
  latest.current = { previous, next, enabled, onGo };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const nav = latest.current;
      if (!nav.enabled || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      if (isEditableEventTarget(event.target)) return;
      const target = event.key === "ArrowLeft" ? nav.previous : event.key === "ArrowRight" ? nav.next : null;
      if (target === null) return;
      event.preventDefault();
      nav.onGo(target);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return <nav aria-label="Question navigation">
    <ProblemNavFooter
      index={enabled && previous !== null ? previous + 1 : 0}
      isLastQuestion={next === null}
      nextDisabled={!enabled}
      onPrevQuestion={() => { if (enabled && previous !== null) onGo(previous); }}
      onNextQuestion={() => { if (enabled && next !== null) onGo(next); }}
    />
  </nav>;
}
