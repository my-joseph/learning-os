"use client";

import React, { useId, useRef, useState } from "react";
import { AlertTriangle, Check, ChevronDown, Loader2, Plus } from "lucide-react";
import { Button } from "@/components/ui/shadcn/Button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/shadcn/Collapsible";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/shadcn/Dialog";
import { Input, inputVariants } from "@/components/ui/shadcn/Input";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/shadcn/Tooltip";
import { cn } from "@/lib/cn";
import { statusTone, warningTone } from "@/lib/statusTone";

const POS = ["Noun", "Verb", "Adjective", "Adverb", "Phrase", "Preposition", "Conjunction"];
const SOURCES = ["Movies", "Physics", "Coding"];
const STATUSES = ["New word", "Learning", "Pending review"];
const DRAFT = "Draft";
const EMPTY = { word: "", pos: [] as string[], meaningTh: "", sentence: "", useFor: "", metIn: "", originalLine: "", note: "", source: "", status: "New word" };
const MESSAGES: Record<string, string> = {
  missing_notion_token: "Set up the Notion connection, then try again.",
  notion_rejected: "Notion rejected the save. Check access to the Vocabulary database, then try again.",
  notion_unavailable: "Could not reach Notion. Try again in a moment.",
  timeout: "The save timed out. Check your Vocabulary database before trying again.",
  local_unavailable: "Could not access My words. Check the local snapshot folder and try again.",
  corrupt_bank: "Could not read the local snapshot. Run a vocabulary sync before trying again.",
  local_save_failed: "Could not update the local snapshot. Check the snapshot folder and try again.",
  invalid_pos: "Choose a word type from the buttons.",
  invalid_status: "Choose a status from the buttons.",
  bad_request: "Check the field lengths and remove unsupported characters, then try again.",
};

const CONTROL = "min-h-touch sm:min-h-0 focus-visible:ring-accent dark:focus-visible:ring-accent";
const PRIMARY = cn(CONTROL, "bg-accent-primary text-accent-on-primary hover:bg-accent-strong dark:bg-accent-primary dark:text-accent-on-primary dark:hover:bg-accent-strong");
const OUTLINE = cn(CONTROL, "border-border-control hover:bg-surface-hover dark:border-border-control dark:hover:bg-surface-hover");
const FIELD = "min-h-touch border-border-control bg-surface-raised text-base placeholder:text-foreground-faint focus-visible:ring-accent dark:border-border-control dark:bg-surface-raised dark:placeholder:text-foreground-faint dark:focus-visible:ring-accent sm:text-sm";
const TEXTAREA = cn(inputVariants(), FIELD, "block resize-y");
const LABEL = "grid gap-space-1 text-sm font-medium";

export interface NewWordResult {
  ok: true;
  notionSynced: boolean;
  localSynced: boolean;
  playableInMyWords: boolean;
}

interface AddedProps {
  onAdded?: (result: NewWordResult) => void;
}

export function NewWordButton({ variant = "outline", size = "sm", onAdded, onOpenChange }: AddedProps & {
  variant?: "outline" | "primary";
  size?: "sm" | "default";
  onOpenChange?: (open: boolean) => void;
}) {
  return <NewWordDialog onAdded={onAdded} onOpenChange={onOpenChange} trigger={
    <Button type="button" variant={variant} size={size} className={variant === "primary" ? PRIMARY : OUTLINE}>
      <Plus aria-hidden="true" className="size-4" /> New word
    </Button>
  } />;
}

/** Window event sent after the header "+" saves a word, so an open My words page reloads its plan. */
export const WORD_ADDED_EVENT = "english:word-added";

/** Icon-only "+" for the Studio header: opens the same dialog. Primary look, same size as the neighbouring header controls; label and tooltip "New word". */
export function NewWordIconButton({ onAdded, onOpenChange }: AddedProps & { onOpenChange?: (open: boolean) => void }) {
  const announce = (result: NewWordResult) => {
    onAdded?.(result);
    if (typeof window !== "undefined") window.dispatchEvent(new Event(WORD_ADDED_EVENT));
  };
  return <Tooltip>
    <NewWordDialog onAdded={announce} onOpenChange={onOpenChange} trigger={
      <TooltipTrigger asChild>
        <Button type="button" variant="headerPrimary" size="headerIcon" aria-label="New word">
          <Plus aria-hidden="true" className="size-space-4" />
        </Button>
      </TooltipTrigger>
    } />
    <TooltipContent side="bottom">New word</TooltipContent>
  </Tooltip>;
}

