"use client";

import React from "react";
import { Equal, Loader2 } from "lucide-react";
import { IconButton } from "@/components/ui/shadcn/Button";
import { cn } from "@/lib/cn";
import { Input } from "@/components/ui/shadcn/Input";
import { MathPlaceholderContent } from "@/components/math/MathPlaceholderContent";
import { parseMathPlaceholder } from "@/lib/mathPlaceholder";

export const ANSWER_FIELD_CONTAINER_CLASS =
  "relative flex items-center min-h-control-answer sm:min-h-touch rounded-xl border border-border-control bg-surface-raised transition-colors focus-within:border-accent-field focus-within:ring-2 focus-within:ring-accent-field/20 dark:focus-within:ring-accent-field/25";

export interface InlineCheckButtonProps {
  onClick: () => void;
  disabled: boolean;
  isChecking: boolean;
  embedded?: boolean;
}

/** Shared icon-only `=` check button (embedded inside answer input or standalone for line selection). */
export const InlineCheckButton: React.FC<InlineCheckButtonProps> = ({
  onClick,
  disabled,
  isChecking,
  embedded = true,
}) => {
  return (
    <IconButton
      tone="answerCheck"
      hitArea="answer"
      size="sm"
      loading={isChecking}
      onClick={onClick}
      disabled={disabled}
      aria-label="Check answer"
      title="Check (Enter)"
      className={embedded ? "absolute right-0 sm:right-space-1_5 top-1/2 -translate-y-1/2" : undefined}
    >
      {isChecking ? (
        <Loader2 className="size-space-4 animate-spin" aria-hidden="true" />
      ) : (
        <Equal className="size-space-4" aria-hidden="true" />
      )}
    </IconButton>
  );
};

export interface PlainAnswerFieldProps {
  inputRef?: React.RefObject<HTMLInputElement>;
  value: string;
  onChange: (val: string) => void;
  onCheck: () => void;
  placeholder: string;
  "aria-label": string;
  isChecking: boolean;
  locked?: boolean;
  code?: boolean;
  renderMathPlaceholder?: boolean;
}

/** Shared plain-text answer input with embedded `=` check button. */
export const PlainAnswerField: React.FC<PlainAnswerFieldProps> = ({
  inputRef,
  value,
  onChange,
  onCheck,
  placeholder,
  "aria-label": ariaLabel,
  isChecking,
  locked = false,
  code = false,
  renderMathPlaceholder = false,
}) => {
  const parsedPlaceholder = parseMathPlaceholder(placeholder, { mode: "plain", code, disabled: locked });
  const showMathPlaceholder = renderMathPlaceholder && !code && !value && parsedPlaceholder.hasMath;
  return (
    <div className={ANSWER_FIELD_CONTAINER_CLASS}>
      {showMathPlaceholder && (
        <MathPlaceholderContent
          parsed={parsedPlaceholder}
          className="absolute left-space-3_5 right-space-12 z-10 font-sans tabular-nums text-sm forced-colors:hidden"
        />
      )}
      <Input
        ref={inputRef}
        type="text"
        variant="answer"
        value={value}
        readOnly={locked}
        aria-readonly={locked || undefined}
        onChange={(e) => {
          if (!locked) onChange(e.target.value);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            if (!locked) onCheck();
          }
        }}
        placeholder={placeholder}
        aria-label={ariaLabel}
        className={cn(
          code && "font-mono normal-nums placeholder:font-sans",
          showMathPlaceholder && "placeholder:text-transparent forced-colors:placeholder:text-[GrayText]",
          locked && "opacity-muted cursor-default"
        )}
      />
      <InlineCheckButton
        onClick={onCheck}
        disabled={locked || isChecking || !value.trim()}
        isChecking={isChecking}
      />
    </div>
  );
};
