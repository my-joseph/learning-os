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

function isEscapedAt(text: string, index: number): boolean {
  let backslashes = 0;
  for (let i = index - 1; i >= 0 && text[i] === "\\"; i -= 1) backslashes += 1;
  return backslashes % 2 === 1;
}

function hasUnescapedDollar(text: string): boolean {
  for (let i = 0; i < text.length; i += 1) {
    if (text[i] === "$" && !isEscapedAt(text, i)) return true;
  }
  return false;
}

function isValidExplicitMathSegment(part: string): boolean {
  if (!isMathSegment(part)) return false;
  if (isEscapedAt(part, part.length - 1)) return false;
  return !hasUnescapedDollar(part.slice(1, -1));
}

function explicitResult(placeholder: string, parts: string[]): ParsedMathPlaceholder {
  const segments: MathPlaceholderSegment[] = [];
  let mathCount = 0;
  for (const part of parts) {
    if (isValidExplicitMathSegment(part)) {
      const tex = normaliseLatex(part.slice(1, -1));
      if (!validTex(tex)) return plainResult(placeholder, "fallback-malformed");
      segments.push({ kind: "math", tex, raw: part });
      mathCount += 1;
    } else {
      if (hasUnescapedDollar(part) || LATEX_COMMAND.test(part)) return plainResult(placeholder, "fallback-malformed");
      segments.push({ kind: "text", text: unescapeDollar(part) });
    }
  }
  if (mathCount === 0) return plainResult(placeholder, "fallback-malformed");
  return { hasMath: true, segments, fallbackText: placeholder, classification: "explicit-delimited" };
}

function convertAscii(payload: string): string | null {
  const value = payload.trim();
  if (!value || /\.\.\.|\bor\b/i.test(value)) return null;

  const unitSlash = /\b(?:km|m|cm|mm|mi|ft)\s*\/\s*(?:h|hr|s|sec|min)\b/i;
  const unitWord = /\b(?:km|cm|mm|kg|ms|min|mL|Pa|rad|RPM|ohms?|meters?|hours?|seconds?|dollars?|in)\b/i;
  const numberUnit = /\d\s+[msLhNJW]\b/;
  if (unitSlash.test(value) || unitWord.test(value) || numberUnit.test(value)) return null;

  const sci = /^([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:\*|x|×)\s*10\s*\^\s*\{?([+-]?\d+)\}?$/i.exec(value);
  if (sci) return `${sci[1]}\\times 10^{${sci[2]}}`;

  const monomial = "[+-]?(?:(?:\\d+(?:\\.\\d+)?|[A-Za-z])(?:\\^\\{?[+-]?\\d+\\}?)?)+";
  const fraction = new RegExp(`^(${monomial})\\s*/\\s*(${monomial})$`).exec(value);
  if (fraction) {
    const braceExponents = (term: string) => term.replace(/\^\s*\{?([+-]?\d+)\}?/g, "^{$1}");
    return `\\tfrac{${braceExponents(fraction[1])}}{${braceExponents(fraction[2])}}`;
  }

  if (!/^[0-9A-Za-z+\-*/^_().,\[\]{}<>\s×iU]+$/.test(value)) return null;
  const intervalish = /^[([<{].*[)\]>}]$/.test(value) || /,/.test(value);
  const hasMathOperator = /[+\-*×^]/.test(value) || /\d\s*[A-Za-z]|[A-Za-z]\s*\d/.test(value);
  if (!intervalish && !hasMathOperator) return null;
  if (/\b(?:inf|oo)\b.*\//i.test(value)) return null;

  const braceExponents = (text: string) => text
    .replace(/\^\s*\{([^{}]+)\}/g, "^{$1}")
    .replace(/\^\s*([+-]?\d+)/g, "^{$1}");
  const vector = /^<([^<>]+)>$/.exec(value);
  if (vector && vector[1].includes(",")) {
    return `\\langle ${braceExponents(vector[1])} \\rangle`;
  }

  return braceExponents(value)
    .replace(/\*/g, "\\cdot")
    .replace(/×/g, "\\times")
    .replace(/\b-inf\b/g, "-\\infty")
    .replace(/\binf\b|\boo\b/g, "\\infty")
    .replace(/\bU\b/g, "\\cup");
}

function splitExamplePayload(payload: string, parenthesized: boolean): { expression: string; suffix: string } {
  let expression = payload.trim();
  let punctuation = "";
  if (!expression.endsWith("...") && /[.!?]$/.test(expression)) {
    punctuation = expression.slice(-1);
    expression = expression.slice(0, -1).trimEnd();
  }
  if (parenthesized && expression.endsWith(")")) {
    const withoutOuterClose = expression.slice(0, -1).trimEnd();
    if (balanced(withoutOuterClose)) {
      return { expression: withoutOuterClose, suffix: `)${punctuation}` };
    }
  }
  return { expression, suffix: punctuation };
}

function exampleResult(placeholder: string, options: Options): ParsedMathPlaceholder {
  const marker = EXAMPLE_MARKER.exec(placeholder);
  if (!marker) return plainResult(placeholder);
  const payload = placeholder.slice(marker.index + marker[0].length);
  const prefix = placeholder.slice(0, marker.index + marker[0].length);
  if (LATEX_COMMAND.test(prefix)) return plainResult(placeholder, "fallback-malformed");
  const parenthesized = /\(\s*$/.test(placeholder.slice(0, marker.index));
  const { expression, suffix } = splitExamplePayload(payload, parenthesized);
  const textSuffix = suffix ? [{ kind: "text" as const, text: suffix }] : [];
  if (LATEX_COMMAND.test(payload)) {
    const tex = normaliseLatex(expression);
    if (!validTex(tex)) return plainResult(placeholder, "fallback-malformed");
    return { hasMath: true, segments: [{ kind: "text", text: prefix }, { kind: "math", tex, raw: expression }, ...textSuffix], fallbackText: placeholder, classification: "latex-example" };
  }
  if (options.mode !== "mathlive") return plainResult(placeholder);
  const tex = convertAscii(expression);
  if (!tex || !validTex(tex)) return plainResult(placeholder);
  return { hasMath: true, segments: [{ kind: "text", text: prefix }, { kind: "math", tex, raw: expression }, ...textSuffix], fallbackText: placeholder, classification: "ascii-math-example" };
}

export function parseMathPlaceholder(placeholder: string, options: Options): ParsedMathPlaceholder {
  try {
    if (options.code || options.disabled || !placeholder.trim()) return plainResult(placeholder);
    const parts = splitMath(placeholder);
    if (hasUnescapedDollar(placeholder)) {
      if (parts.join("") !== placeholder) return plainResult(placeholder, "fallback-malformed");
      return explicitResult(placeholder, parts);
    }
    if (LATEX_COMMAND.test(placeholder) && !EXAMPLE_MARKER.test(placeholder)) return plainResult(placeholder, "fallback-malformed");
    return exampleResult(placeholder, options);
  } catch {
    return plainResult(placeholder, "fallback-malformed");
  }
}
