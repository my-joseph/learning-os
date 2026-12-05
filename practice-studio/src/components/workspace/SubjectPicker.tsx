"use client";

import React, { useRef, useState } from "react";
import Link from "next/link";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "@/lib/cn";
import {
  buildSubjectOptions,
  nextSubjectIndex,
  SUBJECTS,
  type SubjectDefinition,
  type SubjectHrefContext,
} from "@/lib/subjects";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/shadcn/Popover";

export interface SubjectPickerProps extends SubjectHrefContext {
  /** Id of the current subject (shown in the title, with a check mark and aria-current in the list). */
  current: string;
  /** Subject list; defaults to the shared `SUBJECTS` config. */
  subjects?: readonly SubjectDefinition[];
  /** Called with the subject id when a row is chosen (before navigation). */
  onSelectSubject?: (id: string) => void;
  /** `title`: large bold subject title (sidebar header). `compact`: icon + chevron only (narrow spaces). */
  variant?: "title" | "compact";
  className?: string;
}

/** Dropdown subject picker: the current subject as a bold title with a chevron; opens a list of subjects. */
export const SubjectPicker: React.FC<SubjectPickerProps> = ({
  current,
  subjects = SUBJECTS,
  mathHref,
  codeHref,
  onSelectSubject,
  variant = "title",
  className,
}) => {
  const [open, setOpen] = useState(false);
  const listRef = useRef<HTMLDivElement | null>(null);
  const options = buildSubjectOptions(subjects, { mathHref, codeHref }, current);
  const currentOption = options.find((option) => option.current) ?? options[0];
  const CurrentIcon = currentOption?.icon;

  const focusItem = (index: number) => {
    const items = listRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]');
    items?.[index]?.focus();
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-haspopup="menu"
          aria-label={`Subject: ${currentOption?.label ?? ""}. Change subject`}
          className={cn(
            "group inline-flex min-w-0 items-center gap-space-2 rounded-lg text-left text-foreground hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
            variant === "title" ? "min-h-touch px-space-2 lg:min-h-control-md" : "size-touch justify-center lg:size-control-sm",
            className
          )}
        >
          {variant === "compact" && CurrentIcon ? (
            <CurrentIcon className="size-space-4 shrink-0" aria-hidden />
          ) : (
            <span className="truncate font-heading text-lg font-semibold tracking-heading">{currentOption?.label}</span>
          )}
          <ChevronDown
            className={cn("size-space-4 shrink-0 text-muted transition-transform motion-reduce:transition-none", open && "rotate-180")}
            aria-hidden
          />
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        sideOffset={4}
        role="menu"
        aria-label="Subjects"
        className="w-72 max-w-[calc(100vw-1rem)] p-space-1"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          const index = Math.max(0, options.findIndex((option) => option.current));
          focusItem(index);
        }}
      >
        <div
          ref={listRef}
          className="flex flex-col"
          onKeyDown={(event) => {
            const items = Array.from(listRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
            const index = items.findIndex((item) => item === document.activeElement);
            const next = nextSubjectIndex(event.key, index < 0 ? 0 : index, items.length);
            if (next === null) return;
            event.preventDefault();
            event.stopPropagation();
            focusItem(next);
          }}
        >
          {options.map((option) => {
            const rowClass =
              "flex w-full items-start gap-space-3 rounded-md px-space-3 py-space-2 text-left hover:bg-surface-hover focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent min-h-touch lg:min-h-control-md";
            const body = (
              <>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-semibold text-foreground">{option.label}</span>
                  <span className="block text-xs text-muted">{option.description}</span>
                </span>
                {option.current && <Check className="mt-space-0_5 size-space-4 shrink-0 text-foreground" aria-hidden />}
              </>
            );
            const common = { role: "menuitem", "aria-current": option.current ? ("page" as const) : undefined };
            if (!option.href) {
              return (
                <span key={option.id} {...common} tabIndex={-1} aria-disabled="true" className={cn(rowClass, "opacity-disabled")}>
                  {body}
                </span>
              );
            }
            return (
              <Link
                key={option.id}
                {...common}
                href={option.href}
                className={rowClass}
                onClick={() => {
                  onSelectSubject?.(option.id);
                  setOpen(false);
                }}
              >
                {body}
              </Link>
            );
          })}
        </div>
      </PopoverContent>
    </Popover>
  );
};
