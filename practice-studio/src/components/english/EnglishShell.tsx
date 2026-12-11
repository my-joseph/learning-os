"use client";

import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { BookOpen, Library, PenLine } from "lucide-react";
import {
  buildVisibleTreeRows,
  resolveTreeKeyAction,
  type TreeNavKey,
} from "@/lib/drillGrouping";
import { buildEnglishSearchEntries, buildEnglishTree, ENGLISH_PINNED, englishRowIdForPath } from "@/lib/english/studioTree";
import { isEnglishHref, saveLastEnglishHref } from "@/lib/english/lastOpened";
import { SKILL_LABEL, parsePracticeParams, saveLastPractice } from "@/lib/english/practiceTarget";
import { plainTitle } from "@/lib/titleText";
import { useEnglishTreeData } from "@/hooks/useEnglishTree";
import { useSubjectHrefs } from "@/hooks/useSubjectHrefs";
import { useTheme } from "@/hooks/useTheme";
import { ListRow } from "@/components/ui/ListRow";
import { cn } from "@/lib/cn";
import { TooltipProvider } from "@/components/ui/shadcn/Tooltip";
import { Drawer, DrawerContent, DrawerDescription, DrawerTitle } from "@/components/ui/shadcn/Drawer";
import { CurriculumTreeGroups, type TreeBranchKind } from "@/components/shell/CurriculumTree";
import { StudioHeaderFrame, StudioRightPanelToggle, StudioSidebarOpeners } from "@/components/shell/StudioHeader";
import { StudioRightPanelFrame, useShellPanels } from "@/components/shell/StudioPanels";
import { StudioSidebarFrame } from "@/components/shell/StudioSidebar";
import { StudioSearchPalette, StudioSearchTrigger, useStudioSearchShortcut } from "@/components/shell/StudioSearchPalette";
import type { SearchType } from "@/lib/studioSearch";
import type { EnglishTree } from "@/lib/english/studioTree";
import type { EnglishTreeData } from "@/hooks/useEnglishTree";
import { NewWordIconButton } from "./NewWordDialog";
import { EnglishReviewPanel } from "./ReviewPanel";
import { ReviewGateProvider } from "./ReviewGate";

const PINNED_ICONS = { "eng:practice": BookOpen, "eng:words": Library, "eng:sentences": PenLine } as const;
const RIGHT_PANEL_LABEL = "Side panel";
const ENGLISH_SEARCH_TYPES: readonly { value: SearchType; label: string }[] = [
  { value: "all", label: "All" },
  { value: "drill", label: "Practice" },
  { value: "unit", label: "Units" },
];

