"use client";

import React, { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/shadcn/Button";
import { Input } from "@/components/ui/shadcn/Input";
import {
  isMathReadingStatus,
  MAX_ENGLISH_READING_LENGTH,
  MAX_MATH_READING_INPUT_LENGTH,
  type MathReadingStatus,
} from "@/lib/mathReading";
import { fetchRevealJson } from "@/lib/revealClient";

const useBrowserLayoutEffect = typeof window === "undefined" ? useEffect : useLayoutEffect;

type Feedback = MathReadingStatus | "checking" | "inputTooLong" | "unavailable";
const feedbackText: Record<Feedback, string> = {
  checking: "Checking wording…",
  match: "Your wording matches the expression.",
  mismatch: "The wording does not match the expression yet.",
  unsupported: "This check does not support that expression or wording yet.",
  inputTooLong: "This expression is too long to check its wording.",
  unavailable: "Could not check wording. Try again.",
};

interface MathReadingFieldProps {
  mathValue: string;
  getPlainText: () => string;
}

export function MathReadingField({ mathValue, getPlainText }: MathReadingFieldProps) {
  const id = useId();
  const [reading, setReading] = useState("");
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const request = useRef<AbortController | null>(null);
  const readCurrentMath = useRef(getPlainText);

  useBrowserLayoutEffect(() => {
    readCurrentMath.current = getPlainText;
  }, [getPlainText]);

  useBrowserLayoutEffect(() => {
    setFeedback(null);
    return () => {
      request.current?.abort();
      request.current = null;
    };
  }, [mathValue]);

  const canCheck = Boolean(mathValue.trim() && reading.trim() && feedback !== "checking");

  async function checkWording() {
    if (!canCheck || request.current) return;
    const mathInput = readCurrentMath.current().trim();
    const wording = reading.trim();
    if (!mathInput) {
      setFeedback(null);
      return;
    }
    if (mathInput.length > MAX_MATH_READING_INPUT_LENGTH) {
      setFeedback("inputTooLong");
      return;
    }

    if (wording.length > MAX_ENGLISH_READING_LENGTH) return;

    const controller = new AbortController();
    request.current = controller;
    setFeedback("checking");
    const result = await fetchRevealJson<{ status?: unknown }>("/api/math-reading", {
      init: {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mathInput, reading: wording }),
        redirect: "error",
        signal: controller.signal,
      },
    });
    if (request.current !== controller) return;
    request.current = null;
    if (readCurrentMath.current().trim() !== mathInput) {
      setFeedback(null);
      return;
    }
    const status = result.ok && result.data?.status;
    setFeedback(isMathReadingStatus(status) ? status : "unavailable");
  }

  return (
    <div className="mt-space-3 space-y-space-1_5">
      <label htmlFor={id} className="block text-sm text-foreground-secondary">
        Read your answer in English (optional)
      </label>
      <div className="flex flex-wrap items-center gap-space-2">
        <Input
          id={id}
          lang="en"
          variant="embedded"
          className="w-auto min-w-0 flex-[1_1_12rem] min-h-touch sm:min-h-control-sm rounded-lg border border-border-control bg-surface-raised px-space-3 text-base text-foreground sm:text-sm focus-visible:border-accent-field focus-visible:ring-2 focus-visible:ring-accent-field/20 dark:text-foreground"
          value={reading}
          maxLength={MAX_ENGLISH_READING_LENGTH}
          aria-describedby={`${id}-feedback`}
          onChange={(event) => {
            request.current?.abort();
            request.current = null;
            setReading(event.currentTarget.value);
            setFeedback(null);
          }}
          onKeyDown={(event) => {
            if (event.key !== "Enter") return;
            event.stopPropagation();
            if (event.nativeEvent.isComposing) return;
            event.preventDefault();
            void checkWording();
          }}
        />
        <Button
          type="button"
          variant="resultOutline"
          size="resultAction"
          disabled={!canCheck}
          onClick={() => void checkWording()}
        >
          Check wording
        </Button>
      </div>
      <p
        id={`${id}-feedback`}
        role="status"
        className={feedback === "match" ? "text-sm text-status-correct-text" : "text-sm text-foreground-secondary"}
      >
        {feedback && feedbackText[feedback]}
      </p>
    </div>
  );
}
