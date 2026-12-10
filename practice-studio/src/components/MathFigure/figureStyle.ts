import { uprightUnits } from "@/lib/mathText";
import type { FigureTheme } from "@/types/figure";

/**
 * "Lab" figure style (learner decision 2026-12-10). One source of truth for the Studio figures.
 * Spec: STYLE.md. Keep these values equal to math_engine/figure_svg.py so Studio and Notion match.
 */
export const LAB = {
  plate: "#ffffff",
  hi: "#18181b",
  edge: "#71717a",
  mid: "#d4d4d8",
  lo: "#e4e4e7",
  /** The one stroke width: every drawn line. */
  stroke: 1.5,
  /** Grid hairlines only. */
  grid: 1,
  /** Every dashed line, with round caps. */
  dash: "1.5 3",
  cardRadius: 12,
  chipRadius: 6,
  /** Default card size (5:4). */
  width: 480,
  height: 384,
  pointRadius: 4,
  vertexRadius: 3.5,
  ring: 1.5,
  rightAngle: 14,
  chevronArm: 7,
  chevronAngle: 150,
  tickHalf: 3,
  tickFont: "Geist Mono",
  tickWeight: 500,
  tickFontSize: 11,
  tickLetterSpacing: ".04em",
  /** Rendered size of a math label, as in math_engine/figure_tokens.json (math.size). */
  mathSize: 17,
  /** KaTeX scales its text by 1.21em, so the CSS size is the rendered size divided by it. */
  katexScale: 1.21,
  /** CSS font-size that makes KaTeX render at mathSize. */
  labelFontSize: 17 / 1.21,
  chipHeight: 24,
  chipPadX: 8,
} as const;

export const LAB_THEMES: Record<FigureTheme, { line: string; ink: string; fill: number }> = {
  indigo: { line: "#4f46e5", ink: "#4338ca", fill: 0.15 },
  emerald: { line: "#059669", ink: "#047857", fill: 0.15 },
  amber: { line: "#d97706", ink: "#b45309", fill: 0.15 },
  rose: { line: "#e11d48", ink: "#be123c", fill: 0.15 },
};

export function labTheme(theme: FigureTheme | undefined) {
  return LAB_THEMES[theme ?? "indigo"] ?? LAB_THEMES.indigo;
}

/** The line colour mixed with white at `pct` (a solid tint, not an opacity, so overlaps stay clean). */
export function tint(hex: string, pct: number): string {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const mix = (c: number) => Math.round(255 - (255 - c) * pct);
  return `#${[r, g, b].map((c) => mix(c).toString(16).padStart(2, "0")).join("")}`;
}

/** Open chevron arrowhead at (x, y) pointing along `angle` (radians): two 7px arms at ±150°. */
export function chevronPath(x: number, y: number, angle: number): string {
  const a = (LAB.chevronAngle * Math.PI) / 180;
  const p1 = [x + LAB.chevronArm * Math.cos(angle + a), y + LAB.chevronArm * Math.sin(angle + a)];
  const p2 = [x + LAB.chevronArm * Math.cos(angle - a), y + LAB.chevronArm * Math.sin(angle - a)];
  const f = (n: number) => Math.round(n * 10) / 10;
  return `M${f(p1[0])},${f(p1[1])} L${f(x)},${f(y)} L${f(p2[0])},${f(p2[1])}`;
}

/** Tick numbers use a real minus sign. */
export function tickText(v: number): string {
  const s = String(v);
  return s.startsWith("-") ? `−${s.slice(1)}` : s;
}

/** Props shared by every drawn line: 1.5, round caps and joins, constant at any size. */
export const LINE_PROPS = {
  strokeWidth: LAB.stroke,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  vectorEffect: "non-scaling-stroke",
  fill: "none",
} as const;

/** `strokeDasharray` for a spec line: any dash in the spec becomes the one Lab dash. */
export function dashOf(spec: string | undefined): string | undefined {
  return spec ? LAB.dash : undefined;
}

/**
 * A figure note as drawn: only the old "Not to scale" phrase (with its own punctuation and spaces) is removed,
 * the rest of the note stays. Returns "" when nothing is left (then no note is drawn).
 */
export function noteText(note: string | undefined): string {
  if (!note) return "";
  // Same rule as math_engine/figure_svg.py _drop_not_to_scale: the phrase with a leading is/are/drawn,
  // the dashes, commas and spaces before it and the punctuation after it.
  const out = note
    .trim()
    .replace(/[\s,;:\-\u2013\u2014]*\b(?:(?:is|are|drawn)\s+)?not\s+to\s+scale\b[\s.,;:]*/gi, " ");
  return out.replace(/\s+/g, " ").replace(/^[\s,;:\-\u2013\u2014]+|[\s,;:\-\u2013\u2014]+$/g, "");
}

export function isDroppedNote(note: string | undefined): boolean {
  return noteText(note) === "";
}

/** A spec colour (theme name, hex, or "currentColor") as a drawn colour; the theme line colour by default. */
export function resolveColor(color: string | undefined, theme: FigureTheme | undefined, dashed = false): string {
  if (!color || color === "currentColor") return labTheme(theme).line;
  // Legacy builder colours (same map as math_engine/figure_svg.py): slate helper lines are mid when dashed, edge when solid.
  if (color === "#94a3b8") return dashed ? LAB.mid : LAB.edge;
  if (color === "#6366f1") return LAB_THEMES.indigo.line;
  if (color === "#ea580c") return LAB_THEMES.amber.line;
  if (color in LAB_THEMES) return LAB_THEMES[color as FigureTheme].line;
  return color;
}

/**
 * Label text as KaTeX math. A bare "?" becomes an ordinary symbol ("{?}"): KaTeX treats it as
 * closing punctuation, which swallows the space after "=" ("l =?" instead of "l = ?").
 */
export function labelMath(text: string): string {
  const wrapped = text.startsWith("$") ? text : `$${text}$`;
  // Every renderer goes through here, so a unit after a number ("5 cm") is upright in all of them.
  return uprightUnits(wrapped).replace(/(?<!\\)(?<!\{)\?(?!\})/g, "{?}");
}
