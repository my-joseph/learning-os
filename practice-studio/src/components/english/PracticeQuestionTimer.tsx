"use client";

import React, { useEffect, useState } from "react";
import { QuestionTimer } from "@/components/QuestionTimer";
import { isEditableEventTarget } from "@/lib/answerFeedback";
import {
  createTelemetryTimerState, getAttemptRawElapsedMs, getDrillTotalMs,
  pauseTimer, resumeTimer, setActiveProblem, setVisibility,
} from "@/lib/telemetryTimer";

/** Display-only clock for the current visit. Only the open, editable question accumulates time. */
export function PracticeQuestionTimer({ shownId, activeId }: { shownId: string; activeId: string | null }) {
  const [clock, setClock] = useState(() => createTelemetryTimerState(activeId, typeof document === "undefined" || !document.hidden));
  const [now, setNow] = useState(Date.now);

  useEffect(() => {
    const time = Date.now();
    setClock((state) => state.activeProblemId === activeId ? state : setActiveProblem(state, activeId, time));
    setNow(time);
  }, [activeId]);

  useEffect(() => {
    function handleVisibility() {
      const time = Date.now();
      const visible = !document.hidden;
      setClock((state) => setVisibility(state, visible, time));
      setNow(time);
    }
    document.addEventListener("visibilitychange", handleVisibility);
    return () => document.removeEventListener("visibilitychange", handleVisibility);
  }, []);

  useEffect(() => {
    if (!activeId || clock.paused || !clock.isDocumentVisible) return;
    const timer = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(timer);
  }, [activeId, clock.paused, clock.isDocumentVisible]);

  function togglePause() {
    const time = Date.now();
    setClock((state) => state.paused ? resumeTimer(state, time) : pauseTimer(state, time));
    setNow(time);
  }

  useEffect(() => {
    function handleKey(event: KeyboardEvent) {
      if (event.defaultPrevented || event.repeat || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey
        || event.key.toLowerCase() !== "p" || isEditableEventTarget(event.target)) return;
      event.preventDefault();
      togglePause();
    }
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, []);

  return <QuestionTimer
    questionMs={getAttemptRawElapsedMs(clock, shownId, now)}
    totalMs={getDrillTotalMs(Object.keys(clock.problems).map((id) => ({ id })), clock, now)}
    isPaused={clock.paused}
    onTogglePause={togglePause}
  />;
}
