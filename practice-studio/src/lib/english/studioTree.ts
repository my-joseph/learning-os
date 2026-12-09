import type { PickerChapterEntry, PickerChapterGroup, PickerItem, PickerTopicGroup } from "@/lib/drillGrouping";
import type { EnglishCatalog } from "./curriculum";
import type { UnitRow } from "./practiceTypes";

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

const practiceId = (unit: string) => `eng-practice:${unit}`;
const pageId = (unit: string) => `eng-page:${unit}`;
export const practiceHref = (unit: string) => `/english/practice?unit=${unit}`;

/** Which tree row (or pinned row) a URL belongs to. `unit` is the `?unit=` value of `/english/practice`. */
export function englishRowIdForPath(pathname: string, unit: string | null): string {
  if (pathname === "/english") return "eng:practice";
  if (pathname === "/english/words") return "eng:words";
  if (pathname === "/english/sentences") return "eng:sentences";
  if (pathname === "/english/practice") return unit && /^ENG-T\d{2}-C\d{2}-U\d{2}$/.test(unit) ? practiceId(unit) : "eng:practice";
  const page = /^\/english\/(ENG-T\d{2}-C\d{2}-U\d{2})$/.exec(pathname);
  return page ? pageId(page[1]) : "";
}

const codeParts = (unit: string) => {
  const m = /^(ENG-T\d{2})-(C\d{2})-U\d{2}$/.exec(unit);
  return m ? { topic: m[1], chapter: `${m[1]}-${m[2]}` } : null;
};

/**
 * Turn the unit list (units with questions, from `GET /api/english/practice`) and the catalog into
 * the same Topic -> Chapter -> Unit groups Math and Programming use. Units with no questions and no page are `empty`.
 * Zero-leak: only codes, titles and links go in.
 */
export function buildEnglishTree(catalog: EnglishCatalog | null, units: readonly Pick<UnitRow, "unitCode">[], currentId = ""): EnglishTree {
  const hrefById = new Map<string, string>();
  const withQuestions = new Set(units.map((row) => row.unitCode));
  const pages = new Set(catalog?.pages ?? []);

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
  // A unit that has questions or a page is always shown, even when the catalog does not list it.
  for (const unit of Array.from(withQuestions).concat(Array.from(pages))) ensure(unit);

  const leaf = (topic: TopicInfo, chapter: ChapterInfo, unit: UnitInfo, id: string, title: string, setLabel: string): PickerItem => ({
    kind: "drill", subject: "ENG", id, title, setLabel, unitCode: unit.code, chapterCode: chapter.code,
    chapterTitle: chapter.title, topicCode: topic.code, topicTitle: topic.title, practiceStatus: "Ready",
    score: 0, maxScore: 0, countLabel: "", createdAt: "", answeredCount: 0, hasNotes: false,
  });

  const groups: PickerTopicGroup[] = Array.from(topics.values()).sort((a, b) => a.code.localeCompare(b.code)).map((topic) => {
    const chapterGroups: PickerChapterGroup[] = Array.from(topic.chapters.values()).sort((a, b) => a.code.localeCompare(b.code)).map((chapter) => {
      const entries: PickerChapterEntry[] = Array.from(chapter.units.values()).sort((a, b) => a.code.localeCompare(b.code)).map((unit) => {
        const rows: Array<{ item: PickerItem; setLabel: string }> = [];
        if (withQuestions.has(unit.code)) {
          const id = practiceId(unit.code);
          hrefById.set(id, practiceHref(unit.code));
          rows.push({ item: leaf(topic, chapter, unit, id, unit.title, "Practice"), setLabel: "Practice" });
        }
        if (pages.has(unit.code)) {
          const id = pageId(unit.code);
          hrefById.set(id, `/english/${unit.code}`);
          rows.push({ item: leaf(topic, chapter, unit, id, unit.title, unit.title), setLabel: unit.title });
        }
        const items = rows.map((row) => ({ item: row.item, setLabel: row.setLabel, setNumber: null }));
        const containsCurrent = rows.some((row) => row.item.id === currentId);
        if (items.length === 0) {
          return { kind: "unit-group", key: unit.code, unitCode: unit.code, unitTitle: unit.title, inlineInChapter: false, containsCurrent: false, items: [], empty: true };
        }
        // One row: the unit itself is the clickable row. Two rows (practice and a page): a unit with children.
        if (items.length === 1) items[0].setLabel = unit.title;
        return { kind: "unit-group", key: unit.code, unitCode: unit.code, unitTitle: unit.title, inlineInChapter: items.length === 1, containsCurrent, items };
      });
      const count = entries.reduce((n, entry) => n + (entry.kind === "unit-group" ? entry.items.length : 1), 0);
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
