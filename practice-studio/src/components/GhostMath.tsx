"use client";

import React, { useMemo } from "react";
import katex from "katex";
import { GHOST_CLASS, type GhostLine } from "@/lib/stepGhost";

/**
 * The previous line again with the operation added on both sides.
 * The added parts carry the `step-ghost` class (own colour token, same size as the result; the distinction is the
 * fixed position above the result plus the aria label).
 * Only that one `\htmlClass` is trusted; any other trusted command stays blocked.
 */
export const GhostMath: React.FC<{ ghost: GhostLine; className?: string }> = ({ ghost, className = "" }) => {
  const html = useMemo(() => {
    try {
      return katex.renderToString(ghost.latex, {
        displayMode: true,
        throwOnError: false,
        strict: "ignore",
        trust: (context: { command?: string; class?: string }) =>
          context.command === "\\htmlClass" && context.class === GHOST_CLASS,
      });
    } catch {
      return "";
    }
  }, [ghost.latex]);
  if (!html) return null;
  return (
    <div
      role="group"
      aria-label={ghost.aria}
      data-step-ghost=""
      className={`step-ghost-line overflow-x-auto overflow-y-hidden [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden ${className}`}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
};
