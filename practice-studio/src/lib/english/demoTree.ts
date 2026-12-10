"use client";

/**
 * DEMO ONLY ("DEMO: tree test children, drop before merge"): test Set leaves under each skill and one sample
 * "Word drills" group, so the learner can try the planned tree shape on existing content. Off unless the server
 * flag ENGLISH_TREE_DEMO=1 is set. The sample word is never in the repo: the server reads it from a gitignored
 * local file. Every demo leaf opens an existing unit + skill session and writes nothing of its own.
 */
import { useEffect, useState } from "react";
import type { PickerChapterEntry, PickerItem, PickerSetEntry } from "@/lib/drillGrouping";
import type { EnglishTree } from "./studioTree";
import { practiceHref } from "./practiceTarget";
import type { PracticeChannelParam } from "./practiceTarget";

export interface DemoConfig { enabled: boolean; word?: string }

const SETS = [1, 2, 3];
const WORD_SKILLS: Array<{ skill: PracticeChannelParam; label: string }> = [
  { skill: "reading", label: "Reading" }, { skill: "writing", label: "Writing" }, { skill: "mixed", label: "Mixed" },
];

export function useDemoConfig(): DemoConfig | null {
  const [demo, setDemo] = useState<DemoConfig | null>(null);
  useEffect(() => {
    let active = true;
    fetch("/api/english/demo-tree", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((body) => { if (active && body && body.enabled === true) setDemo({ enabled: true, word: typeof body.word === "string" ? body.word : undefined }); })
      .catch(() => {});
    return () => { active = false; };
  }, []);
  return demo;
}

const leaf = (base: PickerItem, id: string, title: string): PickerItem => ({ ...base, id, title });

/** Returns a copy of the tree with demo Set leaves under every enabled skill, plus the demo Word drills group. */
export function applyDemoTree(tree: EnglishTree, demo: DemoConfig | null): EnglishTree {
  if (!demo?.enabled) return tree;
  const hrefById = new Map(tree.hrefById);
  let firstTarget: { unit: string; base: PickerItem } | null = null;
  const groups = tree.groups.map((topic) => ({
    ...topic,
    chapters: topic.chapters.map((chapter) => ({
      ...chapter,
      entries: chapter.entries.map((entry): PickerChapterEntry => {
        if (entry.kind !== "unit-group" || entry.empty) return entry;
        return {
          ...entry,
          items: entry.items.map((skill): PickerSetEntry => {
            const href = hrefById.get(skill.item.id);
            if (skill.disabled || !href) return skill;
            if (!firstTarget) firstTarget = { unit: entry.unitCode, base: skill.item };
            const children = SETS.map((n): PickerSetEntry => {
              const id = `eng-set:${entry.unitCode}:${skill.setLabel}:${n}`;
              hrefById.set(id, href);
              return { item: leaf(skill.item, id, `Set ${n}`), setLabel: `Set ${n}`, setNumber: n };
            });
            return { ...skill, branchCode: skill.item.id, children };
          }),
        };
      }),
    })),
  }));
  const target = firstTarget as { unit: string; base: PickerItem } | null;
  if (target && demo.word) {
    const chapterCode = "ENG-WORDS-C01";
    const entries: PickerChapterEntry[] = WORD_SKILLS.map(({ skill, label }) => {
      const key = `${chapterCode}-${skill}`;
      return {
        kind: "unit-group", key, unitCode: key, unitTitle: label, inlineInChapter: false, containsCurrent: false,
        items: SETS.map((n): PickerSetEntry => {
          const id = `eng-wordset:${skill}:${n}`;
          hrefById.set(id, practiceHref(target.unit, skill));
          return { item: leaf(target.base, id, label), setLabel: `Set ${n}`, setNumber: n };
        }),
      };
    });
    groups.push({
      topicCode: "ENG-WORDS", topicTitle: "Word drills", itemCount: entries.length * SETS.length, containsCurrent: false,
      chapters: [{ chapterCode, chapterTitle: demo.word, itemCount: entries.length * SETS.length, containsCurrent: false, entries }],
    });
  }
  return { groups, hrefById };
}
