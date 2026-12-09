"use client";

import React from "react";
import { ChevronRight, Layers } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { Badge } from "@/components/ui/shadcn/Badge";
import { ListRow } from "@/components/ui/ListRow";
import {
  getPickerStatusLabel,
  type PickerItem,
  type PickerStatus,
  type PickerTopicGroup,
} from "@/lib/drillGrouping";
import { plainTitle } from "@/lib/titleText";
import { statusTone } from "@/lib/statusTone";

/** Row details (hover card, "…" menu) the owner of the tree supplies per row. */
export type TreeRowDetails = {
  actionOpen?: boolean;
  preview?: React.ReactNode;
  action?: React.ReactNode;
};

export type TreeBranchKind = "topic" | "chapter" | "unit";
export type TreeScope = "drills" | "labs";

export const EMPTY_UNIT_LABEL = "No questions yet";

function statusDotClass(status: PickerStatus): string {
  switch (status) {
    case "Graded":
      return statusTone.correct.dot;
    case "In Progress":
      return "bg-accent";
    case "Needs Retry":
      return statusTone.wrong.dot;
    default:
      return statusTone.notTried.dot;
  }
}

export { statusDotClass };

/** `decorative`: a row with no real progress state (English skills) shows the dot with no status words. */
export function StatusDot({ status, decorative = false }: { status: PickerStatus; decorative?: boolean }) {
  const label = getPickerStatusLabel(status);
  if (decorative) {
    return (
      <span className="inline-flex items-center justify-center size-space-3_5 shrink-0" aria-hidden="true">
        <span className={`size-space-2 rounded-full ${statusDotClass(status)}`} />
      </span>
    );
  }
  return (
    <span className="inline-flex items-center justify-center size-space-3_5 shrink-0" title={label}>
      <span className={`size-space-2 rounded-full ${statusDotClass(status)}`} aria-hidden="true" />
      <span className="sr-only">{label}</span>
    </span>
  );
}

export function CountPill({ count, isSidebar = false }: { count: number; isSidebar?: boolean }) {
  return (
    <Badge
      variant="status"
      className={`text-2xs font-sans tabular-nums text-muted ${
        isSidebar ? "bg-transparent" : "bg-surface-hover"
      } px-space-1_5 py-space-0_5 rounded-full shrink-0`}
    >
      {count}
    </Badge>
  );
}

export function curriculumTitle(title: string, kind: string, ...codes: string[]) {
  const label = plainTitle(title);
  return label && !codes.includes(label) ? label : `Untitled ${kind}`;
}

const BRANCH_ROW_CLASS =
  "group w-full flex items-center gap-space-1_5 px-space-1_5 py-space-1_5 rounded-md text-left transition-colors focus:outline-none hover:bg-surface-hover/80 dark:hover:bg-surface-hover/60 focus-visible:bg-surface-hover dark:focus-visible:bg-surface-hover/80 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-indigo-500/70 dark:focus-visible:ring-indigo-400/70";

export interface CurriculumTreeGroupsProps {
  groups: readonly PickerTopicGroup[];
  scope?: TreeScope;
  /** Sidebar rows use ListRow; the legacy dropdown keeps its compact buttons. */
  isSidebar: boolean;
  selectedId: string;
  activeNodeId: string | null;
  isSearching: boolean;
  expandedTopics: ReadonlySet<string>;
  expandedChapters: ReadonlySet<string>;
  expandedUnits: ReadonlySet<string>;
  onToggleBranch: (kind: TreeBranchKind, code: string, scope: TreeScope, nodeId: string) => void;
  onPickLeaf: (itemId: string, nodeId: string) => void;
  registerNodeRef: (nodeId: string, el: HTMLElement | null, isCurrent: boolean) => void;
  getRowDetails: (nodeId: string, code: string, title: string, canManage: boolean) => TreeRowDetails;
}

/**
 * Topic -> Chapter -> Unit -> Leaf rows. One component for MTH, PRG and ENG, so every subject
 * gets the same look, keyboard roles and the same greyed "no questions yet" unit.
 */
