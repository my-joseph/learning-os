import type { UnitRow } from "./practiceTypes";

/** The skills a learner can open in the tree. Listening has no items yet, so it is shown greyed and never opens. */
export type PracticeSkill = "reading" | "writing" | "listening" | "mixed";
/** What `/english/practice?channel=` accepts. Anything else is ignored. */
export type PracticeChannelParam = "reading" | "writing" | "mixed";

export const UNIT_CODE = /^ENG-T\d{2}-C\d{2}-U\d{2}$/;
export const CHANNEL_PARAMS: readonly PracticeChannelParam[] = ["reading", "writing", "mixed"];
/** Tree order of the skill rows under a unit. */
export const SKILL_ORDER: readonly PracticeSkill[] = ["reading", "writing", "listening", "mixed"];
export const SKILL_LABEL: Record<PracticeSkill, string> = { reading: "Reading", writing: "Writing", listening: "Listening", mixed: "Mixed" };

export const isChannelParam = (value: unknown): value is PracticeChannelParam =>
  typeof value === "string" && (CHANNEL_PARAMS as readonly string[]).includes(value);

/** Allowlist both query values: a bad unit drops both, a bad channel is dropped on its own. */
export function parsePracticeParams(unit: unknown, channel: unknown): { unit?: string; channel?: PracticeChannelParam } {
  if (typeof unit !== "string" || !UNIT_CODE.test(unit)) return {};
  return isChannelParam(channel) ? { unit, channel } : { unit };
}

export const practiceHref = (unit: string, channel: PracticeChannelParam) => `/english/practice?unit=${unit}&channel=${channel}`;

/** Whether the unit has items for this skill. Mixed needs both Reading and Writing (the engine's combined flag too). */
export function skillEnabled(row: Pick<UnitRow, "selectableChannels" | "combinedReadingWriting"> | undefined, skill: PracticeSkill): boolean {
  if (!row) return false;
  if (skill === "listening") return false;
  if (skill === "mixed") return row.combinedReadingWriting && row.selectableChannels.includes("reading") && row.selectableChannels.includes("writing");
  return row.selectableChannels.includes(skill);
}

/** The first open skill of a unit, in tree order. */
export function firstSkillOfUnit(row: UnitRow | undefined): PracticeChannelParam | null {
  return CHANNEL_PARAMS.find((skill) => skillEnabled(row, skill)) ?? null;
}

/** The first unit (in unit-code order) that has a skill with items. */
export function firstPracticeTarget(units: readonly UnitRow[]): { unit: string; channel: PracticeChannelParam } | null {
  for (const row of [...units].sort((a, b) => a.unitCode.localeCompare(b.unitCode))) {
    const channel = firstSkillOfUnit(row);
    if (channel) return { unit: row.unitCode, channel };
  }
  return null;
}

const LAST_KEY = "practice-studio:english-last-practice";

/** The last unit + skill the learner practised, only ever a known unit code and channel. */
export function readLastPractice(): { unit: string; channel: PracticeChannelParam } | null {
  try {
    const [unit, channel] = (window.localStorage.getItem(LAST_KEY) ?? "").split("|");
    const parsed = parsePracticeParams(unit, channel);
    return parsed.unit && parsed.channel ? { unit: parsed.unit, channel: parsed.channel } : null;
  } catch {
    return null;
  }
}

export function saveLastPractice(unit: string, channel: PracticeChannelParam): void {
  if (!UNIT_CODE.test(unit) || !isChannelParam(channel)) return;
  try {
    window.localStorage.setItem(LAST_KEY, `${unit}|${channel}`);
  } catch {
    // ignore localStorage failures
  }
}

/** Where `/english/practice` with no usable target should go: the last practised one if it still has items, else the first open one. */
export function resolvePracticeTarget(
  units: readonly UnitRow[],
  want: { unit?: string; channel?: PracticeChannelParam },
  last: { unit: string; channel: PracticeChannelParam } | null,
): { unit: string; channel: PracticeChannelParam } | null {
  const byCode = new Map(units.map((row) => [row.unitCode, row] as const));
  if (want.unit) {
    const channel = want.channel ?? firstSkillOfUnit(byCode.get(want.unit));
    if (channel && skillEnabled(byCode.get(want.unit), channel)) return { unit: want.unit, channel };
  }
  if (last && skillEnabled(byCode.get(last.unit), last.channel)) return last;
  return firstPracticeTarget(units);
}
