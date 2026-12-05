/**
 * Clean clipboard copying for KaTeX equations in Practice Studio.
 *
 * Browsers copying raw KaTeX DOM include both visually hidden `.katex-mathml`
 * (causing vertical one-token-per-line pastes) and `.katex-html` fragments.
 * This intercepts `copy` on non-editable selections containing KaTeX, clones the
 * selection range without mutating it, unwraps `\htmlClass{step-ghost}{...}`,
 * preserves block newlines, and writes clean `text/plain` LaTeX only.
 */

const GHOST_CMD = "\\htmlClass";
const GHOST_CLASS_NAME = "step-ghost";

const BLOCK_TAGS = new Set([
  "ADDRESS",
  "ARTICLE",
  "ASIDE",
  "BLOCKQUOTE",
  "DD",
  "DETAILS",
  "DIV",
  "DL",
  "DT",
  "FIGCAPTION",
  "FIGURE",
  "FOOTER",
  "FORM",
  "H1",
  "H2",
  "H3",
  "H4",
  "H5",
  "H6",
  "HEADER",
  "HGROUP",
  "HR",
  "LI",
  "MAIN",
  "NAV",
  "OL",
  "P",
  "PRE",
  "SECTION",
  "TABLE",
  "TBODY",
  "TD",
  "TFOOT",
  "TH",
  "THEAD",
  "TR",
  "UL",
]);

const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"]);

function isEscaped(text: string, index: number): boolean {
  let backslashes = 0;
  for (let i = index - 1; i >= 0 && text[i] === "\\"; i -= 1) {
    backslashes += 1;
  }
  return backslashes % 2 === 1;
}

function readBracedGroup(text: string, openIndex: number): { content: string; nextIndex: number } | null {
  let pos = openIndex;
  while (pos < text.length && /\s/.test(text[pos])) pos += 1;
  if (pos >= text.length || text[pos] !== "{") return null;

  let depth = 0;
  for (let i = pos; i < text.length; i += 1) {
    const ch = text[i];
    if ((ch === "{" || ch === "}") && isEscaped(text, i)) continue;
    if (ch === "{") {
      depth += 1;
    } else if (ch === "}") {
      depth -= 1;
      if (depth === 0) {
        return { content: text.slice(pos + 1, i), nextIndex: i + 1 };
      }
    }
  }
  return null;
}

/**
 * Remove `\htmlClass{step-ghost}{...}` wrappers while preserving nested braces
 * such as `\bar{z}`, `\frac{56}{8}`, and `i^{2}`.
 */
export function stripGhostMarkup(tex: string): string {
  if (!tex) return "";
  let current = tex;
  const maxPasses = tex.length + 10;

  for (let pass = 0; pass < maxPasses; pass += 1) {
    let searchFrom = 0;
    let changed = false;

    while (searchFrom < current.length) {
      const idx = current.indexOf(GHOST_CMD, searchFrom);
      if (idx === -1) break;

      if (isEscaped(current, idx)) {
        searchFrom = idx + GHOST_CMD.length;
        continue;
      }

      const afterCmd = idx + GHOST_CMD.length;
      if (afterCmd < current.length && /[A-Za-z]/.test(current[afterCmd])) {
        searchFrom = afterCmd;
        continue;
      }

      const classGroup = readBracedGroup(current, afterCmd);
      if (!classGroup) {
        searchFrom = afterCmd;
        continue;
      }
      const bodyGroup = readBracedGroup(current, classGroup.nextIndex);
      if (!bodyGroup) {
        searchFrom = classGroup.nextIndex;
        continue;
      }

      if (classGroup.content.trim() === GHOST_CLASS_NAME) {
        current = current.slice(0, idx) + bodyGroup.content + current.slice(bodyGroup.nextIndex);
        changed = true;
        break;
      }

      searchFrom = bodyGroup.nextIndex;
    }

    if (!changed) break;
  }

  return current.trim();
}

