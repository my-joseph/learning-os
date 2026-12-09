import type { PickerChapterEntry, PickerSetEntry, PickerChapterGroup, PickerItem, PickerTopicGroup } from "@/lib/drillGrouping";
import type { EnglishCatalog } from "./curriculum";
import type { UnitRow } from "./practiceTypes";
import {
  CHANNEL_PARAMS, SKILL_LABEL, SKILL_ORDER, UNIT_CODE, isChannelParam, practiceHref, skillEnabled,
  type PracticeChannelParam, type PracticeSkill,
} from "./practiceTarget";

export interface EnglishPinnedRow { id: string; label: string; href: string }

/** Rows pinned above the tree, in order. */
export const ENGLISH_PINNED: readonly EnglishPinnedRow[] = [
  { id: "eng:practice", label: "Practice", href: "/english/practice" },
  { id: "eng:words", label: "My words", href: "/english/words" },
  { id: "eng:sentences", label: "Sentence Builder", href: "/english/sentences" },
];

export interface EnglishTree {
  groups: PickerTopicGroup[];
  /** Tree row id -> where it opens. */
  hrefById: Map<string, string>;
}

/** Row id of a skill under a unit; also what the URL `?unit=&channel=` maps to. */
export const skillRowId = (unit: string, skill: PracticeSkill) => `eng-skill:${unit}:${skill}`;
export { practiceHref };

/** Row id of a unit's Stage B writing drill (its page at `/english/<unit>`), shown under that unit's Writing skill. */
export const drillRowId = (unit: string) => `eng-drill:${unit}`;
const drillHref = (unit: string) => `/english/${unit}`;

/** Which tree row (or pinned row) a URL belongs to. `unit` and `channel` are the `/english/practice` query values. */
export function englishRowIdForPath(pathname: string, unit: string | null, channel: string | null = null): string {
  if (pathname === "/english") return "eng:practice";
  if (pathname === "/english/words") return "eng:words";
  if (pathname === "/english/sentences") return "eng:sentences";
  const page = /^\/english\/(ENG-T\d{2}-C\d{2}-U\d{2})$/.exec(pathname);
  if (page) return drillRowId(page[1]);
  if (pathname === "/english/practice") {
    if (!unit || !UNIT_CODE.test(unit)) return "eng:practice";
    return isChannelParam(channel) ? skillRowId(unit, channel) : "eng:practice";
  }
  return "";
}

const codeParts = (unit: string) => {
  const m = /^(ENG-T\d{2})-(C\d{2})-U\d{2}$/.exec(unit);
  return m ? { topic: m[1], chapter: `${m[1]}-${m[2]}` } : null;
};

/**
 * Turn the unit list (units with questions, from `GET /api/english/practice`) and the catalog into
 * the same Topic -> Chapter -> Unit groups Math and Programming use, with the skills (Reading, Writing,
 * Listening, Mixed) as the rows under each unit. A unit with no questions is `empty`; a skill with no items is
 * greyed. Zero-leak: only codes, titles and links go in.
 */
