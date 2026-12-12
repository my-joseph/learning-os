"use client";

import React, {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react";
import { Check, Copy } from "lucide-react";
import { CopyButton } from "@/components/ui/CopyButton";
import { Reveal } from "@/components/motion/Reveal";
import { MathBlock } from "@/components/MathRender";
import { parseLineChoicePrompt } from "@/components/LineChoicePrompt";
import {
  AnswerResultCard,
  ResultCardSecondaryAction,
} from "@/components/AnswerResultCard";
import { ProblemAssistSection } from "@/components/workspace/ProblemAssistSection";
import { useChoiceController } from "@/components/workspace/useChoiceController";
import { MathQuestionBody } from "@/components/math/MathQuestionBody";
import { MathAnswerArea, MathAnswerAreaHandle } from "@/components/math/MathAnswerArea";
import { getProblemPlaceholder } from "@/lib/mathInput";
import { hasSubstantiveAttempt } from "@/lib/reviewGuard";
import { isLockedAfterCorrect } from "@/lib/scoring";
import { CheckResult, MistakeTag, Problem } from "@/types/drill";
import type { SkipOptions } from "@/hooks/types";

export interface MathItemViewHandle {
  focusAnswer: () => void;
  selectAnswer: () => void;
  isPanelOpen: () => boolean;
  closePanel: () => void;
  openSteps: () => void;
  isStepsOpen: () => boolean;
}

export interface MathItemViewProps {
  problem: Problem;
  header: React.ReactNode;
  unitCode?: string;
  mathReadingScope?: string;
  drillTitle?: string;
  mistakeTags: MistakeTag[];
  isLastQuestion?: boolean;
  isReviewSession?: boolean;
  isVariant?: boolean;
  useSessionInputMode?: boolean;
  isCorrectOnRetry?: boolean;
  /** The question clock is paused: the prompt and figure fade (answer input stays usable). */
  questionPaused?: boolean;
  reviewScheduleNote?: string | null;
  skipLabel?: string;
  nextLabel?: string;
  backLabel?: string;
  retryLabel?: string;
  retryAriaLabel?: string;
  resultFootnote?: string | null;
  resultTitleOverride?: string;
  resultSecondaryActions?: ResultCardSecondaryAction[];
  autoFocusPrimaryAction?: boolean;
  autoRevealOnCorrect?: boolean;
  autoRevealOnSkip?: boolean;
  hideShowStepsButton?: boolean;
  loadingHint?: boolean;
  hintError?: string | null;
  onRetryHint?: () => void;
  loadingSetup?: boolean;
  setupError?: string | null;
  onRetrySetup?: () => void;
  loadingSteps?: boolean;
  stepsError?: string | null;
  onRetrySteps?: () => void;
  ariaLabel?: string;
  choiceKeyboardEnabled?: boolean;
  onInputChange: (val: string) => void;
  onCheckAnswer: (inputOverride?: string) => Promise<void> | void;
  onSkip?: (opts?: SkipOptions) => void;
  onMarkDivergedStep?: (stepIdx: number) => void;
  onReset: () => Promise<boolean | void> | void;
  onHintRevealed?: () => void;
  onSetupRevealed?: () => void;
  onSolutionRevealed?: () => void;
  onStepsOpenChange?: (open: boolean) => void;
  onNextQuestion?: () => void;
  onOpenReview?: () => void;
  onBack?: () => void;
  afterResultCard?: React.ReactNode;
  supplement?: React.ReactNode;
  footer?: React.ReactNode;
}

/**
 * Reusable Math question card body shared between drill questions and similar-question variants:
 * prompt/figure (`MathQuestionBody`), input (`MathAnswerArea`), `AnswerResultCard`, and
 * `ProblemAssistSection` (Reset, equation set-up, Hint, Show steps, Skip).
 */
export const MathItemView = forwardRef<MathItemViewHandle, MathItemViewProps>(
  function MathItemView(
    {
      problem,
      header,
      unitCode,
      mathReadingScope,
      drillTitle,
      mistakeTags,
      isLastQuestion = false,
      isReviewSession = false,
      isVariant = false,
      useSessionInputMode,
      isCorrectOnRetry = false,
      questionPaused = false,
      reviewScheduleNote = null,
      skipLabel = "Skip",
      nextLabel = "Next question",
      backLabel,
      retryLabel,
      retryAriaLabel,
      resultFootnote = null,
      resultTitleOverride,
      resultSecondaryActions,
      autoFocusPrimaryAction = false,
      autoRevealOnCorrect = true,
      autoRevealOnSkip,
      hideShowStepsButton = false,
      loadingHint = false,
      hintError = null,
      onRetryHint,
      loadingSetup = false,
      setupError = null,
      onRetrySetup,
      loadingSteps = false,
      stepsError = null,
      onRetrySteps,
      ariaLabel,
      choiceKeyboardEnabled = true,
      onInputChange,
      onCheckAnswer,
      onSkip,
      onMarkDivergedStep,
      onReset,
      onHintRevealed,
      onSetupRevealed,
      onSolutionRevealed,
      onStepsOpenChange,
      onNextQuestion,
      onOpenReview,
      onBack,
      afterResultCard,
      supplement,
      footer,
    },
    ref
  ) {
    const allowAutoRevealOnSkip = autoRevealOnSkip ?? !isReviewSession;
    const shouldAutoReveal = (p: Problem) =>
      autoRevealOnCorrect &&
      (p.state.lastCheck?.verdict === "correct" ||
        (allowAutoRevealOnSkip && Boolean(p.state.skipped)));

    const [showHint, setShowHint] = useState(false);
    const [showSolution, setShowSolution] = useState(() => shouldAutoReveal(problem));
    const [isChecking, setIsChecking] = useState(false);
    const [mathReadingReset, setMathReadingReset] = useState(0);
    // Equation set-up (display + plain-text) is hidden until the learner asks for it or finishes the problem.
    const [showSetup, setShowSetup] = useState(() => shouldAutoReveal(problem));
    const [lockedStepsNotice, setLockedStepsNotice] = useState(false);
    const answerAreaRef = useRef<MathAnswerAreaHandle | null>(null);
    const stepsRef = useRef<HTMLDivElement | null>(null);

    const {
      isChoice,
      choiceOptions,
      checkingOptionId,
      choiceLocked,
      choiceResultStatus,
      handleChoiceSelect,
      unlockChoiceRetry,
      resetChoiceState,
    } = useChoiceController({
      problem,
      isChecking,
      setIsChecking,
      onInputChange,
      onCheckAnswer,
      enabled: choiceKeyboardEnabled,
      isVariant,
    });

    const hasSetup = Boolean(problem.hasSetup || problem.display || problem.plainText);
    const answered = hasSubstantiveAttempt(problem.state, { isVariant });
    const hasAttempt = answered;
    const setupUnopenedUnattempted =
      hasSetup &&
      !hasAttempt &&
      !showSetup &&
      !problem.state.setupRevealedBeforeAnswer;
    const answerLocked = isLockedAfterCorrect(problem.state, { isVariant });
    const hasCorrectAttempt = answerLocked;

    // Daily Review adopts a server cycle on its first action. Its Reset callback
    // closes disclosures after the server acknowledges an actual reset.
    const disclosureCycle = isReviewSession && !isVariant ? null : problem.state.cycleStartedAt;

    useEffect(() => {
      const reveal =
        autoRevealOnCorrect &&
        (problem.state.lastCheck?.verdict === "correct" ||
          (allowAutoRevealOnSkip && Boolean(problem.state.skipped)));
      setShowSolution(reveal);
      setShowSetup(reveal);
      setShowHint(false);
      setLockedStepsNotice(false);
    }, [
      autoRevealOnCorrect,
      allowAutoRevealOnSkip,
      problem.id,
      disclosureCycle,
      problem.state.lastCheck?.verdict,
      problem.state.skipped,
    ]);

    useEffect(() => {
      if (hasAttempt) setLockedStepsNotice(false);
    }, [hasAttempt]);

    useEffect(() => {
      if (!isReviewSession || !hasAttempt) return;
      let secondFrame: number | null = null;
      const firstFrame = requestAnimationFrame(() => {
        const btn = document.querySelector<HTMLButtonElement>(
          '[data-review-primary-action="true"]'
        );
        if (btn) {
          btn.focus();
          return;
        }
        secondFrame = requestAnimationFrame(() => {
          document
            .querySelector<HTMLButtonElement>('[data-review-primary-action="true"]')
            ?.focus();
        });
      });
      return () => {
        cancelAnimationFrame(firstFrame);
        if (secondFrame !== null) cancelAnimationFrame(secondFrame);
      };
    }, [
      isReviewSession,
      hasAttempt,
      problem.id,
      problem.state.lastCheck?.verdict,
      problem.state.attempts?.length,
    ]);

    useEffect(() => {
      onStepsOpenChange?.(showSolution);
    }, [showSolution, onStepsOpenChange]);

    const toggleSetup = () => {
      if (!showSetup && (!answered || (!problem.display && !problem.plainText)) && onSetupRevealed) {
        onSetupRevealed();
      }
      setShowSetup(!showSetup);
    };

    const lastCheck: CheckResult | null | undefined = problem.state.lastCheck;
    const placeholder = getProblemPlaceholder(problem);

    const triggerCheck = async (inputOverride?: string) => {
      if (isChecking || answerLocked) return;
      const resolved =
        inputOverride !== undefined
          ? inputOverride
          : answerAreaRef.current?.getPlainText() ?? problem.state.userInput;
      if (!resolved.trim()) return;
      if (resolved !== problem.state.userInput) {
        onInputChange(resolved);
      }
      setIsChecking(true);
      try {
        await onCheckAnswer(resolved);
      } finally {
        setIsChecking(false);
      }
    };

    const lineChoiceData = useMemo(
      () =>
        isChoice
          ? parseLineChoicePrompt(problem.prompt, problem.answerSpec.options)
          : null,
      [isChoice, problem.prompt, problem.answerSpec.options]
    );

    const handleTryAgain = () => {
      if (isChoice) {
        unlockChoiceRetry();
        return;
      }
      answerAreaRef.current?.select();
    };

    const handleShowStepsFromCard = () => {
      if (!isVariant && !hasAttempt) {
        setLockedStepsNotice(true);
        setShowSolution(true);
      } else if (!showSolution) {
        setLockedStepsNotice(false);
        if ((!hasCorrectAttempt || !problem.steps?.length) && onSolutionRevealed) {
          onSolutionRevealed();
        }
        setShowSolution(true);
      } else if (stepsError) {
        (onRetrySteps ?? onSolutionRevealed)?.();
      }
      requestAnimationFrame(() => {
        stepsRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    };

    useImperativeHandle(
      ref,
      () => ({
        focusAnswer: () => {
          if (isChoice) {
            unlockChoiceRetry();
            return;
          }
          answerAreaRef.current?.focus();
        },
        selectAnswer: () => {
          if (isChoice) {
            unlockChoiceRetry();
            return;
          }
          answerAreaRef.current?.select();
        },
        isPanelOpen: () => answerAreaRef.current?.isPanelOpen() ?? false,
        closePanel: () => answerAreaRef.current?.closePanel(),
        openSteps: handleShowStepsFromCard,
        isStepsOpen: () => showSolution,
      }),
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [isChoice, unlockChoiceRetry, showSolution, hasCorrectAttempt, hasAttempt, isVariant, problem.id, problem.steps, stepsError, onSolutionRevealed, onRetrySteps]
    );

    const readingEnabled = mathReadingScope && problem.readingPractice === "v1";
    const hasSetupContent = Boolean(problem.display || (problem.plainText && !isChoice));

    return (
      <>
        {/* 1 & 2. Question header + prompt (text-base, leading-relaxed) + optional figure */}
        <MathQuestionBody
          header={header}
          prompt={problem.prompt}
          figure={problem.figure}
          visual={problem.visual}
          lineChoiceData={lineChoiceData}
          selectedValue={problem.state.userInput}
          onSelectChoice={(optId) => void handleChoiceSelect(optId)}
          choiceLocked={choiceLocked}
          checkingOptionId={checkingOptionId}
          choiceResultStatus={choiceResultStatus}
          paused={questionPaused}
        />

        {/* 3. Answer input / choice options + calm Result Card */}
        <div className="space-y-3">
          <MathAnswerArea
            ref={answerAreaRef}
            itemKey={problem.id}
            mathReadingKey={readingEnabled ? JSON.stringify([
              mathReadingScope, problem.id, problem.state.cycleStartedAt, mathReadingReset,
            ]) : undefined}
            ariaLabel={ariaLabel ?? `Answer for question ${problem.id}`}
            value={problem.state.userInput}
            answerSpec={problem.answerSpec}
            prompt={problem.prompt}
            inputHint={problem.inputHint}
            placeholder={placeholder}
            unitCode={unitCode}
            drillTitle={drillTitle}
            isChecking={isChecking}
            locked={answerLocked}
            isChoice={isChoice}
            hasLineChoice={Boolean(lineChoiceData)}
            choiceOptions={choiceOptions}
            choiceLocked={choiceLocked}
            checkingOptionId={checkingOptionId}
            choiceResultStatus={choiceResultStatus}
            useSessionInputMode={useSessionInputMode ?? isReviewSession}
            autoFocusOnMount={isReviewSession && !hasAttempt}
            onSelectChoice={(optId) => void handleChoiceSelect(optId)}
            onChange={(val) => {
              if (!answerLocked) onInputChange(val);
            }}
            onCheck={(override) => void triggerCheck(override)}
          />

          {/* 4. Calm Result Card directly under the answer area */}
          <AnswerResultCard
            lastCheck={lastCheck}
            state={problem.state}
            problem={problem}
            mistakeTags={mistakeTags}
            isLastQuestion={isLastQuestion}
            isReviewSession={isReviewSession}
            isVariant={isVariant}
            isCorrectOnRetry={isCorrectOnRetry}
            nextLabel={nextLabel}
            scheduleNote={isReviewSession ? reviewScheduleNote : null}
            backLabel={backLabel}
            retryLabel={retryLabel}
            retryAriaLabel={retryAriaLabel}
            footnote={resultFootnote}
            titleOverride={resultTitleOverride}
            autoFocusPrimaryAction={autoFocusPrimaryAction}
            secondaryActions={resultSecondaryActions}
            onNextQuestion={onNextQuestion}
            onOpenReview={onOpenReview}
            onTryAgain={handleTryAgain}
            onShowSteps={handleShowStepsFromCard}
            onBack={onBack}
          />

          {afterResultCard}
        </div>

        {supplement}

        {/* 5. Quiet secondary actions: Reset / equation set-up / hint / steps / skip */}
        <ProblemAssistSection
          problem={problem}
          hasAttempt={hasAttempt}
          showHint={showHint}
          onToggleHint={() => {
            if (!showHint && onHintRevealed) {
              onHintRevealed();
            }
            setShowHint(!showHint);
          }}
          showSolution={showSolution}
          onToggleSolution={() => {
            if (!showSolution && !isVariant && !hasAttempt) {
              setLockedStepsNotice(true);
              setShowSolution(true);
              return;
            }
            if (!showSolution && (!hasCorrectAttempt || !problem.steps?.length) && onSolutionRevealed) {
              onSolutionRevealed();
            }
            setShowSolution(!showSolution);
          }}
          stepsLocked={lockedStepsNotice && !hasAttempt && !isVariant}
          stepsRef={stepsRef}
          showStepsHeader={true}
          loadingHint={loadingHint}
          hintError={hintError}
          onRetryHint={onRetryHint}
          loadingSetup={loadingSetup}
          setupError={setupError}
          onRetrySetup={onRetrySetup}
          loadingSteps={loadingSteps}
          stepsError={stepsError}
          onRetrySteps={onRetrySteps}
          onMarkDivergedStep={onMarkDivergedStep}
          onReset={() => {
            const applyLocalReset = () => {
              setShowHint(false);
              setShowSetup(false);
              setShowSolution(false);
              setLockedStepsNotice(false);
              resetChoiceState();
            };
            if (readingEnabled) setMathReadingReset((reset) => reset + 1);
            const result = onReset();
            if (result && typeof (result as Promise<unknown>).then === "function") {
              void (result as Promise<boolean | void>).then((ok) => {
                if (ok !== false) applyLocalReset();
              });
            } else {
              applyLocalReset();
            }
          }}
          onSkip={
            onSkip
              ? () => {
                  // Record the auto-opened hint together with the server skip.
                  const countHint = Boolean(allowAutoRevealOnSkip && !showHint && onHintRevealed);
                  if (allowAutoRevealOnSkip) {
                    setShowHint(true);
                    setShowSolution(true);
                  }
                  onSkip({ countHint });
                }
              : undefined
          }
          skipLabel={skipLabel}
          hasSetup={hasSetup}
          showSetup={showSetup}
          setupUnopenedUnattempted={setupUnopenedUnattempted}
          onToggleSetup={toggleSetup}
          hideShowStepsButton={hideShowStepsButton || (!hasAttempt && !lockedStepsNotice)}
          setupDisclosure={
            hasSetupContent ? (
              <Reveal show={Boolean(hasSetup && showSetup)}>
                {hasSetup && showSetup && (
                  <div className="bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-800 rounded-xl p-4 space-y-2.5">
                    {problem.display && (
                      <div className="min-w-0 overflow-x-auto overflow-y-hidden [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden text-sm text-zinc-900 dark:text-zinc-100">
                        <MathBlock latex={problem.display} />
                      </div>
                    )}
                    {/* CAS copy row: only for typed answers; on choice questions the plain text is just the prompt. */}
                    {problem.plainText && !isChoice && (
                      <div
                        className={`flex flex-wrap items-center justify-between gap-2 text-xs ${
                          problem.display
                            ? "pt-2.5 border-t border-zinc-200 dark:border-zinc-800"
                            : ""
                        }`}
                      >
                        <code className="inline-code">
                          {problem.plainText}
                        </code>
                        <CopyButton
                          text={problem.plainText}
                          className="inline-flex items-center justify-center gap-1.5 min-h-[44px] min-w-[44px] sm:min-h-0 sm:min-w-0 sm:h-7 px-2.5 rounded-lg text-zinc-600 dark:text-zinc-400 hover:text-zinc-900 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-zinc-800 border border-zinc-200 dark:border-zinc-800 bg-surface-panel transition-colors shrink-0"
                          copiedContent={
                            <>
                              <Check className="w-3.5 h-3.5" />
                              <span>Copied</span>
                            </>
                          }
                        >
                          <>
                            <Copy className="w-3.5 h-3.5" />
                            <span>Copy</span>
                          </>
                        </CopyButton>
                      </div>
                    )}
                  </div>
                )}
              </Reveal>
            ) : undefined
          }
        />

        {footer}
      </>
    );
  }
);
