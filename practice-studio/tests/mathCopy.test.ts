import assert from "node:assert/strict";
import { describe, it } from "node:test";
import katex from "katex";
import { JSDOM } from "jsdom";
import { GHOST_CLASS, buildGhost, buildWorkGhosts } from "../src/lib/stepGhost";
import { extractCleanCopyText, handleMathCopyEvent, stripGhostMarkup } from "../src/lib/mathCopy";

function renderFormula(latex: string, displayMode: boolean, allowGhost = false): string {
  return katex.renderToString(latex, {
    displayMode,
    throwOnError: true,
    strict: "ignore",
    trust: allowGhost
      ? (ctx: { command?: string; class?: string }) => ctx.command === "\\htmlClass" && ctx.class === GHOST_CLASS
      : undefined,
  });
}

function makeDom(bodyHtml: string) {
  const dom = new JSDOM(`<!doctype html><html><body>${bodyHtml}</body></html>`);
  return { dom, doc: dom.window.document, win: dom.window as unknown as Window };
}

function dispatchCopy(doc: Document, win: Window, target: Node | null) {
  const store: Record<string, string> = {};
  let defaultPrevented = false;
  const event = {
    target,
    clipboardData: {
      setData(type: string, value: string) {
        store[type] = value;
      },
    },
    preventDefault() {
      defaultPrevented = true;
    },
  } as unknown as ClipboardEvent;
  const handled = handleMathCopyEvent(event, doc, win);
  return { handled, defaultPrevented, store };
}

