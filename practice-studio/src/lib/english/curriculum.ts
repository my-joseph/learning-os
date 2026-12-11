/** The English Topic -> Chapter -> Unit list, taken from the curriculum titles in `id_map.json` (no ids, no Notion data). */
export interface EnglishCatalogUnit { code: string; title: string }
export interface EnglishCatalogChapter { code: string; title: string; units: EnglishCatalogUnit[] }
export interface EnglishCatalogTopic { code: string; title: string; chapters: EnglishCatalogChapter[] }
export interface EnglishCatalog {
  topics: EnglishCatalogTopic[];
  /** Unit codes that have their own page at `/english/<unit>` (for example "Write a profile"). */
  pages: string[];
}

const TOPIC = /^ENG-T\d{2}$/;
const CHAPTER = /^(ENG-T\d{2})-C\d{2}$/;
const UNIT = /^(ENG-T\d{2}-C\d{2})-U\d{2}$/;

/** Build the catalog from code -> title pairs. A unit is listed only when its chapter and topic titles exist: nothing is invented. */
export function buildEnglishCatalog(titles: ReadonlyMap<string, string>, pages: readonly string[] = []): EnglishCatalog {
  const byCode = (a: { code: string }, b: { code: string }) => a.code.localeCompare(b.code);
  const topics = new Map<string, EnglishCatalogTopic>();
  for (const [code, title] of Array.from(titles)) if (TOPIC.test(code)) topics.set(code, { code, title, chapters: [] });
  const chapters = new Map<string, EnglishCatalogChapter>();
  for (const [code, title] of Array.from(titles)) {
    const match = CHAPTER.exec(code);
    const topic = match && topics.get(match[1]);
    if (!topic) continue;
    const chapter = { code, title, units: [] };
    chapters.set(code, chapter);
    topic.chapters.push(chapter);
  }
  for (const [code, title] of Array.from(titles)) {
    const match = UNIT.exec(code);
    chapters.get(match?.[1] ?? "")?.units.push({ code, title });
  }
  const sorted = Array.from(topics.values()).sort(byCode);
  for (const topic of sorted) {
    topic.chapters.sort(byCode);
    for (const chapter of topic.chapters) chapter.units.sort(byCode);
  }
  return { topics: sorted, pages: [...pages].sort() };
}
