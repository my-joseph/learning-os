import "server-only";
import type { EnglishServerUnit } from "../types";
import { ENG_T01_C01_U04 } from "./ENG-T01-C01-U04";

export const ENGLISH_UNITS: Record<string, EnglishServerUnit> = {
  [ENG_T01_C01_U04.code]: ENG_T01_C01_U04,
};

export function getEnglishUnit(code: string): EnglishServerUnit | null {
  return Object.hasOwn(ENGLISH_UNITS, code) ? ENGLISH_UNITS[code] : null;
}
