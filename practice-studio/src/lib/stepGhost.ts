/**
 * Ghost operation for worked steps: show the previous line again with ONE operation
 * (`op`, e.g. "-8", "+3x", "×2", "÷4", "×(3-4i)") added on BOTH sides,
 * e.g. `3x + 8 - 8 = 20 - 8`. Pure string work, so it is easy to test.
 *
 * Safety rule: if the previous line cannot be split into exactly two sides, or the op is
 * outside the small grammar, there is NO ghost (never a guessed one).
 */

export type GhostSign = "+" | "-" | "×" | "÷";

export interface ParsedOp {
  sign: GhostSign;
  /** The operand as plain math text (no backslashes), e.g. "8", "3x", "(3-4i)". */
  operand: string;
}

export interface GhostLine {
  /** LaTeX of the whole ghost line; the added parts are wrapped in `\htmlClass{step-ghost}{…}`. */
  latex: string;
  /** Spoken form built from the structured op, e.g. "Subtract 8 from both sides". */
  aria: string;
  /** The parsed op (absent for a `work` line). */
  op?: ParsedOp;
}

export const GHOST_CLASS = "step-ghost";

const SIGNS: Record<string, GhostSign> = {
  "+": "+",
  "-": "-",
  "−": "-",
  "×": "×",
  "÷": "÷",
};

/** Parse `op`: one operator (+ − × ÷, also \times / \div) and ONE operand. Null when outside the grammar. */
export function parseOp(op: unknown): ParsedOp | null {
  if (typeof op !== "string") return null;
  const text = op.trim().replace(/\\times\b/g, "×").replace(/\\div\b/g, "÷");
  if (!text || text.length > 40) return null;
  const sign = SIGNS[text[0]];
  if (!sign) return null;
  const operand = text.slice(1).trim();
  if (!operand) return null;
  // Operand: letters, digits, . / ^ * and parentheses; + - allowed only inside parentheses. No macros, braces, "=".
  if (!/^[0-9A-Za-z.\/^*()+\-−\s]+$/.test(operand)) return null;
  if (!/[0-9A-Za-z]/.test(operand)) return null;
  // One operand: no two tokens separated by a space ("8 and 3").
  if (/[0-9A-Za-z)]\s+[0-9A-Za-z(]/.test(operand)) return null;
  const normalised = operand.replace(/−/g, "-").replace(/\s+/g, "");
  if (!balanced(normalised)) return null;
  // An operator may not be the last token and two operators in a row are not one operand.
  if (/[+\-*\/^]\s*$/.test(normalised) || /[+\-*\/^]\s*[+*\/^]/.test(normalised)) return null;
  return { sign, operand: normalised };
}

function balanced(text: string): boolean {
  let depth = 0;
  for (const ch of text) {
    if (ch === "(") depth += 1;
    else if (ch === ")") {
      depth -= 1;
      if (depth < 0) return false;
    }
  }
  return depth === 0;
}

/** True when `text` has a + or - outside any bracket (so it must be wrapped before × ÷). */
function hasTopLevelAddition(text: string): boolean {
  let depth = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === "(" || ch === "[" || ch === "{") depth += 1;
    else if (ch === ")" || ch === "]" || ch === "}") depth -= 1;
    else if (depth === 0 && (ch === "+" || ch === "-" || ch === "−") && text.slice(0, i).trim() !== "") return true;
  }
  return false;
}

/**
 * Split a LaTeX line into its two sides at its one top-level "=".
 * Null for anything not clearly `left = right`: no "=", more than one, brackets that do not match,
 * environments (`\begin`, `\\`, `&`), or an "=" that belongs to ≤ ≥ ≠ (\le, \ge, \neq, \leq, \geq, <=, >=).
 */
export function splitSides(latex: unknown): [string, string] | null {
  if (typeof latex !== "string") return null;
  const text = latex.trim();
  if (!text || text.length > 600) return null;
  if (/\\begin|\\end|\\\\|&|\\left\.|\\right\.|\\text\s*\{[^}]*=|\\tag|\\not|\\ne(?![a-z])|\\neq|\\leq?|\\geq?|\\ge(?![a-z])|\\approx|\\equiv|[<>]/.test(text)) return null;
  let depth = 0;
  let split = -1;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === "{" || ch === "(" || ch === "[") depth += 1;
    else if (ch === "}" || ch === ")" || ch === "]") {
      depth -= 1;
      if (depth < 0) return null;
    } else if (ch === "=" && depth === 0) {
      if (split !== -1) return null;
      split = i;
    }
  }
  if (depth !== 0 || split === -1) return null;
  const lhs = text.slice(0, split).trim();
  const rhs = text.slice(split + 1).trim();
  if (!lhs || !rhs) return null;
  return [lhs, rhs];
}

const SIGN_LATEX: Record<GhostSign, string> = { "+": "+", "-": "-", "×": "\\times", "÷": "\\div" };

function ghost(latex: string): string {
  return `\\htmlClass{${GHOST_CLASS}}{${latex}}`;
}