export function buildEnglishTree(catalog: EnglishCatalog | null, units: readonly UnitRow[], currentId = ""): EnglishTree {
  const hrefById = new Map<string, string>();
  const drills = new Set(catalog?.pages ?? []);
  const hasDrill = (unit: string) => drills.has(unit);
  const rowByUnit = new Map(units.map((row) => [row.unitCode, row] as const));

  type UnitInfo = { code: string; title: string };
  type ChapterInfo = { code: string; title: string; units: Map<string, UnitInfo> };
  type TopicInfo = { code: string; title: string; chapters: Map<string, ChapterInfo> };
  const topics = new Map<string, TopicInfo>();
  const ensure = (unit: string, title?: string) => {
    const parts = codeParts(unit);
    if (!parts) return;
    const topic = topics.get(parts.topic) ?? { code: parts.topic, title: parts.topic, chapters: new Map() };
    topics.set(parts.topic, topic);
    const chapter = topic.chapters.get(parts.chapter) ?? { code: parts.chapter, title: parts.chapter, units: new Map() };
    topic.chapters.set(parts.chapter, chapter);
    if (!chapter.units.has(unit)) chapter.units.set(unit, { code: unit, title: title ?? unit });
  };
  for (const topic of catalog?.topics ?? []) {
    const info = topics.get(topic.code) ?? { code: topic.code, title: topic.title, chapters: new Map() };
    info.title = topic.title;
    topics.set(topic.code, info);
    for (const chapter of topic.chapters) {
      const c = info.chapters.get(chapter.code) ?? { code: chapter.code, title: chapter.title, units: new Map() };
      c.title = chapter.title;
      info.chapters.set(chapter.code, c);
      for (const unit of chapter.units) c.units.set(unit.code, { code: unit.code, title: unit.title });
    }
  }
  // A unit that has questions is always shown, even when the catalog does not list it.
  for (const unit of Array.from(rowByUnit.keys())) ensure(unit);
  for (const unit of Array.from(drills)) ensure(unit);

  const leaf = (topic: TopicInfo, chapter: ChapterInfo, unit: UnitInfo, id: string, title: string, setLabel: string): PickerItem => ({
    kind: "drill", subject: "ENG", id, title, setLabel, unitCode: unit.code, chapterCode: chapter.code,
    chapterTitle: chapter.title, topicCode: topic.code, topicTitle: topic.title, practiceStatus: "Ready",
    score: 0, maxScore: 0, countLabel: "", createdAt: "", answeredCount: 0, hasNotes: false,
  });

  const groups: PickerTopicGroup[] = Array.from(topics.values()).sort((a, b) => a.code.localeCompare(b.code)).map((topic) => {
    const chapterGroups: PickerChapterGroup[] = Array.from(topic.chapters.values()).sort((a, b) => a.code.localeCompare(b.code)).map((chapter) => {
      const entries: PickerChapterEntry[] = Array.from(chapter.units.values()).sort((a, b) => a.code.localeCompare(b.code)).map((unit) => {
        // A unit with a Stage B writing drill is listed even when the bank has no questions for it.
        const row = rowByUnit.get(unit.code) ?? (hasDrill(unit.code) ? { unitCode: unit.code, archetypes: [], selectableChannels: [], combinedReadingWriting: false, activeSessions: {} } as UnitRow : undefined);
        if (!row) {
          return { kind: "unit-group", key: unit.code, unitCode: unit.code, unitTitle: unit.title, inlineInChapter: false, containsCurrent: false, items: [], empty: true };
        }
        const items: PickerSetEntry[] = SKILL_ORDER.map((skill) => {
          const id = skillRowId(unit.code, skill);
          const enabled = skillEnabled(row, skill);
          if (enabled && (CHANNEL_PARAMS as readonly string[]).includes(skill)) hrefById.set(id, practiceHref(unit.code, skill as PracticeChannelParam));
          // A unit's Stage B writing drill (from the catalog `pages`, title from id_map) is a leaf under its Writing skill.
          // It makes Writing available even when the bank has no writing items. Mixed still needs both bank skills.
          if (skill === "writing" && hasDrill(unit.code)) {
            const drillId = drillRowId(unit.code);
            hrefById.set(drillId, drillHref(unit.code));
            const children: PickerSetEntry[] = [];
            if (enabled) children.push({ item: leaf(topic, chapter, unit, id, unit.title, "Practice"), setLabel: "Practice", setNumber: null });
            children.push({ item: leaf(topic, chapter, unit, drillId, unit.title, unit.title), setLabel: unit.title, setNumber: null });
            const branchId = `eng-skill-branch:${unit.code}:writing`;
            return { item: leaf(topic, chapter, unit, branchId, unit.title, SKILL_LABEL[skill]), setLabel: SKILL_LABEL[skill], setNumber: null, branchCode: branchId, children };
          }
          return { item: leaf(topic, chapter, unit, id, unit.title, SKILL_LABEL[skill]), setLabel: SKILL_LABEL[skill], setNumber: null, ...(enabled ? {} : { disabled: true }) };
        });
        const containsCurrent = items.some((entry) => !entry.disabled && (entry.item.id === currentId || entry.children?.some((child) => child.item.id === currentId)));
        return { kind: "unit-group", key: unit.code, unitCode: unit.code, unitTitle: unit.title, inlineInChapter: false, containsCurrent, items };
      });
      const count = entries.reduce((n, entry) => n + (entry.kind === "unit-group" ? entry.items.filter((item) => !item.disabled).length : 1), 0);
      return {
        chapterCode: chapter.code, chapterTitle: chapter.title, itemCount: count,
        containsCurrent: entries.some((entry) => entry.kind === "unit-group" && entry.containsCurrent), entries,
      };
    });
    return {
      topicCode: topic.code, topicTitle: topic.title,
      itemCount: chapterGroups.reduce((n, chapter) => n + chapter.itemCount, 0),
      containsCurrent: chapterGroups.some((chapter) => chapter.containsCurrent), chapters: chapterGroups,
    };
  });
  return { groups, hrefById };
}
