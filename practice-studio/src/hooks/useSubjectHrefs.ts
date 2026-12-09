"use client";

import { useEffect, useState } from "react";
import { readLastDrillId } from "@/lib/lastDrillStorage";
import { resolveDrillSubjectHrefs, type SubjectHrefContext } from "@/lib/subjects";

/** Where the Math and Programming rows of the subject picker go (the learner's last drill), for pages outside the drill Studio. */
export function useSubjectHrefs(): SubjectHrefContext {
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
  return hrefs;
}