/** Sidebar body: pinned rows, then the Topic -> Chapter -> Unit tree (the same shared tree Math and Programming use). */
function EnglishSidebarBody({ currentRowId, onNavigate, data, tree, searchShortcut, onOpenSearch }: {
  currentRowId: string; onNavigate: () => void; data: EnglishTreeData; tree: EnglishTree; searchShortcut: string; onOpenSearch: () => void;
}) {
  const router = useRouter();
  const [expandedTopics, setExpandedTopics] = useState<Set<string>>(new Set());
  const [expandedChapters, setExpandedChapters] = useState<Set<string>>(new Set());
  const [expandedUnits, setExpandedUnits] = useState<Set<string>>(new Set());
  const [activeNodeId, setActiveNodeId] = useState<string | null>(null);
  const nodeRefs = useRef(new Map<string, HTMLElement>());

  // Open the branches that hold the current page; with none current, open every topic and the chapters that have questions.
  const openKey = `${tree.groups.length}|${currentRowId}`;
  useEffect(() => {
    const topics = new Set<string>();
    const chapters = new Set<string>();
    const unitsOpen = new Set<string>();
    for (const topic of tree.groups) {
      topics.add(topic.topicCode);
      for (const chapter of topic.chapters) {
        const hasContent = chapter.entries.some((entry) => entry.kind === "single" || !entry.empty);
        if (chapter.containsCurrent || (!currentRowId.startsWith("eng-") && hasContent)) chapters.add(chapter.chapterCode);
        for (const entry of chapter.entries) {
          if (entry.kind === "unit-group" && !entry.empty && !entry.inlineInChapter) {
            unitsOpen.add(entry.unitCode);
            // A skill that holds Set rows opens when the current page is one of its Sets.
            for (const skill of entry.items) {
              if (skill.branchCode && skill.children?.some((child) => child.item.id === currentRowId)) unitsOpen.add(skill.branchCode);
            }
          }
        }
      }
    }
    setExpandedTopics(topics);
    setExpandedChapters(chapters);
    setExpandedUnits(unitsOpen);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openKey]);

  const rows = useMemo(
    () => buildVisibleTreeRows({ topicGroups: tree.groups, currentId: currentRowId, expandedTopics, expandedChapters, expandedUnits }),
    [tree.groups, currentRowId, expandedTopics, expandedChapters, expandedUnits]
  );

  const toggle = (kind: TreeBranchKind, code: string, mode: "toggle" | "expand" | "collapse" = "toggle") => {
    const update = (prev: Set<string>) => {
      const next = new Set(prev);
      const has = next.has(code);
      if (mode === "expand" || (mode === "toggle" && !has)) next.add(code);
      else next.delete(code);
      return next;
    };
    (kind === "topic" ? setExpandedTopics : kind === "chapter" ? setExpandedChapters : setExpandedUnits)(update);
  };

  const open = (itemId: string) => {
    const href = tree.hrefById.get(itemId);
    if (!href) return;
    onNavigate();
    router.push(href);
  };

  const focusNode = (nodeId: string) => {
    setActiveNodeId(nodeId);
    const el = nodeRefs.current.get(nodeId);
    el?.focus();
    el?.scrollIntoView?.({ block: "nearest" });
  };

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.target instanceof HTMLElement && event.target.getAttribute("role") !== "treeitem") return;
    if (!["ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft", "Enter"].includes(event.key)) return;
    const action = resolveTreeKeyAction(rows, activeNodeId, event.key as TreeNavKey);
    if (action.type === "none") return;
    event.preventDefault();
    if (action.type === "focus") focusNode(action.nodeId);
    else if (action.type === "select") open(action.itemId);
    else toggle(action.nodeKind, action.code, action.type);
  };

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="shrink-0 pl-space-2_5 pr-space-3_5 pt-space-2_5">
        <StudioSearchTrigger shortcut={searchShortcut} onClick={onOpenSearch} />
      </div>
      <nav aria-label="English sections" className="shrink-0 space-y-space-0_5 px-space-2_5 pt-space-1">
        {ENGLISH_PINNED.map((row) => {
          const Icon = PINNED_ICONS[row.id as keyof typeof PINNED_ICONS];
          const current = currentRowId === row.id;
          return (
            <ListRow
              key={row.id}
              asChild
              variant="tree"
              treeDepth={1}
              selected={current}
              leading={<Icon className="size-space-3_5 shrink-0 text-foreground-faint" aria-hidden="true" />}
              label={row.label}
              className={cn("min-h-touch lg:min-h-control-sm", current && "bg-surface-selected/70 dark:bg-surface-selected/60")}
            >
              <Link href={row.href} aria-current={current ? "page" : undefined} data-sidebar-pinned={row.id} onClick={onNavigate} />
            </ListRow>
          );
        })}
      </nav>
      <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-space-2_5 pb-space-3 pt-space-2_5">
        {data.status === "loading" && <p role="status" className="px-space-1_5 text-sm text-muted">Loading…</p>}
        {data.status === "error" && <p role="alert" className="px-space-1_5 text-sm text-muted">Could not load the units. Reload to try again.</p>}
        {data.status === "ready" && (
          <div role="tree" aria-label="English curriculum" data-sidebar-tree onKeyDown={onKeyDown} className="space-y-space-0_5 py-space-0_5">
            <CurriculumTreeGroups
              groups={tree.groups}
              isSidebar
              selectedId={currentRowId}
              activeNodeId={activeNodeId}
              isSearching={false}
              expandedTopics={expandedTopics}
              expandedChapters={expandedChapters}
              expandedUnits={expandedUnits}
              onToggleBranch={(kind, code, _scope, nodeId) => { setActiveNodeId(nodeId); toggle(kind, code); }}
              onPickLeaf={(itemId, nodeId) => { setActiveNodeId(nodeId); open(itemId); }}
              registerNodeRef={(nodeId, el) => { if (el) nodeRefs.current.set(nodeId, el); else nodeRefs.current.delete(nodeId); }}
              getRowDetails={() => ({})}
            />
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * The English side of Practice Studio: the same 3-pane shell as Math (sidebar with subject picker and tree,
 * header with theme toggle, centre, collapsible right panel), wrapped around the English pages.
 */
export function EnglishShell({ children }: { children: React.ReactNode }) {
  return <ReviewGateProvider><EnglishShellFrame>{children}</EnglishShellFrame></ReviewGateProvider>;
}

function EnglishShellFrame({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() ?? "/english";
  const params = useSearchParams();
  const { theme, handleToggleTheme } = useTheme();
  const hrefs = useSubjectHrefs();
  const panels = useShellPanels();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [reviewDrawerOpen, setReviewDrawerOpen] = useState(false);
  // Wide screens show the right column; narrow ones show the same panel in a drawer, so the toggle follows whichever is in use.
  const [wide, setWide] = useState(true);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia("(min-width: 1024px)");
    const sync = () => setWide(query.matches);
    sync();
    query.addEventListener?.("change", sync);
    return () => query.removeEventListener?.("change", sync);
  }, []);
  const reviewDescId = useId();
  const drawerDescId = useId();
  const target = parsePracticeParams(params?.get("unit"), params?.get("channel"));
  const currentRowId = englishRowIdForPath(pathname, target.unit ?? null, target.channel ?? null) || "";
  const here = useMemo(() => {
    if (pathname !== "/english/practice" || !target.unit) return pathname;
    return target.channel ? `${pathname}?unit=${target.unit}&channel=${target.channel}` : `${pathname}?unit=${target.unit}`;
  }, [pathname, target.unit, target.channel]);

  // Remember the last English page so `/english` can reopen it.
  useEffect(() => { if (isEnglishHref(here)) saveLastEnglishHref(here); }, [here]);
  // Remember the last unit + skill practised, so the pinned Practice row can reopen it.
  useEffect(() => {
    if (pathname === "/english/practice" && target.unit && target.channel) saveLastPractice(target.unit, target.channel);
  }, [pathname, target.unit, target.channel]);
  useEffect(() => { setDrawerOpen(false); setReviewDrawerOpen(false); }, [pathname]);
  const closeDrawer = useCallback(() => setDrawerOpen(false), []);
  const router = useRouter();
  const data = useEnglishTreeData();
  const tree = useMemo(() => buildEnglishTree(data.catalog, data.units, currentRowId), [data.catalog, data.units, currentRowId]);
  const searchEntries = useMemo(() => buildEnglishSearchEntries(tree), [tree]);
  const review = pathname === "/english/practice" ? params?.get("review") : null;
  const unitTitle = plainTitle(data.catalog?.topics
    .flatMap((topic) => topic.chapters)
    .flatMap((chapter) => chapter.units)
    .find((unit) => unit.code === (target.unit ?? pathname.slice("/english/".length)))?.title);
  const practiceTitle = target.channel ? [SKILL_LABEL[target.channel], unitTitle].filter(Boolean).join(" - ") : "Practice";
  const headerTitle = review === "reading" || review === "writing" ? `Review - ${SKILL_LABEL[review]}`
    : pathname === "/english/practice" ? practiceTitle
      : ENGLISH_PINNED.find((row) => row.href === pathname)?.label ?? (unitTitle || "English");
  // The same search as Math: the shared trigger in the sidebar, Cmd/Ctrl K, and the shared palette.
  const [searchOpen, setSearchOpen] = useState(false);
  const searchPrevFocus = useRef<HTMLElement | null>(null);
  const openSearch = useCallback(() => {
    if (searchOpen) return;
    searchPrevFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setDrawerOpen(false);
    setSearchOpen(true);
  }, [searchOpen]);
  const searchShortcut = useStudioSearchShortcut(openSearch);

  return (
    <TooltipProvider>
      <div className="min-h-screen lg:h-screen lg:overflow-hidden flex bg-white dark:bg-zinc-900 text-zinc-900 dark:text-zinc-100 transition-colors">
        <StudioSidebarFrame
          isOpen={panels.isSidebarOpen}
          onToggle={() => panels.setSidebarOpen((prev) => !prev)}
          current="english"
          mathHref={hrefs.mathHref}
          codeHref={hrefs.codeHref}
        >
          <EnglishSidebarBody currentRowId={currentRowId} onNavigate={closeDrawer} data={data} tree={tree} searchShortcut={searchShortcut} onOpenSearch={openSearch} />
        </StudioSidebarFrame>

        <div className="flex-1 min-w-0 flex flex-col lg:h-full lg:overflow-hidden">
          <StudioHeaderFrame
            theme={theme}
            onToggleTheme={handleToggleTheme}
            leading={(
              <>
                <StudioSidebarOpeners
                  isSidebarOpen={panels.isSidebarOpen}
                  onOpenDesktopSidebar={() => panels.setSidebarOpen(true)}
                  onOpenSidebarDrawer={() => setDrawerOpen(true)}
                />
                <span className="truncate pl-space-0_5 text-xs text-foreground-control sm:text-sm" title={headerTitle}>{headerTitle}</span>
              </>
            )}
            beforeTheme={<NewWordIconButton />}
            afterPlayground={(
              <StudioRightPanelToggle
                label={RIGHT_PANEL_LABEL}
                isOpen={wide ? panels.isRightPanelOpen : reviewDrawerOpen}
                onClick={() => {
                  if (!wide) setReviewDrawerOpen((open) => !open);
                  else panels.toggleRightPanel();
                }}
              />
            )}
          />
          <div className="flex-1 min-h-0 flex">
            <div className="flex-1 min-w-0 flex flex-col bg-white dark:bg-zinc-900">
              <div className="flex-1 lg:overflow-y-auto px-4 sm:px-8 py-5 sm:py-6">
                <div className="mx-auto w-full max-w-[720px]">{children}</div>
              </div>
            </div>
            <StudioRightPanelFrame
              label={RIGHT_PANEL_LABEL}
              isOpen={panels.isRightPanelOpen}
              settledClosed={panels.rightSettledClosed}
              onSettledClosed={() => panels.setRightSettledClosed(true)}
            >
              <EnglishReviewPanel />
            </StudioRightPanelFrame>
          </div>
        </div>

        <Drawer open={drawerOpen} onOpenChange={setDrawerOpen}>
          <DrawerContent
            side="left"
            overlayClassName="lg:hidden"
            aria-modal="true"
            aria-label="Practice navigation"
            aria-describedby={drawerDescId}
            className="lg:hidden p-0 overflow-hidden bg-surface-panel flex flex-col"
          >
            <DrawerTitle className="sr-only">Practice navigation</DrawerTitle>
            <DrawerDescription id={drawerDescId} className="sr-only">Switch subject or browse English units.</DrawerDescription>
            <StudioSidebarFrame
              embedded
              current="english"
              mathHref={hrefs.mathHref}
              codeHref={hrefs.codeHref}
            >
              <EnglishSidebarBody currentRowId={currentRowId} onNavigate={closeDrawer} data={data} tree={tree} searchShortcut={searchShortcut} onOpenSearch={openSearch} />
            </StudioSidebarFrame>
          </DrawerContent>
        </Drawer>

        <Drawer open={reviewDrawerOpen} onOpenChange={setReviewDrawerOpen}>
          <DrawerContent
            overlayClassName="lg:hidden"
            aria-modal="true"
            aria-label="Due today and What I get wrong"
            aria-describedby={reviewDescId}
            className="lg:hidden overflow-x-hidden bg-white p-4 space-y-4 dark:bg-zinc-900"
          >
            <div className="min-w-0 border-b border-zinc-200 pb-2 pr-11 dark:border-zinc-800">
              <DrawerTitle className="truncate text-sm font-semibold text-zinc-900 dark:text-zinc-100">Due today &amp; What I get wrong</DrawerTitle>
              <DrawerDescription id={reviewDescId} className="sr-only">What is due for review and what you keep getting wrong in English.</DrawerDescription>
            </div>
            <EnglishReviewPanel embedded onNavigate={() => setReviewDrawerOpen(false)} />
          </DrawerContent>
        </Drawer>

        <StudioSearchPalette
          open={searchOpen}
          onClose={() => setSearchOpen(false)}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            const previous = searchPrevFocus.current;
            searchPrevFocus.current = null;
            if (previous?.isConnected) previous.focus();
          }}
          workspace="english"
          entries={searchEntries}
          dueIds={[]}
          loading={data.status === "loading"}
          loadError={data.status === "error"}
          dueLoading={false}
          dueError={false}
          typeOptions={ENGLISH_SEARCH_TYPES}
          placeholder="Search English units and practice"
          browse
          onNavigate={(href) => router.push(href)}
        />
      </div>
    </TooltipProvider>
  );
}
