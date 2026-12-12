"use client";

import { Heading } from "@/components/ui/Heading";
import { Numeral } from "@/components/ui/Numeral";
import React, { useState, useEffect, useCallback, useRef } from "react";
import { readSavedPracticeDrill, sendPracticeActionDetailed } from "@/lib/practiceActions";
import { fetchRevealJson, needsPracticeRecovery, getRevealTotalTimeoutMs, withDeadline } from "@/lib/revealClient";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  Check,
  PenLine,
} from "lucide-react";
import {
  DrillDocument,
  MistakeTag,
  Problem,
} from "@/types/drill";
import { MathWorkspace } from "@/components/math/MathWorkspace";
import { CodeDashboard } from "@/components/code/CodeDashboard";
import {
  computeCheckAnswerTransition,
  computeResetProblemTransition,
  computeSkipProblemTransition,
  computeSetupRevealTransition,
  computeSolutionRevealTransition,
  mergeRevealedPatchIntoDrill,
  normalizeLoadedDrillDoc,
} from "@/hooks/useDrill";
import { useTheme } from "@/hooks/useTheme";
import { useScreenWakeLock } from "@/hooks/useScreenWakeLock";
import { ThemeToggleButton } from "@/components/ui/ThemeToggleButton";
import { Button } from "@/components/ui/shadcn/Button";
import { Card } from "@/components/ui/shadcn/Card";
import { Input } from "@/components/ui/shadcn/Input";
import { Skeleton } from "@/components/ui/shadcn/Skeleton";
import { applyDivergedStep, toggleMistakeTag } from "@/lib/applyCheckResult";
import { applySelfScore, isLockedAfterCorrect } from "@/lib/scoring";
import { labToDrillDocument, type LabDetailResponse } from "@/lib/labModel";
import { readLastDrillId } from "@/lib/lastDrillStorage";
import { compareIsoTimestamps, hasSubstantiveAttempt } from "@/lib/reviewGuard";
import { redactProblemForReview } from "@/lib/redact";
import { statusTone } from "@/lib/statusTone";
import type { ReviewItem } from "@/lib/reviewItems";
import {
  executeReviewItemCheck,
  executeReviewItemSkip,
  formatReviewScheduleHint,
  getMissedReviewItems,
  MissedReviewItem,
  prepareProblemForReviewItem,
  REVIEW_BATCH_SIZE,
  reviewItemKey,
  ReviewSessionItemOutcome,
  ReviewSessionSummary,
  saveReviewProblemState,
  summarizeReviewSession,
} from "@/lib/reviewSession";
import type { SimilarProgressPatch } from "@/hooks/useSimilarTabs";
import { isInCycle } from "@/lib/similarTabs";
import { drillHref, isLabId } from "@/lib/routes";
import {
  createTelemetryTimerState,
  getAttemptRawElapsedMs,
  getProblemDisplayMs,
  pauseTimer,
  recordHint,
  resumeTimer,
  resetProblemTimer,
  setActiveProblem,
  setVisibility,
  TelemetryTimerState,
} from "@/lib/telemetryTimer";
import { isCurriculumId, plainTitle, trapName } from "@/lib/titleText";
import { formatReviewDueDate } from "@/lib/reviewDate";

export interface DailyReviewViewProps {
  loading?: boolean;
  error?: string | null;
  items: ReviewItem[];
  currentIndex?: number;
  currentProblem?: Problem | null;
  currentDrillMistakeTags?: MistakeTag[];
  isLoadingProblem?: boolean;
  completed?: boolean;
  summary?: ReviewSessionSummary;
  nextDueDate?: string | null;
  today?: string | null;
  unitTitles?: Record<string, string>;
  currentUnitTitle?: string;
  currentOutcome?: ReviewSessionItemOutcome | null;
  stillDueCount?: number;
  missedItems?: MissedReviewItem[];
  onReviewMore?: () => void;
  lastDrillHref?: string;
  revealedTrapTag?: string | null;
  revisitNoteDraft?: string;
  questionTimerMs?: number;
  totalTimerMs?: number;
  isTimerPaused?: boolean;
  theme?: "light" | "dark";
  onToggleTheme?: () => void;
  onToggleTimerPause?: () => void;
  onInputChange?: (val: string) => void;
  onCheckAnswer?: (inputOverride?: string) => Promise<void> | void;
  onSkip?: () => void;
  onResetProblem?: () => Promise<boolean | void> | void;
  onHintRevealed?: () => void;
  onSetupRevealed?: () => void;
  onSolutionRevealed?: () => void;
  loadingSetup?: boolean;
  setupError?: string | null;
  onRetrySetup?: () => void;
  loadingSteps?: boolean;
  stepsError?: string | null;
  onRetrySteps?: () => void;
  onExampleViewed?: (viewedAt: string) => void;
  onSimilarProgressSync?: (patch: SimilarProgressPatch) => void;
  onVariantModeChange?: (inVariantMode: boolean) => void;
  onMarkDivergedStep?: (stepIdx: number) => void;
  onSetScore?: (score: number | null) => void;
  onToggleMistakeTag?: (tagId: string) => void;
  onMistakeNoteChange?: (note: string) => void;
  onRevisitNoteChange?: (note: string) => void;
  onPrevItem?: () => void;
  onNextItem?: () => void;
}

const noop = () => {};
const REVIEW_SESSION_STORAGE_PREFIX = "learningos:review-session:";
const reviewStorageKey = (scope: string | null) => `${REVIEW_SESSION_STORAGE_PREFIX}${scope || "all"}`;

