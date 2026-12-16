"use client";

import React, {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react";
import dynamic from "next/dynamic";
import { ChoiceOptionGroup } from "@/components/ChoiceOptionGroup";
import {
  ANSWER_FIELD_CONTAINER_CLASS,
  InlineCheckButton,
  PlainAnswerField,
} from "@/components/workspace/PlainAnswerField";
import type { MathLiveInputHandle } from "@/components/math/MathLiveInput";
import { MathReadingField } from "@/components/math/MathReadingField";
import { MathPalette } from "@/components/math/MathPalette";
import { ChoiceResultStatus } from "@/lib/answerFeedback";
import {
  getUnitKeyboardProfile,
  isMathLiveSupportedAnswerSpec,
  MathInputMode,
  readMathInputMode,
  writeMathInputMode,
} from "@/lib/mathInput";
import { isTouchPrimaryDevice } from "@/lib/mathPalette";
import { AnswerSpec, ChoiceOption } from "@/types/drill";

const DynamicMathLiveInput = dynamic(
  () => import("@/components/math/MathLiveInput"),
  {
    ssr: false,
    loading: () => (
      <div className="flex-1 min-w-0 h-touch pl-space-3 pr-space-12 py-space-2 flex items-center text-sm text-foreground-faint">
        Loading math input…
      </div>
    ),
  }
);

export interface MathAnswerAreaHandle {
  focus: () => void;
  select: () => void;
  getPlainText: () => string;
  isPanelOpen: () => boolean;
  closePanel: () => void;
}

export interface MathAnswerAreaProps {
  itemKey: string;
  mathReadingKey?: string;
  ariaLabel: string;
  value: string;
  answerSpec: AnswerSpec;
  prompt: string;
  inputHint?: string;
  placeholder: string;
  unitCode?: string;
  drillTitle?: string;
  isChecking: boolean;
  locked?: boolean;
  isChoice: boolean;
  hasLineChoice: boolean;
  choiceOptions?: ChoiceOption[];
  choiceLocked: boolean;
  checkingOptionId: string | null;
  choiceResultStatus: ChoiceResultStatus;
  useSessionInputMode?: boolean;
  autoFocusOnMount?: boolean;
  onSelectChoice: (optId: string) => void;
  onChange: (val: string) => void;
  onCheck: (inputOverride?: string) => void;
}

const REVIEW_MATH_INPUT_MODE_KEY = "learningos:review-math-input-mode";

/**
 * Reusable Math answer input area supporting choice options, MathLive + palette + Math/Plain
 * toggle (shared persisted mode), and plain-text input with embedded `=` check button.
 */
export const MathAnswerArea = forwardRef<MathAnswerAreaHandle, MathAnswerAreaProps>(
  function MathAnswerArea(
    {
      itemKey,
      mathReadingKey,
      ariaLabel,
      value,
      answerSpec,
      prompt,
      inputHint,
      placeholder,
      unitCode,
      drillTitle,
      isChecking,
      locked = false,
      isChoice,
      hasLineChoice,
      choiceOptions,
      choiceLocked,
      checkingOptionId,
      choiceResultStatus,
      useSessionInputMode = false,
      autoFocusOnMount = false,
      onSelectChoice,
      onChange,
      onCheck,
    },
    ref
  ) {
    const [inputMode, setInputMode] = useState<MathInputMode>("math");
    const [inputModeLoaded, setInputModeLoaded] = useState(false);
    const [panelOpen, setPanelOpen] = useState(false);
    const answerInputRef = useRef<HTMLInputElement | null>(null);
    const mathLiveRef = useRef<MathLiveInputHandle | null>(null);

    useEffect(() => {
      if (useSessionInputMode) {
        try {
          const saved = window.sessionStorage.getItem(REVIEW_MATH_INPUT_MODE_KEY);
          setInputMode(saved === "plain" ? "plain" : "math");
        } catch {
          setInputMode("math");
        }
      } else {
        setInputMode(readMathInputMode());
      }
      setInputModeLoaded(true);
    }, [useSessionInputMode]);

    useEffect(() => {
      if (isTouchPrimaryDevice()) {
        setPanelOpen(false);
      }
    }, [itemKey]);

    const isMathLiveSupported = isMathLiveSupportedAnswerSpec(answerSpec);
    const useMathLive = !isChoice && isMathLiveSupported && inputMode === "math";
    const supportsMathReading = !isChoice && !hasLineChoice &&
      (answerSpec.type === "number" || answerSpec.type === "expression" || answerSpec.type === "complex");

    useEffect(() => {
      if (!autoFocusOnMount || !inputModeLoaded || isChoice) return;
      const frame = requestAnimationFrame(() => {
        if (useMathLive) {
          mathLiveRef.current?.focus();
        } else {
          answerInputRef.current?.focus();
        }
      });
      return () => cancelAnimationFrame(frame);
    }, [autoFocusOnMount, inputModeLoaded, itemKey, useMathLive, isChoice]);

    const keyboardProfile = useMemo(
      () =>
        getUnitKeyboardProfile({
          unitCode,
          drillTitle,
          prompt,
          inputHint,
        }),
      [unitCode, drillTitle, prompt, inputHint]
    );

    const getPlainText = useCallback(
      () => useMathLive
        ? mathLiveRef.current?.getPlainText() ?? value
        : answerInputRef.current?.value ?? value,
      [useMathLive, value]
    );

    useImperativeHandle(
      ref,
      () => ({
        focus: () => {
          if (useMathLive) {
            mathLiveRef.current?.focus();
          } else {
            answerInputRef.current?.focus();
          }
        },
        select: () => {
          if (useMathLive) {
            mathLiveRef.current?.focus();
            mathLiveRef.current?.select();
            return;
          }
          answerInputRef.current?.focus();
          answerInputRef.current?.select();
        },
        getPlainText,
        isPanelOpen: () => panelOpen,
        closePanel: () => {
          setPanelOpen(false);
          if (useMathLive) {
            mathLiveRef.current?.focus();
          }
        },
      }),
      [getPlainText, panelOpen, useMathLive]
    );

    const handleInputModeChange = (nextMode: MathInputMode) => {
      if (nextMode === inputMode) {
        if (nextMode === "math") {
          mathLiveRef.current?.focus();
        } else {
          answerInputRef.current?.focus();
        }
        return;
      }

      if (nextMode === "plain") {
        const plain = mathLiveRef.current?.getPlainText();
        if (plain !== undefined && plain !== value) {
          onChange(plain);
        }
        setPanelOpen(false);
        setInputMode("plain");
        if (useSessionInputMode) {
          try {
            window.sessionStorage.setItem(REVIEW_MATH_INPUT_MODE_KEY, "plain");
          } catch {
            // ignore storage errors
          }
        } else {
          writeMathInputMode("plain");
        }
        requestAnimationFrame(() => {
          answerInputRef.current?.focus();
        });
      } else {
        setInputMode("math");
        if (useSessionInputMode) {
          try {
            window.sessionStorage.setItem(REVIEW_MATH_INPUT_MODE_KEY, "math");
          } catch {
            // ignore storage errors
          }
        } else {
          writeMathInputMode("math");
        }
        requestAnimationFrame(() => {
          mathLiveRef.current?.focus();
        });
      }
    };

    const handleMathFieldFocus = useCallback(() => {
      if (isTouchPrimaryDevice()) {
        setPanelOpen(true);
      }
    }, []);

    const handleInsertLatex = useCallback((latex: string) => {
      mathLiveRef.current?.insertLatex(latex);
    }, []);

    return (
      <>
        {isChoice && !hasLineChoice && choiceOptions && (
          <ChoiceOptionGroup
            options={choiceOptions}
            selectedValue={value}
            onSelect={onSelectChoice}
            disabled={choiceLocked}
            checkingOptionId={checkingOptionId}
            resultStatus={choiceResultStatus}
            layout="wrap"
          />
        )}

        {!isChoice && isMathLiveSupported && (
          <div
            onKeyDown={(e) => {
              if (e.key === "Escape" && panelOpen) {
                e.preventDefault();
                setPanelOpen(false);
                mathLiveRef.current?.focus();
              }
            }}
            className="space-y-space-2"
          >
            {useMathLive ? (
              <div className={ANSWER_FIELD_CONTAINER_CLASS}>
                <DynamicMathLiveInput
                  value={value}
                  placeholder={placeholder}
                  ariaLabel={ariaLabel}
                  variables={answerSpec.variables}
                  disabled={isChecking || locked}
                  fieldRef={mathLiveRef}
                  onChange={(val) => {
                    if (!locked) onChange(val);
                  }}
                  onCheck={(plain) => {
                    if (!locked) onCheck(plain);
                  }}
                  onFocus={handleMathFieldFocus}
                  onEscape={() => {
                    if (!panelOpen) return false;
                    setPanelOpen(false);
                    return true;
                  }}
                />
                <InlineCheckButton
                  onClick={() => {
                    if (!locked) onCheck();
                  }}
                  disabled={locked || isChecking || !value.trim()}
                  isChecking={isChecking}
                />
              </div>
            ) : (
              <PlainAnswerField
                inputRef={answerInputRef}
                value={value}
                onChange={onChange}
                onCheck={() => onCheck()}
                placeholder={placeholder}
                aria-label={ariaLabel}
                isChecking={isChecking}
                locked={locked}
                renderMathPlaceholder
              />
            )}

            <MathPalette
              inputMode={inputMode}
              onModeChange={handleInputModeChange}
              keyboardProfile={keyboardProfile}
              panelOpen={panelOpen}
              onTogglePanel={() => {
                if (locked) return;
                setPanelOpen((prev) => !prev);
                mathLiveRef.current?.focus();
              }}
              onInsertLatex={handleInsertLatex}
              disabled={isChecking || locked}
            />
          </div>
        )}

        {mathReadingKey && supportsMathReading && (
          <MathReadingField key={mathReadingKey} mathValue={value} getPlainText={getPlainText} />
        )}

        {!isChoice && !isMathLiveSupported && (
          <PlainAnswerField
            inputRef={answerInputRef}
            value={value}
            onChange={onChange}
            onCheck={() => onCheck()}
            placeholder={placeholder}
            aria-label={ariaLabel}
            isChecking={isChecking}
            locked={locked}
            renderMathPlaceholder
          />
        )}
      </>
    );
  }
);