export function CurriculumTreeGroups({
  groups,
  scope = "drills",
  isSidebar,
  selectedId,
  activeNodeId,
  isSearching,
  expandedTopics,
  expandedChapters,
  expandedUnits,
  onToggleBranch,
  onPickLeaf,
  registerNodeRef,
  getRowDetails,
}: CurriculumTreeGroupsProps) {
  const renderBranchRow = (
    kind: TreeBranchKind,
    code: string,
    title: string,
    expanded: boolean,
    count?: number,
    /** A skill branch (English: Unit -> skill -> Set) sits one level below a unit and toggles through the unit set. */
    skill = false
  ) => {
    const depth = kind === "topic" ? 1 : kind === "chapter" ? 2 : skill ? 4 : 3;
    const nodeId = `${scope === "labs" ? "lab:" : ""}${skill ? "skill" : kind}:${code}`;
    const label = curriculumTitle(title, kind, code);
    const rowProps = {
      role: "treeitem",
      "aria-level": depth,
      "aria-expanded": expanded,
      "aria-selected": false,
      onClick: () => onToggleBranch(kind, code, scope, nodeId),
      ref: (el: HTMLElement | null) => registerNodeRef(nodeId, el, false),
    };
    const leading = (
      <>
        <ChevronRight
          className={`size-space-3_5 shrink-0 text-foreground-faint transition-transform duration-color motion-reduce:transition-none dark:text-muted ${expanded ? "rotate-90" : ""}`}
          aria-hidden="true"
        />
        {kind === "topic" && (
          <Layers className="size-space-3_5 shrink-0 text-foreground-faint" aria-hidden="true" />
        )}
      </>
    );
    const trailing = count !== undefined && <CountPill count={count} isSidebar={isSidebar} />;

    if (isSidebar) {
      return (
        <ListRow
          {...rowProps}
          variant="tree"
          treeDepth={depth}
          className={kind === "topic" ? "text-foreground" : undefined}
          leading={leading}
          label={label}
          treeRow={{
            ...getRowDetails(nodeId, code, label, false),
            surfaceProps: { "data-sidebar-row": kind },
          }}
        />
      );
    }

    return (
      <div className="group flex items-center gap-space-0_5">
        <button {...rowProps} type="button" className={`${BRANCH_ROW_CLASS} flex-1`}>
          {leading}
          <span className={`text-xs font-normal truncate min-w-0 flex-1 ${kind === "topic" ? "text-foreground" : "text-foreground-control"}`}>
            {label}
          </span>
          {trailing}
        </button>
      </div>
    );
  };

  /** A unit with no questions yet: greyed, not clickable, skipped by Tab and arrow keys. */
  const renderEmptyUnitRow = (unitCode: string, unitTitle: string, skill = false) => {
    const level = skill ? 4 : 3;
    const label = curriculumTitle(unitTitle, skill ? "skill" : "unit", unitCode);
    const nodeId = `${scope === "labs" ? "lab:" : ""}${skill ? "empty-skill" : "empty-unit"}:${unitCode}`;
    // Same dot slot as a clickable unit row, so a greyed unit lines up with its siblings.
    const leading = (
      <span className="inline-flex items-center justify-center size-space-3_5 shrink-0" aria-hidden="true">
        <span className={`size-space-2 rounded-full ${statusTone.notTried.dot}`} />
      </span>
    );
    const hint = <span className="sr-only">{`, ${EMPTY_UNIT_LABEL}`}</span>;

    if (isSidebar) {
      return (
        <ListRow
          key={nodeId}
          role="treeitem"
          aria-level={level}
          aria-selected={false}
          aria-disabled="true"
          disabled
          tabIndex={-1}
          variant="tree"
          treeDepth={level}
          className="text-muted"
          leading={leading}
          label={label}
          trailing={hint}
          treeRow={{
            surfaceProps: {
              "data-sidebar-row": skill ? "empty-skill" : "empty-unit",
              [skill ? "data-empty-skill" : "data-empty-unit"]: unitCode,
              title: EMPTY_UNIT_LABEL,
              className: "hover:bg-transparent dark:hover:bg-transparent",
            },
          }}
        />
      );
    }

    return (
      <div
        key={nodeId}
        role="treeitem"
        aria-level={level}
        aria-selected={false}
        aria-disabled="true"
        {...{ [skill ? "data-empty-skill" : "data-empty-unit"]: unitCode }}
        title={EMPTY_UNIT_LABEL}
        className="flex items-center gap-space-1_5 px-space-1_5 py-space-1_5 opacity-disabled"
      >
        {leading}
        <span className="text-xs font-normal truncate min-w-0 flex-1 text-muted">{label}</span>
        {hint}
      </div>
    );
  };

  const renderLeafRow = (item: PickerItem, label: string, level: 1 | 3 | 4 | 5, nodeId: string) => {
    const isCurrent = item.id === selectedId;
    const isSearchTarget = isSearching && activeNodeId === nodeId;
    const title = curriculumTitle(item.title, item.kind, item.id, item.unitCode);
    const rowLabel = label === item.title ? title : plainTitle(label);
    const fullTitle = rowLabel === title ? title : `${title} · ${rowLabel}`;
    const rowProps = {
      role: "treeitem",
      "aria-level": level,
      "aria-selected": isCurrent,
      "aria-current": isCurrent ? ("true" as const) : undefined,
      onClick: () => onPickLeaf(item.id, nodeId),
      ref: (el: HTMLElement | null) => registerNodeRef(nodeId, el, isCurrent),
    };
    const leading = <StatusDot status={item.practiceStatus} decorative={item.subject === "ENG"} />;
    if (isSidebar) {
      return (
        <ListRow
          {...rowProps}
          key={nodeId}
          variant="tree"
          treeDepth={level}
          selected={isCurrent}
          leading={leading}
          label={rowLabel}
          treeRow={{
            ...getRowDetails(nodeId, item.id, fullTitle, item.kind === "drill"),
            highlighted: isSearchTarget,
            surfaceProps: {
              "data-sidebar-leaf": item.id,
              "data-sidebar-row": `leaf-${level}`,
            },
          }}
        />
      );
    }

    return (
      <div key={nodeId} className="group/leaf flex min-w-0 items-center gap-space-0_5">
        <button
          {...rowProps}
          type="button"
          className={`group flex w-full min-w-0 items-center gap-space-1_5 overflow-hidden rounded-md px-space-1_5 py-space-1_5 text-left transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent/70 ${
            isCurrent
              ? "bg-indigo-50 dark:bg-indigo-500/10 ring-1 ring-inset ring-indigo-500/50 dark:ring-accent/50"
              : isSearchTarget
                ? "bg-surface-hover dark:bg-surface-hover/80 ring-2 ring-inset ring-indigo-500/70 dark:ring-accent/70"
                : "hover:bg-surface-hover/80 dark:hover:bg-surface-hover/60 focus-visible:bg-surface-hover dark:focus-visible:bg-surface-hover/80"
          }`}
        >
          {leading}
          <span className={`text-xs truncate min-w-0 flex-1 text-foreground-control ${isCurrent ? "font-medium" : "font-normal"}`}>
            {rowLabel}
          </span>
        </button>
      </div>
    );
  };

  const groupClass = `${isSidebar ? "w-full " : "ml-space-3 "}space-y-space-0_5 py-space-0_5`;
  const nodeClass = `flex flex-col ${isSidebar ? "w-full" : "group"}`;

  return (
    <>
      {groups.map((topic) => {
        const isTopicExpanded = expandedTopics.has(topic.topicCode);
        return (
          <div key={topic.topicCode} className={nodeClass}>
            {renderBranchRow("topic", topic.topicCode, topic.topicTitle, isTopicExpanded)}

            <Reveal show={isTopicExpanded}>
              <div role="group" className={groupClass}>
                {topic.chapters.map((chapter) => {
                  const isChapterExpanded = expandedChapters.has(chapter.chapterCode);
                  return (
                    <div key={chapter.chapterCode} className={nodeClass}>
                      {renderBranchRow("chapter", chapter.chapterCode, chapter.chapterTitle, isChapterExpanded, chapter.itemCount)}

                      <Reveal show={isChapterExpanded}>
                        <div role="group" className={groupClass}>
                          {chapter.entries.map((entry) => {
                            if (entry.kind === "single") {
                              return renderLeafRow(entry.item, entry.item.title, 3, `leaf:${entry.item.id}`);
                            }

                            if (entry.empty) {
                              return renderEmptyUnitRow(entry.unitCode, entry.unitTitle);
                            }

                            if (entry.inlineInChapter) {
                              return entry.items.map((setEntry) =>
                                renderLeafRow(setEntry.item, setEntry.setLabel, 3, `leaf:${setEntry.item.id}`)
                              );
                            }

                            const isUnitExpanded = expandedUnits.has(entry.unitCode);
                            return (
                              <div key={entry.key} className={nodeClass}>
                                {renderBranchRow("unit", entry.unitCode, entry.unitTitle, isUnitExpanded, entry.items.length)}

                                <Reveal show={isUnitExpanded}>
                                  <div role="group" className={groupClass}>
                                    {entry.items.map((setEntry) => {
                                      if (setEntry.disabled) return renderEmptyUnitRow(setEntry.item.id, setEntry.setLabel, true);
                                      if (setEntry.children?.length && setEntry.branchCode) {
                                        const isSkillExpanded = expandedUnits.has(setEntry.branchCode);
                                        return (
                                          <div key={setEntry.branchCode} className={nodeClass}>
                                            {renderBranchRow("unit", setEntry.branchCode, setEntry.setLabel, isSkillExpanded, setEntry.children.length, true)}
                                            <Reveal show={isSkillExpanded}>
                                              <div role="group" className={groupClass}>
                                                {setEntry.children.map((child) =>
                                                  renderLeafRow(child.item, child.setLabel, 5, `leaf:${child.item.id}`)
                                                )}
                                              </div>
                                            </Reveal>
                                          </div>
                                        );
                                      }
                                      return renderLeafRow(setEntry.item, setEntry.setLabel, 4, `leaf:${setEntry.item.id}`);
                                    })}
                                  </div>
                                </Reveal>
                              </div>
                            );
                          })}
                        </div>
                      </Reveal>
                    </div>
                  );
                })}
              </div>
            </Reveal>
          </div>
        );
      })}
    </>
  );
}
