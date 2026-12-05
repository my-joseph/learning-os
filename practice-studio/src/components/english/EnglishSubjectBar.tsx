"use client";

import React, { useEffect, useState } from "react";
import { SubjectPicker } from "@/components/workspace/SubjectPicker";
import { readLastDrillId } from "@/lib/lastDrillStorage";
import { resolveDrillSubjectHrefs, type SubjectHrefContext } from "@/lib/subjects";

/** Top bar on every /english page: the same subject picker as the Studio sidebar, with English as current. */
export function EnglishSubjectBar() {
  const [hrefs, setHrefs] = useState<SubjectHrefContext>({ mathHref: null, codeHref: null });
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [drillsRes, labsRes] = await Promise.all([fetch("/api/drills"), fetch("/api/labs").catch(() => null)]);
        if (!drillsRes.ok) return;
        const drills = (await drillsRes.json()).drills;
        const labsData = labsRes && labsRes.ok ? await labsRes.json() : null;
        const labs = Array.isArray(labsData?.labs) ? labsData.labs : [];
        if (active && Array.isArray(drills)) {
          setHrefs(resolveDrillSubjectHrefs(drills, labs, readLastDrillId("math"), readLastDrillId("code")));
        }
      } catch {
        // The picker still works: drill subjects stay disabled until the catalogue loads.
      }
    })();
    return () => { active = false; };
  }, []);
  return (
    <nav aria-label="Subject" className="border-b border-border/80 bg-background px-space-3 py-space-1 text-foreground sm:px-space-4 dark:border-border">
      <SubjectPicker current="english" mathHref={hrefs.mathHref} codeHref={hrefs.codeHref} />
    </nav>
  );
}