function spokenOperand(operand: string): string {
  return operand
    .replace(/\^2\b/g, " squared")
    .replace(/\^3\b/g, " cubed")
    .replace(/\^\(?(\w+)\)?/g, " to the power of $1")
    .replace(/\*/g, " times ")
    .replace(/\//g, " over ")
    .replace(/\(/g, "")
    .replace(/\)/g, "")
    .replace(/(\w)-(\w)/g, "$1 minus $2")
    .replace(/(\w)\+(\w)/g, "$1 plus $2")
    .replace(/\s+/g, " ")
    .trim();
}

/** Aria label from the structured op ("Subtract 8 from both sides"). */
export function ghostAriaLabel(op: ParsedOp): string {
  const what = spokenOperand(op.operand);
  switch (op.sign) {
    case "+":
      return `Add ${what} to both sides`;
    case "-":
      return `Subtract ${what} from both sides`;
    case "×":
      return `Multiply both sides by ${what}`;
    case "÷":
      return `Divide both sides by ${what}`;
  }
}

/**
 * Build the ghost line from the previous line's LaTeX plus `op`.
 * Returns null when there is nothing safe to show (no previous line, unsplittable sides, bad op).
 */
export function buildGhost(previousLatex: unknown, op: unknown): GhostLine | null {
  const parsed = parseOp(op);
  if (!parsed) return null;
  const sides = splitSides(previousLatex);
  if (!sides) return null;
  const mul = parsed.sign === "×" || parsed.sign === "÷";
  const wrapSide = mul;
  // The operand needs brackets when it is a sum or difference (for - × ÷), or a quotient/product for ÷.
  const operandNeedsBrackets =
    parsed.sign !== "+" && hasTopLevelAddition(parsed.operand)
      ? true
      : parsed.sign === "÷" && /[\/*]/.test(parsed.operand);
  const operand = operandNeedsBrackets && !/^\(.*\)$/.test(parsed.operand) ? `(${parsed.operand})` : parsed.operand;
  const operandLatex = operand.replace(/\*/g, "\\cdot ");
  const part = (side: string) => {
    if (wrapSide && hasTopLevelAddition(side)) {
      return `${ghost("(")}${side}${ghost(")")}${ghost(` ${SIGN_LATEX[parsed.sign]} ${operandLatex}`)}`;
    }
    return `${side}${ghost(` ${SIGN_LATEX[parsed.sign]} ${operandLatex}`)}`;
  };
  return {
    latex: `${part(sides[0])} = ${part(sides[1])}`,
    aria: ghostAriaLabel(parsed),
    op: parsed,
  };
}

/** Where a heading goes: the indexes whose non-empty `group` differs from the step before them. */
export function groupHeadingIndexes(steps: ReadonlyArray<{ group?: string | null }>): number[] {
  const indexes: number[] = [];
  let previous = "";
  steps.forEach((step, index) => {
    const label = typeof step.group === "string" ? step.group.trim() : "";
    if (label && label !== previous) indexes.push(index);
    previous = label;
  });
  return indexes;
}

/**
 * The line before step 1 (same rule as the engine gate, `math_engine/step_fields.py`):
 * `display` when it is one equation, otherwise the prompt's only inline `$...$` equation. Null when unclear.
 */
export function givenLine(display: unknown, prompt: unknown): string | null {
  if (typeof display === "string" && splitSides(display)) return display;
  const candidates = Array.from(String(typeof prompt === "string" ? prompt : "").matchAll(/\$([^$]+)\$/g))
    .map((match) => match[1])
    .filter((line) => splitSides(line));
  return candidates.length === 1 ? candidates[0] : null;
}

/** Commands that must never appear in an author-supplied working line. */
const FORBIDDEN_IN_WORK = /\\(?:html\w*|href|url|includegraphics|style|class|data|input|include|def|gdef|edef|xdef|newcommand|renewcommand|let|catcode|write|read)\b/;

/** Most working lines drawn above one result (the engine allows about 6). */
export const MAX_WORK_LINES = 6;

/** One author-supplied LaTeX line is safe to show: non-empty, short, braces balanced, no dangerous command. */
function safeWorkLine(line: unknown): string | null {
  if (typeof line !== "string") return null;
  const text = line.trim();
  if (!text || text.length > 400) return null;
  if (FORBIDDEN_IN_WORK.test(text) || /[\u0000-\u001f]/.test(text)) return null;
  let depth = 0;
  for (const ch of text) {
    if (ch === "{") depth += 1;
    else if (ch === "}") {
      depth -= 1;
      if (depth < 0) return null;
    }
  }
  return depth === 0 ? text : null;
}

/**
 * Working lines for a step (`steps[].work`, ordered, shown above the bold result after any op ghost).
 * Unsafe, empty or non-string lines are skipped; at most MAX_WORK_LINES are kept. Each line gets a short aria label
 * ("Working, line 2 of 3") so the working lines are told apart from the result by position and aria, not colour.
 */
export function buildWorkGhosts(work: unknown, normalize: (latex: string) => string = (x) => x): GhostLine[] {
  if (!Array.isArray(work)) return [];
  const lines: string[] = [];
  for (const raw of work) {
    const safe = safeWorkLine(typeof raw === "string" ? normalize(raw) : raw);
    if (safe) lines.push(safe);
    if (lines.length >= MAX_WORK_LINES) break;
  }
  return lines.map((line, index) => ({
    latex: ghost(line),
    aria: `Working, line ${index + 1} of ${lines.length}`,
  }));
}
