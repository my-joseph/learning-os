"use client";

import React, { useEffect, useRef, useState } from "react";
import { m } from "motion/react";
import { PanelLeft } from "lucide-react";
import { DrillDocument, DrillListItem } from "@/types/drill";
import type { LabListItem } from "@/lib/labModel";
import { Workspace } from "@/lib/routes";
import { settle } from "@/lib/motion";
import { cn } from "@/lib/cn";
import { IconButton } from "@/components/ui/shadcn/Button";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/shadcn/Tooltip";
import { SubjectPicker } from "@/components/workspace/SubjectPicker";
import { DrillSwitcher } from "./DrillSwitcher";
import { StudioSearchTrigger } from "./StudioSearchPalette";

const noop = () => {};

export interface StudioSidebarFrameProps {
  isOpen?: boolean;
  onToggle?: () => void;
  embedded?: boolean;
  /** Id of the current subject in the picker (`math`, `code` or `english`). */
  current: string;
  mathHref: string | null;
  codeHref: string | null;
  onSelectSubject?: (id: string) => void;
  /** Everything under the subject picker: search trigger and tree. */
  children: React.ReactNode;
}

/**
 * The sidebar chrome shared by every subject: collapse button, subject picker, the 287px
 * open/closed animation and the Ctrl/Cmd+B shortcut. The tree goes in `children`.
 */
export const StudioSidebarFrame: React.FC<StudioSidebarFrameProps> = ({
  isOpen = true,
  onToggle,
  embedded = false,
  current,
  mathHref,
  codeHref,
  onSelectSubject,
  children,
}) => {
  const [settledClosed, setSettledClosed] = useState(!isOpen);

  useEffect(() => {
    if (isOpen) {
      setSettledClosed(false);
    }
  }, [isOpen]);

  useEffect(() => {
    if (embedded || !onToggle) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (
        e.defaultPrevented ||
        !(e.metaKey || e.ctrlKey) ||
        e.altKey ||
        e.shiftKey ||
        e.key.toLowerCase() !== "b"
      ) {
        return;
      }
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.tagName === "MATH-FIELD" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (
        typeof window.matchMedia === "function" &&
        !window.matchMedia("(min-width: 1024px)").matches
      ) {
        return;
      }
      e.preventDefault();
      onToggle();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [embedded, onToggle]);

  if (embedded) {
    return (
      <div className="w-full h-full flex flex-col overflow-hidden bg-surface-panel">
        <div className="min-h-space-14 shrink-0 px-space-3 pr-space-14 flex items-center justify-between border-b border-border/80 dark:border-border">
          <SubjectPicker
            current={current}
            mathHref={mathHref}
            codeHref={codeHref}
            onSelectSubject={onSelectSubject}
            className="min-w-0"
          />
        </div>
        {children}
      </div>
    );
  }

  return (
    <m.aside
      aria-label="Practice navigation"
      aria-hidden={!isOpen || undefined}
      initial={false}
      animate={{
        width: isOpen ? "var(--panel-left)" : "var(--space-0)",
        opacity: isOpen ? "var(--opacity-visible)" : "var(--opacity-hidden)",
      }}
      transition={settle}
      onAnimationComplete={() => {
        if (!isOpen) setSettledClosed(true);
      }}
      className={cn(
        "hidden lg:flex flex-col shrink-0 overflow-hidden bg-surface-panel motion-reduce:transition-none",
        isOpen && "border-r border-border/80 dark:border-border",
        !isOpen && "pointer-events-none select-none",
        settledClosed && !isOpen && "invisible"
      )}
    >
      <div className="w-panel-left h-full flex flex-col">
        {/* Top bar inside Left Sidebar: seamless top-to-tree flow (no horizontal border-b) */}
        <div className="h-touch shrink-0 px-space-2_5 flex items-center justify-between gap-space-2">
          <Tooltip>
            <TooltipTrigger asChild>
              <IconButton
                tone="secondary"
                hitArea="sidebarToggle"
                onClick={onToggle}
                aria-label="Collapse sidebar"
              >
                <PanelLeft className="size-space-4" aria-hidden="true" />
              </IconButton>
            </TooltipTrigger>
            <TooltipContent side="bottom">Close sidebar</TooltipContent>
          </Tooltip>

          <SubjectPicker
            current={current}
            mathHref={mathHref}
            codeHref={codeHref}
            onSelectSubject={onSelectSubject}
            className="min-w-0"
          />
        </div>

        {children}
      </div>
    </m.aside>
  );
};

export interface StudioSidebarProps {
  isOpen?: boolean;
  onToggle?: () => void;
  workspace: Workspace;
  pillWorkspace: Workspace;
  onSelectWorkspace: (workspace: Workspace) => void;
  mathHref: string | null;
  codeHref: string | null;
  currentDrill: DrillDocument | null;
  drills: DrillListItem[];
  labs?: LabListItem[];
  dueUnitCodes?: readonly string[];
  selectedDrillId: string;
  searchShortcut: string;
  onOpenSearch: () => void;
  onSelectDrill: (drillId: string) => void;
  onResetDrill?: (drillId: string) => void;
  onDeleteDrill?: (drillId: string) => void;
  embedded?: boolean;
  onCloseDrawer?: () => void;
}

/** Full-height flat left navigation sidebar (287px open <-> 0px closed on desktop, plus embedded mobile drawer mode). */
export const StudioSidebar: React.FC<StudioSidebarProps> = ({
  isOpen = true,
  onToggle,
  workspace,
  pillWorkspace,
  onSelectWorkspace,
  mathHref,
  codeHref,
  currentDrill,
  drills,
  labs = [],
  dueUnitCodes = [],
  selectedDrillId,
  searchShortcut,
  onOpenSearch,
  onSelectDrill,
  onResetDrill,
  onDeleteDrill,
  embedded = false,
  onCloseDrawer,
}) => {
  const switcherRef = useRef<HTMLDivElement | null>(null);
  // Only drill subjects (math, code) are Studio workspaces; other subjects (English) just navigate.
  const handleSelectSubject = (id: string) => {
    if (id === "math" || id === "code") onSelectWorkspace(id);
  };

  return (
    <StudioSidebarFrame
      isOpen={isOpen}
      onToggle={onToggle}
      embedded={embedded}
      current={pillWorkspace}
      mathHref={mathHref}
      codeHref={codeHref}
      onSelectSubject={handleSelectSubject}
    >
      <div className="shrink-0 pl-space-2_5 pr-space-3_5 pt-space-2_5">
        <StudioSearchTrigger shortcut={searchShortcut} onClick={onOpenSearch} />
      </div>
      <div className="flex-1 min-h-0 flex flex-col">
        <DrillSwitcher
          mode="sidebar"
          isOpen={embedded ? true : isOpen}
          onToggle={noop}
          onClose={embedded ? onCloseDrawer ?? noop : noop}
          switcherRef={switcherRef}
          workspace={workspace}
          currentDrill={currentDrill}
          drills={drills}
          labs={labs}
          dueUnitCodes={dueUnitCodes}
          selectedDrillId={selectedDrillId}
          onSelectDrill={onSelectDrill}
          onResetDrill={onResetDrill}
          onDeleteDrill={onDeleteDrill}
        />
      </div>
    </StudioSidebarFrame>
  );
};
