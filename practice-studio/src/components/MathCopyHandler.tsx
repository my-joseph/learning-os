"use client";

import { useEffect } from "react";
import { handleMathCopyEvent } from "@/lib/mathCopy";

/** Intercepts document copy events so selected KaTeX math copies as clean LaTeX text. */
export function MathCopyHandler() {
  useEffect(() => {
    const onCopy = (event: ClipboardEvent) => {
      handleMathCopyEvent(event, document, window);
    };
    document.addEventListener("copy", onCopy);
    return () => {
      document.removeEventListener("copy", onCopy);
    };
  }, []);

  return null;
}
