import { Code2, GraduationCap, Sigma, type LucideIcon } from "lucide-react";
import { drillHref, isLabId, resolveWorkspaceDrill, type Workspace } from "@/lib/routes";

/** A Studio subject. Drill subjects use the drill `Workspace` ids; others (English) have their own id. */
export type SubjectId = Workspace | "english";

/** Where each subject's picker row should go. Drill subjects resolve to the learner's last drill (or null when none). */
export interface SubjectHrefContext {
  mathHref: string | null;
  codeHref: string | null;
}

export interface SubjectDefinition {
  id: string;
  label: string;
  /** One short grey line shown under the label in the picker. */
  description: string;
  icon: LucideIcon;
  /** Destination for this subject, or null when it has nothing to open yet (the row is shown but disabled). */
  resolveHref: (ctx: SubjectHrefContext) => string | null;
}

/**
 * The single list of Studio subjects. Adding a subject is ONE entry here: the sidebar picker,
 * the English-area bar and every test read this list. Order is the order shown in the picker.
 */
export const SUBJECTS: readonly SubjectDefinition[] = [
  {
    id: "math",
    label: "Math",
    description: "Drills, review and mastery",
    icon: Sigma,
    resolveHref: (ctx) => ctx.mathHref,
  },
  {
    id: "code",
    label: "Programming",
    description: "Coding drills and project labs",
    icon: Code2,
    resolveHref: (ctx) => ctx.codeHref,
  },
  {
    id: "english",
    label: "English",
    description: "Lessons and My words",
    icon: GraduationCap,
    resolveHref: () => "/english",
  },
];

export interface SubjectOption {
  id: string;
  label: string;
  description: string;
  icon: LucideIcon;
  href: string | null;
  current: boolean;
}

/** Resolve a subject list into picker rows for the current subject. Pure, so it is easy to test. */
export function buildSubjectOptions(
  subjects: readonly SubjectDefinition[],
  ctx: SubjectHrefContext,
  currentId: string
): SubjectOption[] {
  return subjects.map((subject) => ({
    id: subject.id,
    label: subject.label,
    description: subject.description,
    icon: subject.icon,
    href: subject.resolveHref(ctx),
    current: subject.id === currentId,
  }));
}

/** Next focus index for arrow / Home / End keys in the picker list (wraps around); null for other keys. */
export function nextSubjectIndex(key: string, current: number, count: number): number | null {
  if (count <= 0) return null;
  if (key === "ArrowDown") return (current + 1 + count) % count;
  if (key === "ArrowUp") return (current - 1 + count) % count;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  return null;
}

/**
 * Hrefs for the drill subjects from the catalogue and the learner's last drill per subject
 * (same rule the Studio sidebar uses: last drill if it still exists, otherwise the first one).
 * Used where no drill is open, such as the English pages.
 */
export function resolveDrillSubjectHrefs(
  drills: readonly { drillId: string; subject?: "MATH" | "PRG" }[],
  labs: readonly { id: string }[],
  lastMathId: string | null,
  lastCodeId: string | null
): SubjectHrefContext {
  const mathId = resolveWorkspaceDrill(drills, "math", lastMathId);
  const codeId =
    lastCodeId && isLabId(lastCodeId) && labs.some((lab) => lab.id === lastCodeId)
      ? lastCodeId
      : resolveWorkspaceDrill(drills, "code", lastCodeId) ?? labs[0]?.id ?? null;
  return {
    mathHref: mathId ? drillHref(mathId) : null,
    codeHref: codeId ? drillHref(codeId) : null,
  };
}
