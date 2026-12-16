"use client";

import React from "react";
import katex from "katex";
import type { ParsedMathPlaceholder } from "@/lib/mathPlaceholder";

export interface MathPlaceholderContentProps {
  parsed: ParsedMathPlaceholder;
  className?: string;
}

export function MathPlaceholderContent({ parsed, className = "" }: MathPlaceholderContentProps) {
  let content: React.ReactNode;
  try {
    content = parsed.segments.map((segment, index) => {
      if (segment.kind === "text") return <React.Fragment key={index}>{segment.text}</React.Fragment>;
      return <span key={index} className="math-placeholder-katex" dangerouslySetInnerHTML={{ __html: katex.renderToString(segment.tex, { displayMode: false, throwOnError: true, trust: false }) }} />;
    });
  } catch {
    content = parsed.fallbackText;
  }
  return <span aria-hidden="true" className={`pointer-events-none select-none overflow-hidden whitespace-nowrap leading-none text-foreground-faint ${className}`}>{content}</span>;
}