function currentLocalDate(): string {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

/**
 * Pure presentational view for the `/review` Daily Review page across all states:
 * loading, empty ("Nothing to review today" + next due date), active item (with optional
 * "Your note from last time: …" above the problem, strict zero-leak before an attempt,
 * post-answer "Trap: <plain title>", and post-correct "Next time I will…" revisit note input),
 * and end screen (correct / total, moved up / down a level, next due date, link back to last drill).
 */
export const DailyReviewView: React.FC<DailyReviewViewProps> = ({
  loading = false,
  error = null,
  items,
  currentIndex = 0,
  currentProblem = null,
  currentDrillMistakeTags = [],
  isLoadingProblem = false,
  completed = false,
  summary,
  nextDueDate = null,
  today = null,
  unitTitles = {},
  currentUnitTitle,
  currentOutcome = null,
  stillDueCount = 0,
  missedItems = [],
  onReviewMore,
  lastDrillHref,
  revealedTrapTag = null,
  revisitNoteDraft = "",
  questionTimerMs = 0,
  totalTimerMs = 0,
  isTimerPaused = false,
  theme = "light",
  onToggleTheme,
  onToggleTimerPause,
  onInputChange = noop,
  onCheckAnswer = noop,
  onSkip,
  onResetProblem = noop,
  onHintRevealed,
  onSetupRevealed,
  onSolutionRevealed,
  loadingSetup = false,
  setupError = null,
  onRetrySetup,
  loadingSteps = false,
  stepsError = null,
  onRetrySteps,
  onExampleViewed,
  onSimilarProgressSync,
  onVariantModeChange,
  onMarkDivergedStep = noop,
  onSetScore = noop,
  onToggleMistakeTag = noop,
  onMistakeNoteChange = noop,
  onRevisitNoteChange,
  onPrevItem,
  onNextItem,
}) => {
  const fallbackLastDrillId =
    items.length > 0 ? items[items.length - 1]?.drillId : null;
  const resolvedBackHref =
    lastDrillHref ||
    (fallbackLastDrillId ? drillHref(fallbackLastDrillId) : "/");

  const currentItem =
    !loading && !completed && items.length > 0
      ? items[Math.max(0, Math.min(currentIndex, items.length - 1))]
      : null;

  const showProgressCounter =
    !loading && !completed && items.length > 0 && currentItem !== null;

  const computedSummary: ReviewSessionSummary =
    summary ?? summarizeReviewSession(items, {}, nextDueDate);

  return (
    <div className="min-h-screen bg-zinc-50 dark:bg-zinc-900 text-zinc-900 dark:text-zinc-100 px-4 lg:px-16 py-4 sm:py-6 transition-colors">
      <div className="mx-auto w-full max-w-[720px] space-y-4">
        {/* Slim header row: one h1 ("Daily review"), progress "3 of 8", back link, theme toggle */}
        <header className="bg-white/95 dark:bg-zinc-900/95 backdrop-blur-md border border-zinc-200 dark:border-zinc-800 rounded-2xl px-3 sm:px-3.5 py-1.5 sm:py-2.5 shadow-sm flex items-center justify-between gap-2 sm:gap-3">
          <div className="flex flex-wrap items-end gap-x-2 sm:gap-x-3 min-w-0">
            <Heading className="leading-tight">
              Daily review
            </Heading>
            {showProgressCounter && (
              <span
                aria-label="Review progress"
                className="text-xs font-sans tabular-nums text-muted whitespace-nowrap"
              >
                Review {currentIndex + 1} of {items.length}
              </span>
            )}
          </div>

          <div className="flex items-center gap-1 sm:gap-1.5 shrink-0">
            <Link
              href={resolvedBackHref}
              aria-label="Back to drill"
              className="inline-flex items-center justify-center gap-1.5 min-h-[44px] min-w-[44px] sm:min-h-0 sm:min-w-0 sm:h-8 px-2 sm:px-2.5 rounded-lg text-xs font-normal text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition-colors whitespace-nowrap"
            >
              <ArrowLeft className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              <span className="sm:hidden">Back</span>
              <span className="hidden sm:inline">Back to drill</span>
            </Link>

            {onToggleTheme && (
              <ThemeToggleButton
                theme={theme}
                onToggle={onToggleTheme}
                className="text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-zinc-800"
              />
            )}
          </div>
        </header>

        <main className="space-y-4">
          {loading ? (
            <Card
              role="status"
              aria-label="Loading daily review"
              className="shadow-none p-6 space-y-4"
            >
              <p className="text-sm text-zinc-500 dark:text-zinc-400">
                Loading daily review…
              </p>
              <div className="space-y-3">
                <Skeleton className="h-4 w-1/3 rounded-lg" />
                <Skeleton className="h-20 w-full rounded-xl bg-zinc-200 dark:bg-zinc-800" />
                <Skeleton className="h-10 w-1/2 rounded-xl" />
              </div>
            </Card>
          ) : error ? (
            <Card className="shadow-none p-6 space-y-3">
              <Heading variant="section">Could not load daily review</Heading>
              <p className="text-sm text-zinc-500 dark:text-zinc-400">{error}</p>
              <Button asChild variant="primary" size="compact" className="rounded-xl px-3.5">
                <Link href={resolvedBackHref}>
                  <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>Back to drill</span>
                </Link>
              </Button>
            </Card>
          ) : items.length === 0 ? (
            /* Empty state when nothing is due */
            <Card className="shadow-none p-6 sm:p-8 space-y-4">
              <div className="space-y-1.5">
                <Heading variant="section">Nothing to review today</Heading>
                <p className="text-sm text-zinc-500 dark:text-zinc-400">
                  {nextDueDate
                    ? `Next due: ${nextDueDate}`
                    : "No upcoming reviews scheduled yet."}
                </p>
              </div>
              <div>
                <Button asChild variant="primary" size="compact" className="rounded-xl px-4">
                  <Link href={resolvedBackHref}>
                    <span>Back to drill</span>
                    <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
                  </Link>
                </Button>
              </div>
            </Card>
          ) : completed ? (
            /* End screen */
            <Card className="shadow-none p-6 sm:p-8 space-y-6">
              <div className="flex items-start gap-3">
                <span className={`w-8 h-8 rounded-full ${statusTone.correct.iconCircle} inline-flex items-center justify-center shrink-0`}>
                  <Check className="w-4 h-4" aria-hidden="true" />
                </span>
                <div className="space-y-1">
                  <Heading variant="section">Review complete</Heading>
                  <p className="text-sm tabular-nums text-muted">
                    <Numeral variant="lg">{computedSummary.correctCount} / {computedSummary.totalCount}</Numeral>
                    {" "}correct
                    {stillDueCount > 0 ? ` · Still due ${stillDueCount}` : ""}
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-sm">
                <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-surface-panel px-3.5 py-2.5 space-y-0.5">
                  <div className="text-xs text-zinc-500 dark:text-zinc-400">
                    Moved up
                  </div>
                  <div className={statusTone.correct.text}>
                    <Numeral variant="lg">{computedSummary.movedUpCount}</Numeral> moved up a level
                  </div>
                </div>

                <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-surface-panel px-3.5 py-2.5 space-y-0.5">
                  <div className="text-xs text-zinc-500 dark:text-zinc-400">
                    Moved down
                  </div>
                  <div className={statusTone.wrong.text}>
                    <Numeral variant="lg">{computedSummary.movedDownCount}</Numeral> moved down a level
                  </div>
                </div>

                <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 bg-surface-panel px-3.5 py-2.5 space-y-0.5">
                  <div className="text-xs text-zinc-500 dark:text-zinc-400">
                    Next due
                  </div>
                  <div className="font-sans tabular-nums font-semibold text-zinc-900 dark:text-zinc-100">
                    {formatReviewDueDate(computedSummary.nextDueDate, today || undefined)}
                  </div>
                </div>
              </div>

              {missedItems.length > 0 && (
                <div className="space-y-2">
                  {(["Missed", "Skipped", "Correct on retry"] as const).map((group) => {
                    const rows = missedItems.filter((item) => item.group === group);
                    if (!rows.length) return null;
                    return (
                      <section key={group} className="space-y-1.5">
                        <h3 className="text-xs font-normal text-zinc-500 dark:text-zinc-400">
                          {group} ({rows.length})
                        </h3>
                        <ul className="divide-y divide-zinc-200 dark:divide-zinc-800 rounded-xl border border-zinc-200 dark:border-zinc-800 bg-surface-panel/60">
                          {rows.map((missed) => (
                            <li key={`${missed.drillId}/${missed.qid}`}>
                              <Link
                                href={`${missed.href}&review=missed`}
                                className="flex min-h-[44px] items-center justify-between gap-3 px-3.5 py-2.5 text-xs hover:bg-zinc-100/80 dark:hover:bg-zinc-900 transition-colors"
                              >
                                <span className="min-w-0 whitespace-normal text-zinc-800 dark:text-zinc-200">
                                  <span className={`block leading-snug ${isCurriculumId(missed.unitTitle) ? "font-mono" : "font-sans"}`}>{missed.unitTitle}</span>
                                  {missed.questionLine && <span className="block mt-0.5 text-zinc-500 dark:text-zinc-400 leading-snug">{missed.questionLine}</span>}
                                </span>
                                <span className="inline-flex items-center gap-1 text-zinc-500 dark:text-zinc-400 shrink-0">
                                  <span>Open in drill</span>
                                  <ArrowUpRight className="w-3.5 h-3.5" aria-hidden="true" />
                                </span>
                              </Link>
                            </li>
                          ))}
                        </ul>
                      </section>
                    );
                  })}
                </div>
              )}

              <div className="flex flex-wrap items-center gap-3">
                {stillDueCount > 0 && onReviewMore ? (
                  <>
                    <button
                      type="button"
                      onClick={onReviewMore}
                      className="inline-flex items-center justify-center gap-2 min-h-[44px] min-w-[44px] sm:min-h-0 sm:min-w-0 sm:h-10 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold transition-colors"
                    >
                      <span>
                        Review {Math.min(REVIEW_BATCH_SIZE, stillDueCount)} more
                      </span>
                      <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
                    </button>
                    <Link
                      href={resolvedBackHref}
                      className="inline-flex items-center justify-center gap-1.5 min-h-[44px] min-w-[44px] sm:min-h-0 sm:min-w-0 sm:h-10 px-3 rounded-xl text-xs font-normal text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-zinc-800 transition-colors"
                    >
                      <span>Back to drill</span>
                    </Link>
                  </>
                ) : (
                  <Link
                    href={resolvedBackHref}
                    className="inline-flex items-center justify-center gap-2 min-h-[44px] min-w-[44px] sm:min-h-0 sm:min-w-0 sm:h-10 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold transition-colors"
                  >
                    <span>Back to drill</span>
                    <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
                  </Link>
                )}
              </div>
            </Card>
          ) : isLoadingProblem || !currentProblem || !currentItem ? (
            <Card
              role="status"
              aria-label="Loading review problem"
              className="shadow-none p-6 space-y-4"
            >
              <Skeleton className="h-4 w-1/4 rounded-lg" />
              <Skeleton className="h-20 w-full rounded-xl bg-zinc-200 dark:bg-zinc-800" />
              <Skeleton className="h-10 w-1/2 rounded-xl" />
            </Card>
          ) : (
            (() => {
              // The problem was already redacted/reset once when its drill loaded
              // (prepareProblemForReviewItem). Re-running it here on every render wiped the
              // learner's typing, so render the live in-session problem as is.
              const safeProblem = currentProblem;
              const hasAttempt = hasSubstantiveAttempt(safeProblem.state);
              const isCorrect =
                hasAttempt &&
                (safeProblem.state.lastCheck?.verdict === "correct" ||
                  safeProblem.state.score === 1 ||
                  Boolean(
                    safeProblem.state.attempts?.some((a) => a.verdict === "correct")
                  ));

              // Strictly reveal trap title ONLY after the learner has answered (never before).
              const rawTrapTag = hasAttempt && currentProblem.state.lastCheck?.verdict === "incorrect" && currentProblem.state.lastCheck.trapMatched
                ? revealedTrapTag ||
                  currentItem.commonTrapTag ||
                  currentProblem.commonTrapTag ||
                  null
                : null;
              const plainTrapTitle = rawTrapTag ? trapName(rawTrapTag) : "";

              const reviewSupplement = hasAttempt ? (
                <div className="space-y-3 pt-1">
                  {plainTrapTitle && (
                    <p className="text-xs text-zinc-600 dark:text-zinc-400">
                      Trap:{" "}
                      <span className="font-normal text-zinc-800 dark:text-zinc-200">
                        {plainTrapTitle}
                      </span>
                    </p>
                  )}

                  {isCorrect && (
                    <div className="space-y-1.5">
                      <label
                        htmlFor={`revisit-note-${safeProblem.id}`}
                        className="block text-xs font-normal text-zinc-600 dark:text-zinc-400"
                      >
                        Next time I will…
                      </label>
                      <div className="flex items-center gap-2 bg-surface-panel dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-800 rounded-xl px-3 py-2 transition-colors focus-within:border-indigo-600 dark:focus-within:border-indigo-400 focus-within:ring-2 focus-within:ring-indigo-600/20 dark:focus-within:ring-indigo-400/25">
                        <PenLine className="w-3.5 h-3.5 text-zinc-500 dark:text-zinc-400 shrink-0" />
                        <Input
                          id={`revisit-note-${safeProblem.id}`}
                          type="text"
                          variant="embedded"
                          value={revisitNoteDraft}
                          onChange={(e) => onRevisitNoteChange?.(e.target.value)}
                          aria-label="Next time I will…"
                          placeholder="Next time I will…"
                          className="text-xs"
                        />
                      </div>
                    </div>
                  )}
                </div>
              ) : null;

              const noteFromLastTime =
                typeof currentItem.revisitNote === "string" &&
                currentItem.revisitNote.trim()
                  ? currentItem.revisitNote.trim()
                  : null;

              const resolvedUnitTitle =
                plainTitle(
                  currentUnitTitle ||
                    unitTitles[currentItem.unitCode] ||
                    currentItem.unitCode
                ) || currentItem.unitCode;
              const reviewScheduleNote = hasAttempt
                ? formatReviewScheduleHint(currentOutcome, today)
                : null;

              return (
                <div className="space-y-3">
                  {/* Quiet revisitNote from last time ABOVE the problem */}
                  {noteFromLastTime && (
                    <Card
                      role="note"
                      className="rounded-xl shadow-none px-4 py-3 text-sm text-zinc-700 dark:text-zinc-300"
                    >
                      <span className="text-zinc-500 dark:text-zinc-400">
                        Your note from last time:{" "}
                      </span>
                      <span>{noteFromLastTime}</span>
                    </Card>
                  )}

                  {currentItem.subject === "PRG" ? (
                    <CodeDashboard
                      key={`${currentItem.drillId}:${safeProblem.id}`}
                      problem={safeProblem}
                      drillId={currentItem.drillId}
                      index={currentIndex}
                      totalQuestions={items.length}
                      drillTitle=""
                      mistakeTags={currentDrillMistakeTags}
                      onInputChange={onInputChange}
                      onCheckAnswer={onCheckAnswer}
                      onSkip={onSkip}
                      onMarkDivergedStep={onMarkDivergedStep}
                      onSetScore={onSetScore}
                      onToggleMistakeTag={onToggleMistakeTag}
                      onMistakeNoteChange={onMistakeNoteChange}
                      onResetProblem={onResetProblem}
                      onHintRevealed={onHintRevealed}
                      onSolutionRevealed={onSolutionRevealed}
                      loadingSteps={loadingSteps}
                      stepsError={stepsError}
                      onRetrySteps={onRetrySteps}
                      onPrevQuestion={onPrevItem}
                      onNextQuestion={onNextItem}
                      onOpenReview={onNextItem}
                      questionTimerMs={questionTimerMs}
                      totalTimerMs={totalTimerMs}
                      isTimerPaused={isTimerPaused}
                      onToggleTimerPause={onToggleTimerPause}
                      openInDrillHref={drillHref(currentItem.drillId, currentItem.qid)}
                      reviewSupplement={reviewSupplement}
                      isReviewSession
                      isCorrectOnRetry={Boolean(currentOutcome?.correctOnRetry)}
                      reviewUnitTitle={resolvedUnitTitle}
                      reviewScheduleNote={reviewScheduleNote}
                      nextCardLabel={currentIndex === items.length - 1 ? "Finish" : "Next"}
                      lastQuestionNavLabel="Finish"
                    />
                  ) : (
                    <MathWorkspace
                      enableMathReading
                      key={`${currentItem.drillId}:${safeProblem.id}`}
                      problem={safeProblem}
                      drillId={currentItem.drillId}
                      index={currentIndex}
                      totalQuestions={items.length}
                      unitCode={currentItem.unitCode}
                      drillTitle=""
                      mistakeTags={currentDrillMistakeTags}
                      onInputChange={onInputChange}
                      onCheckAnswer={onCheckAnswer}
                      onSkip={onSkip}
                      onMarkDivergedStep={onMarkDivergedStep}
                      onSetScore={onSetScore}
                      onToggleMistakeTag={onToggleMistakeTag}
                      onMistakeNoteChange={onMistakeNoteChange}
                      onResetProblem={onResetProblem}
                      onHintRevealed={onHintRevealed}
                      onSetupRevealed={onSetupRevealed}
                      onSolutionRevealed={onSolutionRevealed}
                      loadingSetup={loadingSetup}
                      setupError={setupError}
                      onRetrySetup={onRetrySetup}
                      loadingSteps={loadingSteps}
                      stepsError={stepsError}
                      onRetrySteps={onRetrySteps}
                      onExampleViewed={onExampleViewed}
                      onSimilarProgressSync={onSimilarProgressSync}
                      onVariantModeChange={onVariantModeChange}
                      onPrevQuestion={onPrevItem}
                      onNextQuestion={onNextItem}
                      onOpenReview={onNextItem}
                      questionTimerMs={questionTimerMs}
                      totalTimerMs={totalTimerMs}
                      isTimerPaused={isTimerPaused}
                      onToggleTimerPause={onToggleTimerPause}
                      reviewSupplement={reviewSupplement}
                      isReviewSession
                      isCorrectOnRetry={Boolean(currentOutcome?.correctOnRetry)}
                      reviewUnitTitle={resolvedUnitTitle}
                      reviewScheduleNote={reviewScheduleNote}
                      nextCardLabel={currentIndex === items.length - 1 ? "Finish" : "Next"}
                      lastQuestionNavLabel="Finish"
                    />
                  )}
                </div>
              );
            })()
          )}
        </main>
      </div>
    </div>
  );
};

/**
 * Interactive Daily Review page controller for `/review`:
 * fetches today's interleaved due items (`GET /api/review-items?limit=8`), loads each item's
 * original problem in zero-leak review mode, manages the per-question timer, records check
 * outcomes via `POST /api/review-items` + `POST /api/save-state`, and saves optional
 * `"Next time I will…"` revisit notes.
 */
export const DailyReviewPage: React.FC = () => {
  const { theme, handleToggleTheme } = useTheme();
  const searchParams = useSearchParams();

  const rawScope = searchParams.get("scope");
  const rawUnit = searchParams.get("unit");
  const rawTrap = searchParams.get("trap");
  const activeScope =
    rawScope?.trim() ||
    (rawUnit?.trim() ? `unit:${rawUnit.trim()}` : null) ||
    (rawTrap?.trim() ? `trap:${rawTrap.trim()}` : null);

  const isMistakePractice = activeScope?.startsWith("mistake:");

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [today, setToday] = useState<string>("");
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [totalDue, setTotalDue] = useState<number>(0);
  const [unitTitles, setUnitTitles] = useState<Record<string, string>>({});
  const [initialNextDueDate, setInitialNextDueDate] = useState<string | null>(null);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [completed, setCompleted] = useState(false);
  const [batchCounter, setBatchCounter] = useState(0);

  const [drillsByKey, setDrillsState] = useState<Record<string, DrillDocument>>({});
  const liveDrills = useRef(drillsByKey);
  const reviewCycles = useRef(new Map<string, Promise<string | null>>());
  const setDrillsByKey = useCallback((update: React.SetStateAction<typeof drillsByKey>) => {
    const next = typeof update === "function" ? update(liveDrills.current) : update;
    liveDrills.current = next;
    setDrillsState(next);
  }, []);
  const getReviewCycle = useCallback((key: string, qid: string) =>
    liveDrills.current[key]?.problems.find((p) => p.id === qid)?.state.cycleStartedAt ?? null, []);
  const [loadingKey, setLoadingKey] = useState<string | null>(null);
  const [outcomes, setOutcomes] = useState<Record<string, ReviewSessionItemOutcome>>({});
  const [hintsByKey, setHintsByKey] = useState<Record<string, number>>({});
  const [revisitDraftByKey, setRevisitDraftByKey] = useState<Record<string, string>>({});
  const [revealStatus, setRevealStatus] = useState<
    Record<string, { loading: boolean; error: string | null }>
  >({});
  const revealStatusRef = useRef(revealStatus);
  const [lastDrillHref, setLastDrillHref] = useState<string>("/");

  // Per-question telemetry timer
  const timerStateRef = useRef<TelemetryTimerState>(createTelemetryTimerState());
  const [timerState, setTimerState] = useState<TelemetryTimerState>(() => timerStateRef.current);
  const [timerNow, setTimerNow] = useState<number>(() => Date.now());

  const commitTimerState = useCallback(
    (next: TelemetryTimerState, now: number = Date.now()) => {
      timerStateRef.current = next;
      setTimerState(next);
      setTimerNow(now);
    },
    []
  );

  // Read last opened drill ID on mount
  useEffect(() => {
    const mathId = readLastDrillId("math");
    const codeId = readLastDrillId("code");
    const candidate = mathId || codeId;
    if (candidate) {
      setLastDrillHref(drillHref(candidate));
    }
  }, []);

  // Load due items from GET /api/review-items?limit=8 (preserving optional scope)
  useEffect(() => {
    let cancelled = false;
    if (batchCounter === 0 && !isMistakePractice) {
      try {
        const saved = window.sessionStorage.getItem(reviewStorageKey(activeScope));
        if (saved) {
          const snapshot = JSON.parse(saved) as {
            completed?: boolean; items?: ReviewItem[]; outcomes?: Record<string, ReviewSessionItemOutcome>;
            totalDue?: number; unitTitles?: Record<string, string>; today?: string;
            nextDueDate?: string | null; lastDrillHref?: string;
          };
          if (Array.isArray(snapshot.items) && snapshot.completed === true && snapshot.today === currentLocalDate()) {
            setItems(snapshot.items);
            setOutcomes(snapshot.outcomes || {});
            setTotalDue(snapshot.totalDue || snapshot.items.length);
            setUnitTitles(snapshot.unitTitles || {});
            setToday(snapshot.today || "");
            setInitialNextDueDate(snapshot.nextDueDate || null);
            setLastDrillHref(snapshot.lastDrillHref || "/");
            setCurrentIndex(snapshot.items.length - 1);
            setCompleted(true);
            setLoading(false);
            return () => { cancelled = true; };
          }
        }
      } catch {
        window.sessionStorage.removeItem(reviewStorageKey(activeScope));
      }
    }
    setLoading(true);
    setError(null);

    const qs = new URLSearchParams({ limit: String(REVIEW_BATCH_SIZE) });
    if (activeScope) {
      qs.set("scope", activeScope);
    }

    fetch(`/api/review-items?${qs.toString()}`, { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as {
          today?: string;
          items?: ReviewItem[];
          totalDue?: number;
          nextDueDate?: string | null;
          unitTitles?: Record<string, string>;
        };
      })
      .then((data) => {
        if (cancelled) return;
        const dueList = Array.isArray(data.items) ? data.items : [];
        setToday(typeof data.today === "string" ? data.today : "");
        setItems(dueList);
        setTotalDue(
          typeof data.totalDue === "number" ? data.totalDue : dueList.length
        );
        setUnitTitles(
          data.unitTitles && typeof data.unitTitles === "object"
            ? data.unitTitles
            : {}
        );
        setInitialNextDueDate(
          typeof data.nextDueDate === "string" ? data.nextDueDate : null
        );
        reviewCycles.current.clear();
        setDrillsByKey({});
        setOutcomes({});
        setHintsByKey({});
        setRevisitDraftByKey({});
        setCurrentIndex(0);
        setCompleted(false);
        if (dueList.length > 0) {
          const lastItem = dueList[dueList.length - 1];
          setLastDrillHref((prev) =>
            prev && prev !== "/" ? prev : drillHref(lastItem.drillId)
          );
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load review items");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeScope, batchCounter, isMistakePractice, setDrillsByKey]);

  const handleReviewMore = useCallback(() => {
    reviewCycles.current.clear();
    window.sessionStorage.removeItem(reviewStorageKey(activeScope));
    setCompleted(false);
    setBatchCounter((n) => n + 1);
  }, [activeScope]);

  const currentItem =
    !loading && !completed && items.length > 0
      ? items[Math.max(0, Math.min(currentIndex, items.length - 1))] ?? null
      : null;
  const currentKey = currentItem
    ? reviewItemKey(currentItem.drillId, currentItem.qid)
    : null;
  const currentDrill = currentKey ? drillsByKey[currentKey] ?? null : null;
  const currentProblem =
    currentDrill && currentItem
      ? currentDrill.problems.find((p) => p.id === currentItem.qid) ?? null
      : null;

  // Load the current item's drill document if not yet loaded
  useEffect(() => {
    if (!currentItem || !currentKey) return;
    if (drillsByKey[currentKey]) return;

    let cancelled = false;
    setLoadingKey(currentKey);

    const endpoint = isLabId(currentItem.drillId)
      ? `/api/lab?id=${encodeURIComponent(currentItem.drillId)}`
      : `/api/drill?id=${encodeURIComponent(currentItem.drillId)}&review=1`;

    fetch(endpoint, { cache: "no-store" })
      .then(async (res) => {
        if (res.status === 404) {
          if (!cancelled) {
            const remaining = items.filter((item) => item.drillId !== currentItem.drillId || item.qid !== currentItem.qid);
            window.sessionStorage.removeItem(reviewStorageKey(activeScope));
            setItems(remaining);
            setTotalDue((count) => Math.max(0, count - 1));
            if (currentIndex >= remaining.length) setCompleted(true);
          }
          return;
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const raw = await res.json();
        const doc: DrillDocument = isLabId(currentItem.drillId)
          ? labToDrillDocument(raw as LabDetailResponse)
          : (raw as DrillDocument);
        const normalized = normalizeLoadedDrillDoc(doc);
        const prepared: DrillDocument = {
          ...normalized,
          problems: normalized.problems.map((p) =>
            p.id === currentItem.qid
              ? prepareProblemForReviewItem(p, currentItem)
              : p
          ),
        };
        if (!cancelled) {
          setDrillsByKey((prev) => ({ ...prev, [currentKey]: prepared }));
          if (currentItem.unitCode && prepared.unitTitle) {
            const cleanTitle = plainTitle(prepared.unitTitle);
            if (cleanTitle) {
              setUnitTitles((prev) =>
                prev[currentItem.unitCode]
                  ? prev
                  : { ...prev, [currentItem.unitCode]: cleanTitle }
              );
            }
          }
        }
      })
      .catch(() => {
        // leave problem null if load fails
      })
      .finally(() => {
        if (!cancelled) {
          setLoadingKey((prev) => (prev === currentKey ? null : prev));
        }
      });

    return () => {
      cancelled = true;
    };
  }, [currentItem, currentKey, drillsByKey, items, currentIndex, activeScope, setDrillsByKey]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (today && today !== currentLocalDate()) {
        window.sessionStorage.removeItem(reviewStorageKey(activeScope));
        setCompleted(false);
        setItems([]);
        setCurrentIndex(0);
        setToday(currentLocalDate());
        setBatchCounter((count) => count + 1);
      }
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [activeScope, completed, today]);

  // Activate per-question timer on current item
  useEffect(() => {
    const activeProbId =
      !loading && !completed && currentKey ? currentKey : null;
    if (timerStateRef.current.activeProblemId === activeProbId) return;
    const now = Date.now();
    commitTimerState(setActiveProblem(timerStateRef.current, activeProbId, now), now);
  }, [loading, completed, currentKey, commitTimerState]);

  useEffect(() => {
    const handleVisibilityChange = () => {
      const isVisible = !document.hidden;
      const now = Date.now();
      commitTimerState(setVisibility(timerStateRef.current, isVisible, now), now);
    };
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [commitTimerState]);

  const isTimerRunning =
    Boolean(currentKey) &&
    !loading &&
    !completed &&
    timerState.activeProblemId !== null &&
    timerState.isDocumentVisible &&
    !timerState.paused;

  useScreenWakeLock(isTimerRunning);

  useEffect(() => {
    if (!isTimerRunning || !currentKey) return;
    let lastWholeSec = Math.floor(
      getAttemptRawElapsedMs(timerStateRef.current, currentKey, Date.now()) / 1000
    );
    const id = window.setInterval(() => {
      const now = Date.now();
      const wholeSec = Math.floor(
        getAttemptRawElapsedMs(timerStateRef.current, currentKey, now) / 1000
      );
      if (wholeSec !== lastWholeSec) {
        lastWholeSec = wholeSec;
        setTimerNow(now);
      }
    }, 250);
    return () => window.clearInterval(id);
  }, [isTimerRunning, currentKey]);

  const pausedBeforeVariantRef = useRef<boolean | null>(null);
  const handleToggleTimerPause = useCallback(() => {
    const now = Date.now();
    const next = timerStateRef.current.paused
      ? resumeTimer(timerStateRef.current, now)
      : pauseTimer(timerStateRef.current, now);
    commitTimerState(next, now);
  }, [commitTimerState]);

  const handleVariantModeChange = useCallback(
    (inVariantMode: boolean) => {
      const now = Date.now();
      if (inVariantMode) {
        if (pausedBeforeVariantRef.current === null) {
          pausedBeforeVariantRef.current = timerStateRef.current.paused;
        }
        if (!timerStateRef.current.paused) {
          commitTimerState(pauseTimer(timerStateRef.current, now), now);
        }
      } else if (pausedBeforeVariantRef.current !== null) {
        const wasPaused = pausedBeforeVariantRef.current;
        pausedBeforeVariantRef.current = null;
        if (!wasPaused && timerStateRef.current.paused) {
          commitTimerState(resumeTimer(timerStateRef.current, now), now);
        }
      }
    },
    [commitTimerState]
  );

  const updateCurrentProblem = useCallback(
    (
      updater: (prob: Problem) => Problem,
      saveField?: "divergedStep" | "mistakeNote" | "revisitNote"
    ) => {
      if (!currentKey || !currentItem) return;
      setDrillsByKey((prev) => {
        const doc = prev[currentKey];
        if (!doc) return prev;
        const updatedProblems = doc.problems.map((p) =>
          p.id === currentItem.qid ? updater(p) : p
        );
        const updatedDoc: DrillDocument = { ...doc, problems: updatedProblems };
        if (saveField) {
          const updatedProb = updatedProblems.find((p) => p.id === currentItem.qid);
          if (updatedProb) {
            void saveReviewProblemState(
              doc.drillId,
              currentItem.unitCode || doc.unitCode,
              currentItem.qid,
              {
                cycleStartedAt: updatedProb.state.cycleStartedAt,
                [saveField]: updatedProb.state[saveField],
              }
            );
          }
        }
        return { ...prev, [currentKey]: updatedDoc };
      });
    },
    [currentKey, currentItem, setDrillsByKey]
  );

  const incrementHintsUsed = useCallback(() => {
    if (!currentKey) return;
    setHintsByKey((prev) => ({
      ...prev,
      [currentKey]: (prev[currentKey] || 0) + 1,
    }));
  }, [currentKey]);

  const recoverReviewState = useCallback(async (
    item: ReviewItem, expectedCycle: string | null, startingReview = false,
  ): Promise<boolean> => {
    const { drillId, qid } = item;
    const key = reviewItemKey(drillId, qid);
    const before = liveDrills.current[key]?.problems.find((p) => p.id === qid);
    if (!before || getReviewCycle(key, qid) !== expectedCycle) return false;
    const raw = await readSavedPracticeDrill(drillId, qid);
    if (!raw || getReviewCycle(key, qid) !== expectedCycle) return false;
    const latest = liveDrills.current[key]?.problems.find((p) => p.id === qid);
    const fresh = normalizeLoadedDrillDoc(raw.doc).problems.find((p) => p.id === qid);
    if (!latest || !fresh) return false;
    const cycle = fresh.state.cycleStartedAt ?? null;
    if (expectedCycle && (!cycle || compareIsoTimestamps(cycle, expectedCycle) === -1)) return false;
    const hasReviewCycle = Boolean(cycle && raw.reviewCycle === cycle);
    if (startingReview && !hasReviewCycle) return false;
    if (cycle === expectedCycle && latest !== before) return false;
    let restored = hasReviewCycle ? fresh : redactProblemForReview(
      fresh, item.subject === "PRG" ? "PRG" : "MATH", cycle ?? undefined,
    );
    if (!hasReviewCycle) restored.state.cycleStartedAt = cycle ?? undefined;
    if (cycle === expectedCycle) {
      const { userInput, userCode, mistakeNote, revisitNote } = latest.state;
      restored = { ...restored, state: { ...restored.state, userInput, userCode, mistakeNote, revisitNote } };
    } else {
      // Reset keeps notes, so keep any note typed before or during the timed-out Reset.
      const { mistakeNote, revisitNote } = latest.state;
      const state = { ...restored.state, mistakeNote: mistakeNote || "" };
      if (revisitNote) state.revisitNote = revisitNote;
      else delete state.revisitNote;
      restored = { ...restored, state };
    }
    if (hasReviewCycle) reviewCycles.current.set(key, Promise.resolve(cycle));
    else reviewCycles.current.delete(key);
    setDrillsByKey((prev) => ({
      ...prev,
      [key]: { ...prev[key], problems: prev[key].problems.map((p) => p.id === qid ? restored : p) },
    }));
    setHintsByKey((prev) => ({
      ...prev,
      [key]: (restored.state.hintsRevealed || 0) +
        Number(Boolean(restored.state.setupRevealedBeforeAnswer)) +
        Number(Boolean(restored.state.solutionRevealedBeforeAnswer)),
    }));
    if (cycle !== expectedCycle) {
      commitTimerState(resetProblemTimer(timerStateRef.current, key, Date.now()));
    }
    return true;
  }, [commitTimerState, getReviewCycle, setDrillsByKey]);

  const ensureReviewCycle = useCallback(async (item: ReviewItem, earnedOnly = false) => {
    const { drillId, qid } = item;
    const key = reviewItemKey(drillId, qid);
    const live = liveDrills.current[key];
    const problem = live?.problems.find((p) => p.id === qid);
    if (!live || !problem) return null;
    const initialCycle = problem.state.cycleStartedAt ?? null;

    // Steps are earned in the cycle containing the recorded check or Skip.
    if (earnedOnly) return initialCycle && hasSubstantiveAttempt(problem.state) ? live : null;

    let started = reviewCycles.current.get(key);
    if (!started) {
      started = sendPracticeActionDetailed(drillId, qid, { action: "start-review" })
        .then(async (result) => {
          if (needsPracticeRecovery(result) && await recoverReviewState(item, initialCycle, true)) {
            return getReviewCycle(key, qid);
          }
          return result.data?.cycleStartedAt ?? null;
        });
      reviewCycles.current.set(key, started);
    }
    const cycle = await started;
    if (reviewCycles.current.get(key) !== started) {
      return cycle && getReviewCycle(key, qid) === cycle ? liveDrills.current[key] : null;
    }
    if (!cycle) {
      reviewCycles.current.delete(key);
      return null;
    }
    const liveCycle = getReviewCycle(key, qid);
    if (!liveDrills.current[key] || (liveCycle !== initialCycle && liveCycle !== cycle)) return null;
    if (liveCycle !== cycle) {
      setDrillsByKey((prev) => ({
        ...prev,
        [key]: {
          ...prev[key],
          problems: prev[key].problems.map((p) => p.id === qid
            ? { ...p, state: { ...p.state, cycleStartedAt: cycle } }
            : p),
        },
      }));
    }
    return liveDrills.current[key];
  }, [getReviewCycle, recoverReviewState, setDrillsByKey]);

  const pendingHints = useRef(new Set<string>());
  const handleHintRevealed = useCallback(async () => {
    if (!currentKey || !currentItem || !currentProblem || pendingHints.current.has(currentKey)) return;
    if (isLockedAfterCorrect(currentProblem.state) || currentProblem.state.hintsRevealed) return;
    const { drillId, qid } = currentItem;
    pendingHints.current.add(currentKey);
    try {
      const doc = await ensureReviewCycle(currentItem);
      const cycle = doc?.problems.find((p) => p.id === qid)?.state.cycleStartedAt;
      if (!cycle) return;
      const result = await sendPracticeActionDetailed(drillId, qid, { action: "hint" }, cycle);
      if (needsPracticeRecovery(result)) await recoverReviewState(currentItem, cycle);
      if (!result.ok || getReviewCycle(currentKey, qid) !== cycle) return;
      const latest = liveDrills.current[currentKey]?.problems.find((p) => p.id === qid);
      if (!latest || latest.state.hintsRevealed || isLockedAfterCorrect(latest.state)) return;
      timerStateRef.current = recordHint(timerStateRef.current, qid);
      incrementHintsUsed();
      updateCurrentProblem((p) => ({
        ...p,
        state: {
          ...p.state,
          hintsRevealed: 1,
          reviewHintRevealedAt: new Date(Math.max(Date.now(), Date.parse(cycle))).toISOString(),
        },
      }));
    } finally {
      pendingHints.current.delete(currentKey);
    }
  }, [currentKey, currentItem, currentProblem, ensureReviewCycle, getReviewCycle, incrementHintsUsed, recoverReviewState, updateCurrentProblem]);

  const handleExampleViewed = useCallback(
    (viewedAt: string) => {
      incrementHintsUsed();
      updateCurrentProblem((p) => ({
        ...p,
        state: {
          ...p.state,
          exampleViewedAt:
            p.state.exampleViewedAt &&
            isInCycle(p.state.exampleViewedAt, p.state.cycleStartedAt)
              ? p.state.exampleViewedAt
              : viewedAt,
        },
      }));
    },
    [incrementHintsUsed, updateCurrentProblem]
  );

  const handleSimilarProgressSync = useCallback(
    (patch: SimilarProgressPatch) => {
      updateCurrentProblem((p) => {
        const nextState = { ...p.state };
        if (Array.isArray(patch.similarSlots)) {
          nextState.similarSlots = patch.similarSlots;
        }
        if (patch.variantToken && patch.variantRecord) {
          nextState.variants = {
            ...(nextState.variants || {}),
            [patch.variantToken]: patch.variantRecord,
          };
        }
        return { ...p, state: nextState };
      });
    },
    [updateCurrentProblem]
  );

  const setReviewRevealPart = useCallback(
    (key: string, status: { loading: boolean; error: string | null }) => {
      const updated = { ...revealStatusRef.current, [key]: status };
      revealStatusRef.current = updated;
      setRevealStatus(updated);
    },
    []
  );

  const fetchAndMergeReveal = useCallback(async (
    item: ReviewItem, part: "display" | "steps", cycle: string
  ) => {
    const { drillId, qid } = item;
    const key = reviewItemKey(drillId, qid);
    const qs = new URLSearchParams({ drill: drillId, q: qid, part, cycleStartedAt: cycle });
    const result = await fetchRevealJson<Partial<Problem>>(`/api/reveal?${qs}`, {
      logContext: { action: "reveal", part, drillId, qid },
      fallbackError: part === "steps" ? "Couldn't load steps. Try again." : "Couldn't load equation set-up. Try again.",
    });
    if (needsPracticeRecovery(result)) await recoverReviewState(item, cycle);
    if (getReviewCycle(key, qid) !== cycle) return null;
    const data = result.data;
    if (!result.ok || !data) return result.error;

    const patch: Partial<Problem> = {};
    if (part === "steps") {
      if (Array.isArray(data.steps) && data.steps.length) patch.steps = data.steps;
      if (typeof data.answerDisplay === "string") patch.answerDisplay = data.answerDisplay;
      if (typeof data.answerPlain === "string") patch.answerPlain = data.answerPlain;
    } else {
      if (typeof data.display === "string") patch.display = data.display;
      if (typeof data.plainText === "string") patch.plainText = data.plainText;
    }
    if (part === "steps" ? !patch.steps : !(patch.display || patch.plainText)) {
      return part === "steps" ? "Steps are unavailable for this question." : "Equation set-up is unavailable.";
    }
    setDrillsByKey((prev) => {
      const merged = mergeRevealedPatchIntoDrill(prev[key], drillId, qid, patch, cycle);
      return merged ? { ...prev, [key]: merged } : prev;
    });
    return null;
  }, [getReviewCycle, recoverReviewState, setDrillsByKey]);

  const revealReviewPart = useCallback(async (
    item: ReviewItem, part: "display" | "steps", automatic = false
  ) => {
    const { drillId, qid } = item;
    const key = reviewItemKey(drillId, qid);
    const initialCycle = getReviewCycle(key, qid);
    let statusKey = `${key}:${initialCycle ?? ""}:${part}`;
    if (revealStatusRef.current[statusKey]?.loading) return;
    setReviewRevealPart(statusKey, { loading: true, error: null });

    let error: string | null = null;
    const fallback = part === "display"
      ? "Couldn't load equation set-up. Try again."
      : "Couldn't load steps. Try again.";
    // Set once the ceiling has fired and the status was released; a late run must not write status.
    let settled = false;
    const run = async () => {
      const doc = await ensureReviewCycle(item, part === "steps" || automatic);
      if (settled) return;
      const cycle = doc?.problems.find((p) => p.id === qid)?.state.cycleStartedAt;
      if (!doc || !cycle || getReviewCycle(key, qid) !== cycle) {
        if (getReviewCycle(key, qid) === initialCycle) error = fallback;
        return;
      }
      const nextKey = `${key}:${cycle}:${part}`;
      if (nextKey !== statusKey) {
        setReviewRevealPart(statusKey, { loading: false, error: null });
        if (revealStatusRef.current[nextKey]?.loading) return;
        statusKey = nextKey;
        setReviewRevealPart(statusKey, { loading: true, error: null });
      }

      const compute = part === "display" ? computeSetupRevealTransition : computeSolutionRevealTransition;
      const transition = compute(doc, qid);
      if (!transition) return;
      if (!automatic && transition.shouldMarkAssisted) {
        const outcome = await sendPracticeActionDetailed(
          drillId, qid, { action: part === "display" ? "setup" : "steps" }, cycle
        );
        if (needsPracticeRecovery(outcome)) await recoverReviewState(item, cycle);
        if (settled || getReviewCycle(key, qid) !== cycle) return;
        if (!outcome.ok) {
          error = outcome.error || fallback;
          return;
        }
        const updated = compute(liveDrills.current[key], qid);
        if (updated?.shouldMarkAssisted) {
          setDrillsByKey((prev) => ({ ...prev, [key]: updated.updatedDoc }));
          setHintsByKey((prev) => ({ ...prev, [key]: (prev[key] || 0) + 1 }));
        }
      }
      if (transition.partsToReveal.length) {
        if (settled) return;
        error = await fetchAndMergeReveal(item, part, cycle);
      }
    };
    try {
      // Hard ceiling over cycle setup, the practice action, recovery and the fetch, so the
      // control always ends in shown content or an error with Retry.
      const outcome = await withDeadline(run().then(() => "done" as const), getRevealTotalTimeoutMs(), "late" as const);
      if (outcome === "late") error = fallback;
    } catch {
      error = fallback;
    } finally {
      settled = true;
      setReviewRevealPart(statusKey, { loading: false, error });
    }
  }, [ensureReviewCycle, fetchAndMergeReveal, getReviewCycle, recoverReviewState, setDrillsByKey, setReviewRevealPart]);

  const handleSetupRevealed = useCallback(() => {
    if (currentItem) void revealReviewPart(currentItem, "display");
  }, [currentItem, revealReviewPart]);

  const handleSolutionRevealed = useCallback(() => {
    if (currentItem) void revealReviewPart(currentItem, "steps");
  }, [currentItem, revealReviewPart]);

  const handleCheckAnswer = useCallback(
    async (inputOverride?: string) => {
      if (!currentDrill || !currentItem || !currentKey || !currentProblem) return;
      if (isLockedAfterCorrect(currentProblem.state)) return;
      const inputVal = (
        inputOverride !== undefined ? inputOverride : currentProblem.state.userInput
      ).trim();
      if (!inputVal) return;

      const hintsUsed = hintsByKey[currentKey] || 0;
      const now = Date.now();
      const doc = await ensureReviewCycle(currentItem);
      if (!doc) return;
      const qid = currentItem.qid;
      const start = doc.problems.find((p) => p.id === qid);
      const cycle = start?.state.cycleStartedAt ?? null;
      if (!start || getReviewCycle(currentKey, qid) !== cycle) return;
      const timer = timerStateRef.current;
      const res = await executeReviewItemCheck({
        drillDoc: doc,
        item: currentItem,
        inputVal,
        hintsUsed,
        timerState: timer,
        now,
        today: today || undefined,
        existingOutcome: outcomes[currentKey] ?? null,
        recover: () => recoverReviewState(currentItem, cycle),
      });
      if (!res || getReviewCycle(currentKey, qid) !== cycle) return;
      const latest = liveDrills.current[currentKey];
      const applied = computeCheckAnswerTransition(latest, qid, inputVal, res.result, timer, now);
      if (!applied) return;
      const liveInput = latest.problems.find((p) => p.id === qid)?.state.userInput;
      const updatedDoc = liveInput !== undefined && liveInput !== start.state.userInput
        ? { ...applied.updatedDoc, problems: applied.updatedDoc.problems.map((p) => p.id === qid
          ? { ...p, state: { ...p.state, userInput: liveInput } }
          : p) }
        : applied.updatedDoc;
      commitTimerState(res.nextTimerState, now);
      setDrillsByKey((prev) => ({ ...prev, [currentKey]: updatedDoc }));
      for (const part of res.partsToReveal) void revealReviewPart(currentItem, part, true);
      if (res.outcome) {
        const outcome = res.outcome;
        setOutcomes((prev) => ({ ...prev, [currentKey]: outcome }));
      }
    },
    [
      currentDrill,
      currentItem,
      currentKey,
      currentProblem,
      hintsByKey,
      today,
      outcomes,
      commitTimerState,
      ensureReviewCycle,
      getReviewCycle,
      recoverReviewState,
      revealReviewPart,
      setDrillsByKey,
    ]
  );

  const handleSkip = useCallback(async () => {
    if (!currentDrill || !currentItem || !currentKey) return;
    const hintsUsed = hintsByKey[currentKey] || 0;
    const now = Date.now();
    const doc = await ensureReviewCycle(currentItem);
    if (!doc) return;
    const qid = currentItem.qid;
    const cycle = doc.problems.find((p) => p.id === qid)?.state.cycleStartedAt ?? null;
    if (!cycle || getReviewCycle(currentKey, qid) !== cycle) return;
    const timer = timerStateRef.current;
    const res = await executeReviewItemSkip({
      drillDoc: doc,
      item: currentItem,
      hintsUsed,
      timerState: timer,
      now,
      today: today || undefined,
      existingOutcome: outcomes[currentKey] ?? null,
      recover: () => recoverReviewState(currentItem, cycle),
    });
    if (!res || getReviewCycle(currentKey, qid) !== cycle) return;
    const applied = computeSkipProblemTransition(liveDrills.current[currentKey], qid, timer, now);
    if (!applied) return;
    commitTimerState(res.nextTimerState, now);
    setDrillsByKey((prev) => ({ ...prev, [currentKey]: applied.updatedDoc }));
    setOutcomes((prev) => ({ ...prev, [currentKey]: res.outcome }));
  }, [currentDrill, currentItem, currentKey, hintsByKey, today, outcomes, commitTimerState, ensureReviewCycle, getReviewCycle, recoverReviewState, setDrillsByKey]);

  const handleResetProblem = useCallback(async () => {
    if (!currentItem || !currentKey) return false;
    const { drillId, qid } = currentItem;
    const doc = await ensureReviewCycle(currentItem);
    const initialCycle = doc?.problems.find((p) => p.id === qid)?.state.cycleStartedAt;
    if (!initialCycle || getReviewCycle(currentKey, qid) !== initialCycle) return false;
    const result = await sendPracticeActionDetailed(drillId, qid, { action: "reset-review" }, initialCycle);
    if (needsPracticeRecovery(result)) await recoverReviewState(currentItem, initialCycle);
    const reset = result.data;
    if (reset?.replayed) return recoverReviewState(currentItem, initialCycle);
    if (!reset?.cycleStartedAt || getReviewCycle(currentKey, qid) !== initialCycle) return false;
    reviewCycles.current.set(currentKey, Promise.resolve(reset.cycleStartedAt));

    const now = Date.parse(reset.cycleStartedAt);
    const transition = computeResetProblemTransition(liveDrills.current[currentKey], qid, timerStateRef.current, now);
    commitTimerState(transition.nextTimerState, now);
    setDrillsByKey((prev) => ({ ...prev, [currentKey]: transition.updatedDoc }));
    return true;
  }, [currentItem, currentKey, commitTimerState, ensureReviewCycle, getReviewCycle, recoverReviewState, setDrillsByKey]);

  const handleRevisitNoteChange = useCallback(
    (note: string) => {
      if (!currentKey) return;
      setRevisitDraftByKey((prev) => ({ ...prev, [currentKey]: note }));
      updateCurrentProblem(
        (p) => ({
          ...p,
          state: {
            ...p.state,
            revisitNote: note.trim(),
          },
        }),
        "revisitNote"
      );
    },
    [currentKey, updateCurrentProblem]
  );

  const handlePrevItem = useCallback(() => {
    setCurrentIndex((idx) => Math.max(0, idx - 1));
  }, []);

  const handleNextItem = useCallback(() => {
    if (currentIndex >= items.length - 1) {
      setCompleted(true);
    } else {
      setCurrentIndex((idx) => idx + 1);
    }
  }, [currentIndex, items.length]);

  const questionTimerMs =
    currentKey && currentProblem
      ? getProblemDisplayMs(
          currentProblem.state?.durationMs,
          timerState,
          currentKey,
          timerNow
        )
      : 0;

  const summary = summarizeReviewSession(items, outcomes, initialNextDueDate);
  const stillDueCount = Math.max(0, totalDue - Object.keys(outcomes).length);
  const promptsByKey = Object.fromEntries(items.map((item) => {
    const key = reviewItemKey(item.drillId, item.qid);
    const prompt = drillsByKey[key]?.problems.find((problem) => problem.id === item.qid)?.prompt || "";
    return [key, prompt];
  }));
  const missedItems = getMissedReviewItems(items, outcomes, unitTitles, promptsByKey);
  const currentOutcome = currentKey ? outcomes[currentKey] ?? null : null;
  const currentUnitTitle = currentItem
    ? plainTitle(
        currentDrill?.unitTitle ||
          unitTitles[currentItem.unitCode] ||
          currentItem.unitCode
      )
    : undefined;

  useEffect(() => {
    if (isMistakePractice || !completed || items.length === 0) return;
    try {
      window.sessionStorage.setItem(reviewStorageKey(activeScope), JSON.stringify({
        completed: true, items, outcomes, totalDue, unitTitles, today,
        nextDueDate: initialNextDueDate, lastDrillHref,
      }));
    } catch {
      // A full sessionStorage quota must not block the end screen.
    }
  }, [completed, items, outcomes, totalDue, unitTitles, today, initialNextDueDate, lastDrillHref, activeScope, isMistakePractice]);

  const activeRevealCycle = currentProblem?.state.cycleStartedAt ?? "";
  const activeSetupState = currentKey
    ? revealStatus[`${currentKey}:${activeRevealCycle}:display`]
    : undefined;
  const activeStepsState = currentKey
    ? revealStatus[`${currentKey}:${activeRevealCycle}:steps`]
    : undefined;

  return (
    <DailyReviewView
      loading={loading}
      error={error}
      items={items}
      currentIndex={currentIndex}
      currentProblem={currentProblem}
      currentDrillMistakeTags={currentDrill?.mistakeTags || []}
      isLoadingProblem={Boolean(currentKey && loadingKey === currentKey && !currentProblem)}
      completed={completed}
      summary={summary}
      nextDueDate={initialNextDueDate}
      today={today || null}
      unitTitles={unitTitles}
      currentUnitTitle={currentUnitTitle}
      currentOutcome={currentOutcome}
      stillDueCount={stillDueCount}
      missedItems={missedItems}
      onReviewMore={handleReviewMore}
      lastDrillHref={lastDrillHref}
      revealedTrapTag={currentKey ? outcomes[currentKey]?.commonTrapTag ?? null : null}
      revisitNoteDraft={currentKey ? revisitDraftByKey[currentKey] ?? "" : ""}
      questionTimerMs={questionTimerMs}
      totalTimerMs={questionTimerMs}
      isTimerPaused={timerState.paused}
      theme={theme}
      onToggleTheme={handleToggleTheme}
      onToggleTimerPause={handleToggleTimerPause}
      onInputChange={(val) =>
        updateCurrentProblem((p) => ({ ...p, state: { ...p.state, userInput: val } }))
      }
      onCheckAnswer={handleCheckAnswer}
      onSkip={handleSkip}
      onResetProblem={handleResetProblem}
      onHintRevealed={handleHintRevealed}
      onSetupRevealed={handleSetupRevealed}
      onSolutionRevealed={handleSolutionRevealed}
      loadingSetup={Boolean(activeSetupState?.loading)}
      setupError={activeSetupState?.error ?? null}
      onRetrySetup={() => void handleSetupRevealed()}
      loadingSteps={Boolean(activeStepsState?.loading)}
      stepsError={activeStepsState?.error ?? null}
      onRetrySteps={() => void handleSolutionRevealed()}
      onExampleViewed={handleExampleViewed}
      onSimilarProgressSync={handleSimilarProgressSync}
      onVariantModeChange={handleVariantModeChange}
      onMarkDivergedStep={(stepIdx) =>
        updateCurrentProblem(
          (p) => ({ ...p, state: applyDivergedStep(p, stepIdx) }),
          "divergedStep"
        )
      }
      onSetScore={(score) => {
        if (!currentDrill || !currentItem || !currentProblem) return;
        const cycle = currentProblem.state.cycleStartedAt ?? null;
        void sendPracticeActionDetailed(currentDrill.drillId, currentItem.qid, { action: "self-score", score }, cycle)
          .then((result) => { if (needsPracticeRecovery(result)) return recoverReviewState(currentItem, cycle); });
        updateCurrentProblem(
          (p) => ({ ...p, state: applySelfScore(p.state, score) })
        );
      }}
      onToggleMistakeTag={(tagId) => {
        if (!currentDrill || !currentItem || !currentProblem || tagId === "concept-gap") return;
        const cycle = currentProblem.state.cycleStartedAt ?? null;
        void sendPracticeActionDetailed(currentDrill.drillId, currentItem.qid, { action: "toggle-mistake", tag: tagId }, cycle)
          .then((result) => { if (needsPracticeRecovery(result)) return recoverReviewState(currentItem, cycle); });
        updateCurrentProblem(
          (p) => ({ ...p, state: toggleMistakeTag(p.state, tagId) })
        );
      }}
      onMistakeNoteChange={(note) =>
        updateCurrentProblem(
          (p) => ({ ...p, state: { ...p.state, mistakeNote: note } }),
          "mistakeNote"
        )
      }
      onRevisitNoteChange={handleRevisitNoteChange}
      onPrevItem={handlePrevItem}
      onNextItem={handleNextItem}
    />
  );
};
