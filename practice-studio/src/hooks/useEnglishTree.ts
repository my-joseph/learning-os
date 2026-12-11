"use client";

import { useEffect, useState } from "react";
import type { EnglishCatalog } from "@/lib/english/curriculum";
import type { UnitRow } from "@/lib/english/practiceTypes";

export interface EnglishTreeData {
  status: "loading" | "ready" | "error";
  catalog: EnglishCatalog | null;
  units: UnitRow[];
}

async function getJson<T>(url: string): Promise<T | null> {
  try {
    const response = await fetch(url, { cache: "no-store" });
    return response.ok ? ((await response.json()) as T) : null;
  } catch {
    return null;
  }
}

/** Loads the units that have questions and the Topic/Chapter/Unit titles. A missing catalog still shows the units that have questions. */
export function useEnglishTreeData(): EnglishTreeData {
  const [state, setState] = useState<EnglishTreeData>({ status: "loading", catalog: null, units: [] });
  useEffect(() => {
    let active = true;
    (async () => {
      const [units, catalog] = await Promise.all([
        getJson<{ units: UnitRow[] }>("/api/english/practice"),
        getJson<EnglishCatalog>("/api/english/curriculum"),
      ]);
      if (!active) return;
      setState({
        // Without the unit list every unit would look empty, so that failure shows an error instead of a tree.
        status: units ? "ready" : "error",
        catalog: catalog && Array.isArray(catalog.topics) ? catalog : null,
        units: units && Array.isArray(units.units) ? units.units : [],
      });
    })();
    return () => { active = false; };
  }, []);
  return state;
}
