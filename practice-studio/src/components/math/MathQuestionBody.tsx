"use client";

import React from "react";
import { FormattedText } from "@/components/FormattedText";
import { MathFigure } from "@/components/MathFigure";
import { LineChoicePrompt, ParsedLineChoicePrompt } from "@/components/LineChoicePrompt";
import { ChoiceResultStatus } from "@/lib/answerFeedback";
import { pausedFadeClass } from "@/lib/pausedFade";
import { MathFigureSpec } from "@/types/figure";
import { VisualSpec } from "@/types/drill";

export interface MathQuestionBodyProps {
  header?: React.ReactNode;
  prompt: string;
  figure?: MathFigureSpec;
  visual?: VisualSpec;
  lineChoiceData: ParsedLineChoicePrompt | null;
  selectedValue: string;
  onSelectChoice: (optId: string) => void;
  choiceLocked: boolean;
  checkingOptionId: string | null;
  choiceResultStatus: ChoiceResultStatus;
  /** Question clock is paused: dim the prompt and figure (the header with the timer stays full strength). */
  paused?: boolean;
}

/** Shared Math question prompt (or inline LineChoicePrompt) and optional full-width MathFigure. */
export const MathQuestionBody: React.FC<MathQuestionBodyProps> = ({
  header,
  prompt,
  figure,
  visual,
  lineChoiceData,
  selectedValue,
  onSelectChoice,
  choiceLocked,
  checkingOptionId,
  choiceResultStatus,
  paused = false,
}) => {
  return (
    <>
      <div className="space-y-2">
        {header}

        <div
          className={`text-base leading-relaxed text-foreground min-w-0 ${
            lineChoiceData ? "" : pausedFadeClass(paused)
          }`}
          data-paused-fade={paused && !lineChoiceData ? "true" : undefined}
        >
          {lineChoiceData ? (
            <LineChoicePrompt
              paused={paused}
              parsed={lineChoiceData}
              selectedValue={selectedValue}
              onSelect={onSelectChoice}
              disabled={choiceLocked}
              checkingOptionId={checkingOptionId}
              resultStatus={choiceResultStatus}
            />
          ) : (
            <FormattedText text={prompt} block />
          )}
        </div>
      </div>

      {(figure || visual) && (
        <div
          className={`w-full ${pausedFadeClass(paused)}`}
          data-paused-fade={paused ? "true" : undefined}
        >
          <MathFigure figure={figure || visual!} className="w-full" />
        </div>
      )}
    </>
  );
};