function Chips({ label, options, selected, onSelect }: {
  label: string;
  options: string[];
  selected: string[];
  onSelect: (option: string) => void;
}) {
  return <div role="group" aria-label={label} className="grid gap-space-2">
    <span className="text-sm font-medium">{label}</span>
    <div className="flex flex-wrap gap-space-2">
      {options.map((option) => <Button key={option} type="button" variant="outline" size="sm"
        aria-pressed={selected.includes(option)} onClick={() => onSelect(option)}
        className={cn(OUTLINE, "rounded-full sm:min-h-[32px] aria-pressed:border-accent aria-pressed:bg-accent-tint aria-pressed:text-accent dark:aria-pressed:border-accent dark:aria-pressed:bg-accent-tint")}>
        {option}
      </Button>)}
    </div>
  </div>;
}

export function NewWordDialog({ trigger, onAdded, onOpenChange }: AddedProps & {
  trigger: React.ReactElement;
  onOpenChange?: (open: boolean) => void;
}) {
  const detailsId = useId();
  const wordRef = useRef<HTMLInputElement>(null);
  const sourceRef = useRef<HTMLInputElement>(null);
  const pending = useRef(false);
  const [open, setOpen] = useState(false);
  const [details, setDetails] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [result, setResult] = useState<NewWordResult | null>(null);
  const [draftMode, setDraftMode] = useState(false); // the last save was "Save as draft"; also used by "Add anyway"

  function change<K extends keyof typeof EMPTY>(key: K, value: typeof EMPTY[K]) {
    setForm((previous) => ({ ...previous, [key]: value }));
    setProblem(null);
  }

  function reset() {
    setForm(EMPTY);
    setDetails(false);
    setProblem(null);
    setResult(null);
    setDraftMode(false);
  }

  function changeOpen(next: boolean) {
    if (pending.current) return;
    if (next) reset();
    setOpen(next);
    onOpenChange?.(next);
  }

  function invalidSource() {
    setDetails(true);
    setProblem("invalid_source");
  }

  async function save(allowDuplicate = false, asDraft = false) {
    if (pending.current || problem === "partial") return;
    const word = form.word.trim();
    if (!word) {
      setProblem("empty_word");
      wordRef.current?.focus();
      return;
    }
    if (form.source.includes(",")) {
      invalidSource();
      sourceRef.current?.focus();
      return;
    }

    pending.current = true;
    setDraftMode(asDraft);
    setSaving(true);
    setProblem(null);
    let saved: NewWordResult | undefined;
    try {
      const singleLine = (value: string) => value.replace(/\r?\n/g, " ");
      const response = await fetch("/api/english/vocab", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...form, word, allowDuplicate, ...(asDraft ? { status: DRAFT } : {}), sentence: singleLine(form.sentence),
          originalLine: singleLine(form.originalLine), note: singleLine(form.note),
        }),
      });
      const data = await response.json();
      if (response.ok && data.ok === true) {
        saved = data;
      } else {
        setProblem(data.error === "local_save_failed" && data.notionSynced === true ? "partial" : data.error ?? "unavailable");
      }
    } catch {
      setProblem("unavailable");
    } finally {
      pending.current = false;
      setSaving(false);
    }
    if (saved) {
      setResult(saved);
      onAdded?.(saved);
    }
  }

  const wordError = problem === "empty_word";
  const sourceError = problem === "invalid_source" || form.source.includes(",");
  const partial = problem === "partial";
  const duplicate = problem === "duplicate_word";

  return <Dialog open={open} onOpenChange={changeOpen}>
    <DialogTrigger asChild>{trigger}</DialogTrigger>
    <DialogContent closeButtonSize="md" closeButtonClassName={saving ? "hidden" : "max-sm:size-touch"}
      className="max-h-[calc(100dvh-2rem)] overflow-y-auto overscroll-contain p-space-4 sm:p-space-6"
      onEscapeKeyDown={(event) => { if (pending.current) event.preventDefault(); }}
      onInteractOutside={(event) => { if (pending.current) event.preventDefault(); }}>
      <DialogTitle className="pr-space-12 font-heading">New word</DialogTitle>
      <DialogDescription className="mt-space-1 pr-space-12 text-foreground-secondary dark:text-foreground-secondary">
        Capture a word for My words.
      </DialogDescription>

      {result ? <div className="mt-space-5 space-y-space-4">
        <div role="status" className="space-y-space-1">
          <p className={cn("flex items-start gap-space-2 text-sm font-semibold", statusTone.correct.text)}>
            <Check aria-hidden="true" className="size-4 shrink-0" />
            {draftMode && result.notionSynced ? "Saved as a draft."
              : result.notionSynced && result.localSynced ? "Saved to Notion and synced to My words."
                : result.localSynced ? "Saved to the pilot snapshot." : "Validation passed. Dry run made no changes."}
          </p>
          <p className="text-sm text-foreground-secondary">{draftMode
            ? result.notionSynced
              ? "Finish it in Notion (Drafts view) to add it to practice. It will not appear in practice until finished."
              : "It is a draft, so it will not appear in practice."
            : result.playableInMyWords
              ? "This entry has enough detail for a recall prompt."
              : "Add a use or an example sentence to help build recall prompts."}</p>
        </div>
        <div className="flex flex-wrap justify-end gap-space-2">
          <Button autoFocus type="button" variant="outline" className={OUTLINE} onClick={reset}>Add another</Button>
          <Button type="button" className={PRIMARY} onClick={() => changeOpen(false)}>Done</Button>
        </div>
      </div> : <form noValidate className="mt-space-5 space-y-space-4" aria-busy={saving}
        onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <fieldset disabled={saving || partial} className="grid min-w-0 gap-space-3">
          <label className={LABEL}>Word
            <Input ref={wordRef} autoFocus required className={FIELD} maxLength={120} value={form.word}
              aria-invalid={wordError || undefined} aria-describedby={wordError ? `${detailsId}-word` : undefined}
              onChange={(event) => change("word", event.target.value)} />
            {wordError && <span role="alert" id={`${detailsId}-word`} className={statusTone.wrong.text}>Enter a word.</span>}
          </label>
          <Chips label="Word type" options={POS} selected={form.pos}
            onSelect={(option) => change("pos", form.pos.includes(option) ? form.pos.filter((value) => value !== option) : [...form.pos, option])} />
          <label className={LABEL}>Meaning
            <Input className={FIELD} maxLength={300} placeholder="Thai or short meaning" value={form.meaningTh}
              onChange={(event) => change("meaningTh", event.target.value)} />
          </label>
          <label className={LABEL}>Example sentence
            <textarea className={TEXTAREA} rows={2} maxLength={500} value={form.sentence}
              onChange={(event) => change("sentence", event.target.value)} />
          </label>
          <label className={LABEL}>What I&apos;d use it for
            <Input className={FIELD} maxLength={300} value={form.useFor} aria-describedby={`${detailsId}-use`}
              onChange={(event) => change("useFor", event.target.value)} />
          </label>
          <p id={`${detailsId}-use`} className="-mt-space-2 text-xs text-foreground-secondary">Used for recall prompts in My words.</p>
          <Collapsible open={details} onOpenChange={setDetails} className="border-t border-border pt-space-1">
            <CollapsibleTrigger asChild>
              <Button type="button" variant="ghost" className={cn(CONTROL, "w-full justify-between px-space-2 hover:bg-surface-hover dark:hover:bg-surface-hover")}>
                More details
                <ChevronDown aria-hidden="true" className={cn("size-4 transition-transform motion-reduce:transition-none", details && "rotate-180")} />
              </Button>
            </CollapsibleTrigger>
            <CollapsibleContent className="grid gap-space-3 pt-space-2">
              <label className={LABEL}>Where I met it
                <Input className={FIELD} maxLength={300} value={form.metIn} onChange={(event) => change("metIn", event.target.value)} />
              </label>
              <label className={LABEL}>Original line
                <textarea className={TEXTAREA} rows={2} maxLength={500} value={form.originalLine}
                  onChange={(event) => change("originalLine", event.target.value)} />
              </label>
              <label className={LABEL}>Notes
                <textarea className={TEXTAREA} rows={2} maxLength={500} value={form.note}
                  onChange={(event) => change("note", event.target.value)} />
              </label>
              <Chips label="Source" options={SOURCES} selected={[form.source]}
                onSelect={(option) => change("source", option === form.source ? "" : option)} />
              <Input ref={sourceRef} className={FIELD} maxLength={40} value={form.source} aria-label="Source name"
                placeholder="Or enter a source" aria-invalid={sourceError || undefined}
                aria-describedby={sourceError ? `${detailsId}-source` : undefined}
                onChange={(event) => change("source", event.target.value)} />
              {sourceError && <p role="alert" id={`${detailsId}-source`} className={cn("text-sm", statusTone.wrong.text)}>Enter a source of up to 40 characters without commas.</p>}
              <Chips label="Status" options={STATUSES} selected={[form.status]} onSelect={(option) => change("status", option)} />
            </CollapsibleContent>
          </Collapsible>
        </fieldset>
        {problem && !wordError && problem !== "invalid_source" && <div role="alert"
          className={cn("flex items-start gap-space-2 rounded-lg p-space-3 text-sm", warningTone.softCard)}>
          <AlertTriangle aria-hidden="true" className={cn("size-4 shrink-0", warningTone.text)} />
          <p>{partial ? <>Saved to Notion, but the local snapshot could not be updated. Run <code>python -m english_engine.vocab_bank sync</code> to bring the word into My words.</>
            : duplicate ? "This word already exists with the same part of speech."
              : Object.hasOwn(MESSAGES, problem) ? MESSAGES[problem] : (draftMode ? "Could not confirm the save. Check Notion (Drafts view) before trying again." : "Could not confirm the save. Check My words or Notion before trying again.")}</p>
        </div>}
        <div className="flex flex-wrap justify-end gap-space-2">
          {partial ? <Button type="button" className={PRIMARY} onClick={() => changeOpen(false)}>Done</Button>
            : duplicate ? <Button type="button" className={PRIMARY} onClick={() => void save(true, draftMode)}>Add anyway</Button>
              : <>
                <Button type="button" variant="outline" disabled={saving} className={OUTLINE}
                  aria-label={saving && draftMode ? "Saving draft..." : "Save as draft"}
                  onClick={() => void save(false, true)}>
                  <span className="grid justify-items-center">
                    <span className={cn("col-start-1 row-start-1", saving && draftMode && "invisible")} aria-hidden={saving && draftMode}>Save as draft</span>
                    <span className={cn("col-start-1 row-start-1 flex items-center gap-space-2", !(saving && draftMode) && "invisible")} aria-hidden={!(saving && draftMode)}>
                      <Loader2 aria-hidden="true" className={cn("size-4", saving && draftMode && "animate-spin motion-reduce:animate-none")} />
                      Saving draft...
                    </span>
                  </span>
                </Button>
                <Button type="submit" disabled={saving} className={PRIMARY} aria-label={saving && !draftMode ? "Saving to Notion..." : "Save word"}>
                  <span className="grid justify-items-center">
                    <span className={cn("col-start-1 row-start-1", saving && !draftMode && "invisible")} aria-hidden={saving && !draftMode}>Save word</span>
                    <span className={cn("col-start-1 row-start-1 flex items-center gap-space-2", !(saving && !draftMode) && "invisible")} aria-hidden={!(saving && !draftMode)}>
                      <Loader2 aria-hidden="true" className={cn("size-4", saving && !draftMode && "animate-spin motion-reduce:animate-none")} />
                      Saving to Notion...
                    </span>
                  </span>
                </Button>
              </>}
        </div>
      </form>}
    </DialogContent>
  </Dialog>;
}
