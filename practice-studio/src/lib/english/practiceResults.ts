import type { PracticeChannel, ResultsCounts } from "./practiceTypes";

export interface ChannelCounts {
  gradedCorrect: number;
  gradedTotal: number;
  selfChecked: number;
  formChecked: number;
  formPassed: number;
}

/** Combines grammar and vocabulary axes for one channel without mixing graded and self-checked work. */
export function summarizeChannelCounts(counts: ResultsCounts, channel: PracticeChannel): ChannelCounts | null {
  const axes = [counts.byAxis[`grammar:${channel}`], counts.byAxis[`vocabulary:${channel}`]].filter(Boolean);
  if (axes.length === 0) return null;
  const result = axes.reduce<ChannelCounts>((total, axis) => ({
    gradedCorrect: total.gradedCorrect + (axis?.gradedCorrect ?? 0),
    gradedTotal: total.gradedTotal + (axis?.gradedTotal ?? 0),
    selfChecked: total.selfChecked + (axis?.selfChecked ?? 0),
    formChecked: total.formChecked + (axis?.formChecked ?? 0),
    formPassed: total.formPassed + (axis?.formPassed ?? 0),
  }), { gradedCorrect: 0, gradedTotal: 0, selfChecked: 0, formChecked: 0, formPassed: 0 });
  return Object.values(result).some((value) => value !== 0) ? result : null;
}