function getElement(node: Node | null): Element | null {
  if (!node) return null;
  if (node.nodeType === 1) return node as Element;
  const parent = node.parentNode;
  return parent && parent.nodeType === 1 ? (parent as Element) : null;
}

function enclosingMathContainer(node: Node | null): Element | null {
  const el = getElement(node);
  if (!el || typeof el.closest !== "function") return null;
  return el.closest(".katex-display") ?? el.closest(".katex");
}

function getTexAnnotation(container: Element): string | null {
  const annotation =
    container.querySelector('annotation[encoding="application/x-tex"]') ?? container.querySelector("annotation");
  const raw = annotation?.textContent ?? "";
  const clean = stripGhostMarkup(raw);
  return clean || null;
}

function isDisplayMathElement(el: Element): boolean {
  if (el.classList?.contains("katex-display")) return true;
  if (typeof el.closest === "function") {
    if (el.closest(".katex-display, [data-step-ghost], .step-ghost-line, .typeset-math")) {
      return true;
    }
  }
  const mathEl = el.querySelector("math");
  return mathEl?.getAttribute("display") === "block";
}

function makeMathMarker(doc: Document, tex: string, displayMode: boolean): Element {
  const marker = doc.createElement(displayMode ? "div" : "span");
  marker.setAttribute(displayMode ? "data-math-copy-block" : "data-math-copy-inline", "");
  marker.textContent = displayMode ? `$$${tex}$$` : `$${tex}$`;
  return marker;
}

function isBlockElement(el: Element): boolean {
  return (
    BLOCK_TAGS.has(el.tagName) ||
    el.hasAttribute("data-math-copy-block") ||
    Boolean(el.classList?.contains("katex-display"))
  );
}

