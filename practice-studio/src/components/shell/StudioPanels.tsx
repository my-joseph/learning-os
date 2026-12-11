"use client";

import React, { useCallback, useEffect, useState } from "react";
import { m } from "motion/react";
import { settle } from "@/lib/motion";
import { cn } from "@/lib/cn";

const SIDEBAR_OPEN_KEY = "practice-studio:sidebar-open";
const RIGHT_PANEL_OPEN_KEY = "practice-studio:right-panel-open";

/**
 * Open/closed state of the left sidebar and the right panel, saved in localStorage so it survives
 * reloads and is the same for every subject (Math, Programming and English share one setting).
 */
export function useShellPanels() {
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);
  const [isRightPanelOpen, setIsRightPanelOpen] = useState(true);
  const [rightSettledClosed, setRightSettledClosed] = useState(false);

  useEffect(() => {
    try {
      if (window.localStorage.getItem(SIDEBAR_OPEN_KEY) === "false") setIsSidebarOpen(false);
      if (window.localStorage.getItem(RIGHT_PANEL_OPEN_KEY) === "false") {
        setIsRightPanelOpen(false);
        setRightSettledClosed(true);
      }
    } catch {
      // ignore localStorage failures
    }
  }, []);

  useEffect(() => {
    if (isRightPanelOpen) setRightSettledClosed(false);
  }, [isRightPanelOpen]);

  const setSidebarOpen = useCallback((updater: boolean | ((prev: boolean) => boolean)) => {
    setIsSidebarOpen((prev) => {
      const next = typeof updater === "function" ? updater(prev) : updater;
      try {
        window.localStorage.setItem(SIDEBAR_OPEN_KEY, String(next));
      } catch {
        // ignore localStorage failures
      }
      return next;
    });
  }, []);

  const toggleRightPanel = useCallback(() => {
    setIsRightPanelOpen((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(RIGHT_PANEL_OPEN_KEY, String(next));
      } catch {
        // ignore localStorage failures
      }
      return next;
    });
  }, []);

  return {
    isSidebarOpen,
    setSidebarOpen,
    isRightPanelOpen,
    toggleRightPanel,
    rightSettledClosed,
    setRightSettledClosed,
  };
}

/** The collapsible right column (276px <-> 0) used by every subject. Content goes in `children`. */
export function StudioRightPanelFrame({
  label,
  isOpen,
  settledClosed,
  onSettledClosed,
  children,
}: {
  label: string;
  isOpen: boolean;
  settledClosed: boolean;
  onSettledClosed: () => void;
  children?: React.ReactNode;
}) {
  return (
    <m.aside
      aria-label={label}
      aria-hidden={!isOpen || undefined}
      initial={false}
      animate={{
        width: isOpen ? 276 : 0,
        opacity: isOpen ? 1 : 0,
      }}
      transition={settle}
      onAnimationComplete={() => {
        if (!isOpen) onSettledClosed();
      }}
      className={cn(
        "hidden lg:block shrink-0 overflow-hidden bg-white dark:bg-zinc-900 lg:sticky lg:top-0 lg:overflow-y-auto lg:overscroll-contain motion-reduce:transition-none",
        isOpen && "border-l border-zinc-200/80 dark:border-zinc-800/80",
        !isOpen && "pointer-events-none select-none",
        settledClosed && !isOpen && "invisible"
      )}
    >
      <div className="w-[276px] p-4">{children}</div>
    </m.aside>
  );
}
