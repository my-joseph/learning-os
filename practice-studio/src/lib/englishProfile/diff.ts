import type {
  WritingCheckChange,
  WritingComparison,
  WritingFeedback,
} from "./types";

function splitDisplayUnits(text: string): string[] {
  return text
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .flatMap((line) => line.split(/(?<=[.!?])\s+/))
    .map((unit) => unit.trim())
    .filter(Boolean);
}

export function compareProfileDrafts(
  firstDraft: string,
  firstFeedback: WritingFeedback,
  revisedDraft: string,
  revisedFeedback: WritingFeedback,
): WritingComparison {
  const firstUnits = splitDisplayUnits(firstDraft);
  const revisedUnits = splitDisplayUnits(revisedDraft);

  const firstSet = new Set(firstUnits);
  const revisedSet = new Set(revisedUnits);

  const removedLines = firstUnits.filter((unit) => !revisedSet.has(unit));
  const addedLines = revisedUnits.filter((unit) => !firstSet.has(unit));
  const unchangedLines = revisedUnits.filter((unit) => firstSet.has(unit));

  const checkChanges: WritingCheckChange[] = revisedFeedback.checks.map((revisedCheck) => {
    const prev = firstFeedback.checks.find((c) => c.id === revisedCheck.id);
    const prevPassed = prev?.passed ?? false;
    let status: WritingCheckChange["status"];
    if (!prevPassed && revisedCheck.passed) status = "fixed";
    else if (prevPassed && !revisedCheck.passed) status = "regressed";
    else if (revisedCheck.passed) status = "still_passing";
    else status = "still_needs_work";

    return {
      id: revisedCheck.id,
      label: revisedCheck.label,
      status,
    };
  });

  const fixedCount = checkChanges.filter((c) => c.status === "fixed").length;
  const remainingCount = checkChanges.filter(
    (c) => c.status === "still_needs_work" || c.status === "regressed",
  ).length;

  const summary =
    fixedCount > 0
      ? `Fixed ${fixedCount} ${fixedCount === 1 ? "check" : "checks"}${remainingCount > 0 ? ` · ${remainingCount} remaining` : " · all checks passing"}.`
      : remainingCount === 0
        ? "All checks continue to pass."
        : `${remainingCount} ${remainingCount === 1 ? "check" : "checks"} still need attention.`;

  return {
    checkChanges,
    removedLines,
    addedLines,
    unchangedLines,
    summary,
  };
}