function serializeTree(root: Element): string {
  const lines: string[] = [];
  let current = "";
  let inPre = false;

  const flushLine = () => {
    const trimmed = current.trim();
    if (trimmed) lines.push(trimmed);
    current = "";
  };

  const walk = (node: Node) => {
    if (node.nodeType === 3) {
      const raw = node.nodeValue ?? "";
      if (inPre) {
        current += raw;
      } else {
        const collapsed = raw.replace(/[\r\n\t]+/g, " ");
        if (!current && !collapsed.trim()) return;
        current += collapsed;
      }
      return;
    }

    if (node.nodeType !== 1) return;
    const el = node as Element;
    if (SKIP_TAGS.has(el.tagName)) return;

    if (el.tagName === "BR") {
      if (current.trim()) {
        flushLine();
      } else if (lines.length > 0 && lines[lines.length - 1] !== "") {
        lines.push("");
      }
      return;
    }

    if (el.hasAttribute("data-math-copy-block") || el.hasAttribute("data-math-copy-inline")) {
      if (el.hasAttribute("data-math-copy-block")) {
        flushLine();
        const text = (el.textContent ?? "").trim();
        if (text) lines.push(text);
      } else {
        current += el.textContent ?? "";
      }
      return;
    }

    const block = isBlockElement(el);
    if (block) flushLine();

    if ((el.tagName === "TD" || el.tagName === "TH") && el.previousElementSibling && current.trim()) {
      current += "\t";
    }

    const prevPre = inPre;
    if (el.tagName === "PRE") inPre = true;

    for (let child = el.firstChild; child; child = child.nextSibling) {
      walk(child);
    }

    inPre = prevPre;
    if (block) flushLine();
  };

  for (let child = root.firstChild; child; child = child.nextSibling) {
    walk(child);
  }
  flushLine();

  return lines.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

/**
 * Convert a DOM fragment or element containing KaTeX formulas into clean plain
 * text (`$...$` / `$$...$$`). Returns `null` when no KaTeX math is present.
 */
export function extractCleanCopyText(root: DocumentFragment | HTMLElement, doc?: Document): string | null {
  if (!root.querySelector(".katex, .katex-mathml")) return null;

  const ownerDoc = doc ?? root.ownerDocument ?? document;
  const container = ownerDoc.createElement("div");
  container.appendChild(root.cloneNode(true));

  let replacedCount = 0;

  for (const displayEl of Array.from(container.querySelectorAll(".katex-display"))) {
    const tex = getTexAnnotation(displayEl);
    if (!tex || !displayEl.parentNode) continue;
    displayEl.parentNode.replaceChild(makeMathMarker(ownerDoc, tex, true), displayEl);
    replacedCount += 1;
  }

  for (const katexEl of Array.from(container.querySelectorAll(".katex"))) {
    if (!container.contains(katexEl) || !katexEl.parentNode) continue;
    const tex = getTexAnnotation(katexEl);
    if (!tex) continue;
    const display = isDisplayMathElement(katexEl);
    katexEl.parentNode.replaceChild(makeMathMarker(ownerDoc, tex, display), katexEl);
    replacedCount += 1;
  }

  for (const mathmlEl of Array.from(container.querySelectorAll(".katex-mathml"))) {
    if (!container.contains(mathmlEl) || !mathmlEl.parentNode) continue;
    const tex = getTexAnnotation(mathmlEl);
    if (!tex) continue;
    const next = mathmlEl.nextElementSibling;
    if (next?.classList?.contains("katex-html")) {
      next.parentNode?.removeChild(next);
    }
    const display = isDisplayMathElement(mathmlEl);
    mathmlEl.parentNode.replaceChild(makeMathMarker(ownerDoc, tex, display), mathmlEl);
    replacedCount += 1;
  }

  if (replacedCount === 0) return null;

  const cleaned = serializeTree(container);
  return cleaned || null;
}

/** True when `node` lives inside an input, textarea, contenteditable, or MathLive `math-field`. */
export function isEditableTarget(node: Node | null): boolean {
  let cursor: Node | null = node;
  while (cursor) {
    if (cursor.nodeType === 1) {
      const el = cursor as HTMLElement;
      const tag = el.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "MATH-FIELD") return true;
      const ce = typeof el.getAttribute === "function" ? el.getAttribute("contenteditable") : null;
      if (el.isContentEditable || ce === "" || ce === "true" || ce === "plaintext-only") return true;
    }
    if (cursor.parentNode) {
      cursor = cursor.parentNode;
    } else if ("host" in cursor && (cursor as ShadowRoot).host) {
      cursor = (cursor as ShadowRoot).host;
    } else {
      cursor = null;
    }
  }
  return false;
}

/**
 * Handle a DOM `copy` event: when a non-editable selection includes KaTeX math,
 * write clean LaTeX (`$...$` / `$$...$$`) as `text/plain` only and leave the
 * live selection and DOM untouched. Returns `true` when it handled the copy.
 */
export function handleMathCopyEvent(
  event: ClipboardEvent,
  doc: Document = document,
  win: Window = window
): boolean {
  if (!event.clipboardData) return false;
  if (isEditableTarget(event.target as Node | null)) return false;

  const selection = win.getSelection?.();
  if (!selection || selection.rangeCount === 0 || selection.isCollapsed) return false;
  if (isEditableTarget(selection.anchorNode) || isEditableTarget(selection.focusNode)) return false;

  const holder = doc.createElement("div");
  for (let i = 0; i < selection.rangeCount; i += 1) {
    const cloned = selection.getRangeAt(i).cloneRange();
    const startMath = enclosingMathContainer(cloned.startContainer);
    if (startMath) cloned.setStartBefore(startMath);
    const endMath = enclosingMathContainer(cloned.endContainer);
    if (endMath) cloned.setEndAfter(endMath);
    holder.appendChild(cloned.cloneContents());
  }

  const cleaned = extractCleanCopyText(holder, doc);
  if (cleaned === null) return false;

  event.clipboardData.setData("text/plain", cleaned);
  event.preventDefault();
  return true;
}
