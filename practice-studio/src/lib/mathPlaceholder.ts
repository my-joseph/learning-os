import katex from "katex";
import { isMathSegment, splitMath, unescapeDollar } from "@/lib/mathText";

export type MathPlaceholderClassification =
  | "plain"
  | "explicit-delimited"
  | "latex-example"
  | "ascii-math-example"
  | "fallback-malformed";

export type MathPlaceholderSegment =
  | { kind: "text"; text: string }
  | { kind: "math"; tex: string; raw: string };

export interface ParsedMathPlaceholder {
  hasMath: boolean;
  segments: MathPlaceholderSegment[];
  fallbackText: string;
  classification: MathPlaceholderClassification;
}

type Options = { mode: "mathlive" | "plain"; code?: boolean; disabled?: boolean };

const BLOCKED_COMMAND = /\\(?:href|url|htmlClass|htmlId|htmlStyle|htmlData|includegraphics|def|gdef|edef|xdef|let|newcommand|renewcommand|providecommand|DeclareMathOperator|futurelet|expandafter|csname|endcsname|input|include|write|special|catcode|char)/i;
const LATEX_COMMAND = /\\[A-Za-z]+/;
const EXAMPLE_MARKER = /(?:for\s+example\s*:|e\.g\.,?|example\s*:|such\s+as)\s*/i;

function plainResult(placeholder: string, classification: MathPlaceholderClassification = "plain"): ParsedMathPlaceholder {
  return { hasMath: false, segments: [{ kind: "text", text: placeholder }], fallbackText: placeholder, classification };
}

function balanced(text: string): boolean {
  const stack: string[] = [];
  const pairs: Record<string, string> = { "{": "}", "(": ")", "[": "]" };
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === "\\") { i += 1; continue; }
    if (pairs[ch]) stack.push(pairs[ch]);
    else if (ch === "}" || ch === ")" || ch === "]") {
      if (stack.pop() !== ch) return false;
    }
  }
  return stack.length === 0;
}

function validTex(tex: string): boolean {
  if (!tex.trim() || BLOCKED_COMMAND.test(tex) || !balanced(tex)) return false;
  try {
    katex.renderToString(tex, { displayMode: false, throwOnError: true, trust: false, strict: false });
    return true;
  } catch {
    return false;
  }
}

function normaliseLatex(tex: string): string {
  return tex.replace(/\\dfrac\b/g, "\\tfrac");
}

function explicitResult(placeholder: string, parts: string[]): ParsedMathPlaceholder {
  const segments: MathPlaceholderSegment[] = [];
  for (const part of parts) {
    if (isMathSegment(part)) {
      const tex = normaliseLatex(part.slice(1, -1));
      if (!validTex(tex)) return plainResult(placeholder, "fallback-malformed");
      segments.push({ kind: "math", tex, raw: part });
    } else {
      segments.push({ kind: "text", text: unescapeDollar(part) });
    }
  }
  return { hasMath: true, segments, fallbackText: placeholder, classification: "explicit-delimited" };
}

function hasUnescapedDollar(text: string): boolean {
  let count = 0;
  for (let i = 0; i < text.length; i += 1) {
    if (text[i] !== "$" || (i > 0 && text[i - 1] === "\\")) continue;
    count += 1;
  }
  return count > 0;
}

function convertAscii(payload: string): string | null {
  const value = payload.trim().replace(/[.!?]$/, "").trim();
  if (!value || /\.\.\.|\bor\b/i.test(value) || /^(?:km|m|s|in)\s*\/\s*(?:h|s|RPM|km|m)$/i.test(value) || /\bin\s+RPM\b/i.test(value) || /[A-Za-z]{2,}\s*\/|\/\s*[A-Za-z]{2,}/.test(value)) return null;

  const sci = /^([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:\*|x|×)\s*10\s*\^\s*\{?([+-]?\d+)\}?$/i.exec(value);
  if (sci) return `${sci[1]}\\times 10^{${sci[2]}}`;

  const pureFraction = /^([+-]?(?:\d+(?:\.\d+)?|[A-Za-z]))\s*\/\s*([+-]?(?:\d+(?:\.\d+)?|[A-Za-z]))$/.exec(value);
  if (pureFraction) return `\\frac{${pureFraction[1]}}{${pureFraction[2]}}`;

  if (!/^[0-9A-Za-z+\-*/^_().,\[\]{}<>\s×iU]+$/.test(value)) return null;
  const intervalish = /^[([<{].*[)\]>}]$/.test(value) || /,/.test(value);
  const hasMathOperator = /[+\-*×^]/.test(value) || /\d\s*[A-Za-z]|[A-Za-z]\s*\d/.test(value);
  if (!intervalish && !hasMathOperator) return null;
  if (/\b(?:km|m|s|in|RPM)\b/i.test(value) || /\b(?:inf|oo)\b.*\//i.test(value)) return null;

  return value
    .replace(/×/g, "\\times")
    .replace(/\^\s*\{([^{}]+)\}/g, "^{ $1 }")
    .replace(/\^\s*([+-]?\d+)/g, "^{ $1 }")
    .replace(/\b-inf\b/g, "-\\infty")
    .replace(/\binf\b|\boo\b/g, "\\infty")
    .replace(/\bU\b/g, "\\cup");
}

function exampleResult(placeholder: string, options: Options): ParsedMathPlaceholder {
  const marker = EXAMPLE_MARKER.exec(placeholder);
  if (!marker) return plainResult(placeholder);
  const payload = placeholder.slice(marker.index + marker[0].length);
  const prefix = placeholder.slice(0, marker.index + marker[0].length);
  if (LATEX_COMMAND.test(payload)) {
    const tex = normaliseLatex(payload.trim());
    if (!validTex(tex)) return plainResult(placeholder, "fallback-malformed");
    return { hasMath: true, segments: [{ kind: "text", text: prefix }, { kind: "math", tex, raw: payload }], fallbackText: placeholder, classification: "latex-example" };
  }
  if (options.mode !== "mathlive") return plainResult(placeholder);
  const tex = convertAscii(payload);
  if (!tex || !validTex(tex)) return plainResult(placeholder);
  return { hasMath: true, segments: [{ kind: "text", text: prefix }, { kind: "math", tex, raw: payload }], fallbackText: placeholder, classification: "ascii-math-example" };
}

export function parseMathPlaceholder(placeholder: string, options: Options): ParsedMathPlaceholder {
  try {
    if (options.code || options.disabled || !placeholder.trim()) return plainResult(placeholder);
    const parts = splitMath(placeholder);
    if (hasUnescapedDollar(placeholder)) {
      if (!parts.some(isMathSegment) || parts.join("") !== placeholder) return plainResult(placeholder, "fallback-malformed");
      return explicitResult(placeholder, parts);
    }
    if (LATEX_COMMAND.test(placeholder) && !EXAMPLE_MARKER.test(placeholder)) return plainResult(placeholder, "fallback-malformed");
    return exampleResult(placeholder, options);
  } catch {
    return plainResult(placeholder, "fallback-malformed");
  }
}