describe("mathCopy", () => {
  it("1. copies a single display MathBlock equation as $$...$$", () => {
    const tex = "3w + 3iz = -18 + 24i";
    const { doc, win } = makeDom(`<div id="wrap">${renderFormula(tex, true)}</div>`);
    const wrap = doc.getElementById("wrap")!;
    const range = doc.createRange();
    range.selectNodeContents(wrap);
    const sel = win.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);

    const { handled, defaultPrevented, store } = dispatchCopy(doc, win, wrap);
    assert.equal(handled, true);
    assert.equal(defaultPrevented, true);
    assert.equal(store["text/plain"], `$$${tex}$$`);
  });

  it("2. unwraps GhostMath work lines cleanly with conjugate \\bar{z}", () => {
    const work = buildWorkGhosts(["(3w + 3iz) - (3w - \\bar{z}) = (-18 + 24i) - (-19 + 5i)"]);
    assert.equal(work.length, 1);
    const { doc, win } = makeDom(
      `<div id="ghost" data-step-ghost class="step-ghost-line">${renderFormula(work[0].latex, true, true)}</div>`
    );
    const el = doc.getElementById("ghost")!;
    const range = doc.createRange();
    range.selectNodeContents(el);
    const sel = win.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);

    const { handled, store } = dispatchCopy(doc, win, el);
    assert.equal(handled, true);
    assert.equal(store["text/plain"], "$$(3w + 3iz) - (3w - \\bar{z}) = (-18 + 24i) - (-19 + 5i)$$");
    assert.ok(!store["text/plain"].includes("\\htmlClass"));
    assert.ok(!store["text/plain"].includes("\n"));
  });

  it("3. unwraps multi-segment GhostMath op markup and nested braces cleanly", () => {
    const op = buildGhost("3x - y = 19", "×3");
    assert.ok(op);
    assert.equal(
      stripGhostMarkup("\\htmlClass{step-ghost}{\\frac{56}{8} + \\bar{z}}"),
      "\\frac{56}{8} + \\bar{z}"
    );
    const { doc, win } = makeDom(
      `<div id="op" data-step-ghost class="step-ghost-line">${renderFormula(op.latex, true, true)}</div>`
    );
    const el = doc.getElementById("op")!;
    const range = doc.createRange();
    range.selectNodeContents(el);
    const sel = win.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);

    const { handled, store } = dispatchCopy(doc, win, el);
    assert.equal(handled, true);
    assert.equal(store["text/plain"], "$$(3x - y) \\times 3 = 19 \\times 3$$");
  });

  it("4. keeps inline prose + $...$ math on one clean line", () => {
    const html = `<div id="prose"><p>Step 1: Multiply <span class="inline-math">${renderFormula(
      "w + iz = -6 + 8i",
      false
    )}</span> by <span class="inline-math">${renderFormula("3", false)}</span> so the <span class="inline-math">${renderFormula(
      "w",
      false
    )}</span> terms match.</p></div>`;
    const { doc, win } = makeDom(html);
    const prose = doc.getElementById("prose")!;
    const range = doc.createRange();
    range.selectNodeContents(prose);
    const sel = win.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);

    const { handled, store } = dispatchCopy(doc, win, prose);
    assert.equal(handled, true);
    assert.equal(store["text/plain"], "Step 1: Multiply $w + iz = -6 + 8i$ by $3$ so the $w$ terms match.");
  });

  it("5. separates stacked step header, op ghost, work lines, and result with newlines", () => {
    const op = buildGhost("3x - y = 19", "×3")!;
    const work = buildWorkGhosts(["3(3x) - 3(y) = 3(19)", "3 \\cdot 3x - 3 \\cdot y = 57"]);
    const html = `
      <div id="step" class="step-row">
        <div>
          <span>Step 9:</span>
          <div class="inline"><p>Multiply <span class="inline-math">${renderFormula("3x - y = 19", false)}</span> by <span class="inline-math">${renderFormula("3", false)}</span>.</p></div>
        </div>
        <div class="card">
          <div data-step-ghost class="step-ghost-line">${renderFormula(op.latex, true, true)}</div>
          <div data-step-ghost class="step-ghost-line">${renderFormula(work[0].latex, true, true)}</div>
          <div data-step-ghost class="step-ghost-line">${renderFormula(work[1].latex, true, true)}</div>
          <div>${renderFormula("9x - 3y = 57", true)}</div>
        </div>
      </div>
    `;
    const { doc, win } = makeDom(html);
    const step = doc.getElementById("step")!;
    const range = doc.createRange();
    range.selectNodeContents(step);
    const sel = win.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);

    const { handled, store } = dispatchCopy(doc, win, step);
    assert.equal(handled, true);
    assert.equal(
      store["text/plain"],
      [
        "Step 9:",
        "Multiply $3x - y = 19$ by $3$.",
        "$$(3x - y) \\times 3 = 19 \\times 3$$",
        "$$3(3x) - 3(y) = 3(19)$$",
        "$$3 \\cdot 3x - 3 \\cdot y = 57$$",
        "$$9x - 3y = 57$$",
      ].join("\n")
    );
  });

  it("6. expands partial selection inside .katex-html without mutating the live Range", () => {
    const html = `<div id="card">${renderFormula("3w - \\bar{z} = -19 + 5i", true)}</div>`;
    const { doc, win } = makeDom(html);
    const visual = doc.querySelector(".katex-html")!;
    const textNodes: Text[] = [];
    const walker = doc.createTreeWalker(visual, 4);
    while (walker.nextNode()) textNodes.push(walker.currentNode as Text);
    assert.ok(textNodes.length >= 2);

    const startNode = textNodes[0];
    const endNode = textNodes[textNodes.length - 1];
    const range = doc.createRange();
    range.setStart(startNode, 0);
    range.setEnd(endNode, endNode.nodeValue?.length ?? 0);
    const sel = win.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);

    const origStart = range.startContainer;
    const origStartOffset = range.startOffset;
    const origEnd = range.endContainer;
    const origEndOffset = range.endOffset;

    const { handled, store } = dispatchCopy(doc, win, visual);
    assert.equal(handled, true);
    assert.equal(store["text/plain"], "$$3w - \\bar{z} = -19 + 5i$$");
    assert.equal(range.startContainer, origStart);
    assert.equal(range.startOffset, origStartOffset);
    assert.equal(range.endContainer, origEnd);
    assert.equal(range.endOffset, origEndOffset);
  });

  it("7. ignores non-math plain text and code selections", () => {
    const { doc, win } = makeDom(`<pre id="code">const sum = a + b;</pre>`);
    const code = doc.getElementById("code")!;
    const range = doc.createRange();
    range.selectNodeContents(code);
    const sel = win.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);

    const { handled, defaultPrevented, store } = dispatchCopy(doc, win, code);
    assert.equal(handled, false);
    assert.equal(defaultPrevented, false);
    assert.equal(store["text/plain"], undefined);
  });

  it("8. ignores editable inputs, textareas, contenteditable, and math-field", () => {
    for (const html of [
      `<input id="t" value="x+1" />`,
      `<textarea id="t">x+1</textarea>`,
      `<div id="t" contenteditable="true">${renderFormula("x+1", false)}</div>`,
      `<math-field id="t">${renderFormula("x+1", false)}</math-field>`,
    ]) {
      const { doc, win } = makeDom(html);
      const target = doc.getElementById("t")!;
      const range = doc.createRange();
      range.selectNodeContents(target.firstChild ? target : doc.body);
      const sel = win.getSelection()!;
      sel.removeAllRanges();
      sel.addRange(range);

      const { handled, defaultPrevented } = dispatchCopy(doc, win, target);
      assert.equal(handled, false, html);
      assert.equal(defaultPrevented, false, html);
    }
  });

  it("9. sets text/plain ONLY and never writes broken KaTeX markup to text/html", () => {
    const { doc, win } = makeDom(`<div id="m">${renderFormula("x^2 + y^2 = r^2", true)}</div>`);
    const el = doc.getElementById("m")!;
    const range = doc.createRange();
    range.selectNodeContents(el);
    const sel = win.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);

    const { handled, store } = dispatchCopy(doc, win, el);
    assert.equal(handled, true);
    assert.deepEqual(Object.keys(store), ["text/plain"]);
    assert.equal(store["text/html"], undefined);
  });

  it("10. keeps live .katex-mathml untouched in the DOM for screen readers", () => {
    const { doc, win } = makeDom(`<div id="m">${renderFormula("x = 7", true)}</div>`);
    const el = doc.getElementById("m")!;
    const beforeHtml = el.innerHTML;
    assert.ok(el.querySelector(".katex-mathml annotation"));
    assert.equal(extractCleanCopyText(el, doc), "$$x = 7$$");

    const range = doc.createRange();
    range.selectNodeContents(el);
    const sel = win.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);
    dispatchCopy(doc, win, el);

    assert.equal(el.innerHTML, beforeHtml);
    assert.ok(el.querySelector(".katex-mathml"));
  });
});
