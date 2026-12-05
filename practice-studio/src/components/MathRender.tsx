"use client";

import React, { useMemo } from "react";
import { wrapBareWordsInLatex } from "@/lib/mathText";
import katex from "katex";

/**
 * Defensively cleans and recovers LaTeX strings corrupted by language escape collisions:
 * e.g. Python \frac -> \x0crac (formfeed), \right -> \r ight (carriage return), \begin -> \x08egin (backspace)
 */
export function normalizeLatex(tex: string): string {
  if (!tex) return "";
  let clean = tex;
  // 1. Repair common Python escape artifact collisions:
  // \f + rac or stray form feed -> \frac
  clean = clean.replace(/\x0crac\{/g, "\\frac{");
  clean = clean.replace(/[\x0c]/g, "");
  // \r + ight or carriage return -> \right
  clean = clean.replace(/\r/g, "");
  // \b + egin / bar -> \begin / \bar
  clean = clean.replace(/\x08egin\{/g, "\\begin{");
  clean = clean.replace(/\x08ar\{/g, "\\bar{");
  clean = clean.replace(/[\x08]/g, "");
  // Repair unescaped rac{ or ight) if preceded by space or bracket
  clean = clean.replace(/(?:^|[\s({\[])rac\{/g, (match) => match.replace("rac{", "\\frac{"));
  clean = clean.replace(/(?:^|[\s({\[])ight([)\]}|.])/g, (match) => match.replace("ight", "\\right"));
  return wrapBareWordsInLatex(clean.trim());
}

interface MathBlockProps {
  latex: string;
  className?: string;
}

export const MathBlock: React.FC<MathBlockProps> = ({ latex, className = "" }) => {
  const html = useMemo(() => {
    if (!latex) return "";
    const cleanTex = normalizeLatex(latex);
    try {
      return katex.renderToString(cleanTex, {
        displayMode: true,
        throwOnError: false,
      });
    } catch {
      return `<code>${cleanTex}</code>`;
    }
  }, [latex]);

  return (
    <div
      className={`overflow-x-auto overflow-y-hidden [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden py-0.5 my-1 ${className}`}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
};
