import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import type { Root } from "react-dom/client";

// Hook checks for the screen wake lock: held while the clock runs, released on pause / unmount / 30 minutes
// idle, taken again on visible or input, and a silent no-op without the API.

const dom = new JSDOM("<!doctype html><html><body><div id='root'></div></body></html>", {
  url: "https://127.0.0.1:3000/math/DRL-MTH-TEST-01",
  pretendToBeVisual: true,
});
const win = dom.window as unknown as Window & typeof globalThis;
Object.assign(globalThis, { window: win, IS_REACT_ACT_ENVIRONMENT: true });
for (const key of ["document", "HTMLElement", "Element", "Node", "Event"] as const) {
  Object.defineProperty(globalThis, key, { configurable: true, value: (win as unknown as Record<string, unknown>)[key] });
}
const navigatorStub: { wakeLock?: unknown; userAgent: string } = { userAgent: "jsdom" };
Object.defineProperty(globalThis, "navigator", { configurable: true, value: navigatorStub });

import { useScreenWakeLock, SCREEN_WAKE_IDLE_MS } from "../src/hooks/useScreenWakeLock";

type CreateRoot = typeof import("react-dom/client").createRoot;
let createRoot: CreateRoot;

class FakeSentinel {
  released = false;
  private listeners: Array<() => void> = [];
  addEventListener(_type: string, fn: () => void) {
    this.listeners.push(fn);
  }
  async release() {
    if (this.released) return;
    this.released = true;
    for (const fn of this.listeners) fn();
  }
}

let requests: FakeSentinel[] = [];
let deferred: Array<() => void> = [];
let holdRequests = false;
let listenerBalance = 0;
const realAdd = win.addEventListener.bind(win);
const realRemove = win.removeEventListener.bind(win);
const INPUT = new Set(["pointerdown", "pointermove", "keydown", "wheel", "scroll", "touchstart"]);
win.addEventListener = ((type: string, ...rest: unknown[]) => {
  if (INPUT.has(type)) listenerBalance += 1;
  return (realAdd as (...a: unknown[]) => void)(type, ...rest);
}) as typeof win.addEventListener;
win.removeEventListener = ((type: string, ...rest: unknown[]) => {
  if (INPUT.has(type)) listenerBalance -= 1;
  return (realRemove as (...a: unknown[]) => void)(type, ...rest);
}) as typeof win.removeEventListener;
let rejectNext = false;
function installApi() {
  navigatorStub.wakeLock = {
    request: async (type: string) => {
      assert.equal(type, "screen");
      if (rejectNext) throw new DOMException("denied", "NotAllowedError");
      const s = new FakeSentinel();
      requests.push(s);
      if (holdRequests) await new Promise<void>((resolve) => deferred.push(resolve));
      return s;
    },
  };
}
const held = () => requests.filter((s) => !s.released).length;
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

function setVisibility(state: "visible" | "hidden") {
  Object.defineProperty(win.document, "visibilityState", { configurable: true, value: state });
}

function Probe({ active, idleMs }: { active: boolean; idleMs?: number }) {
  useScreenWakeLock(active, idleMs);
  return null;
}

let root: Root;
beforeEach(async () => {
  ({ createRoot } = await import("react-dom/client"));
  requests = [];
  deferred = [];
  holdRequests = false;
  listenerBalance = 0;
  rejectNext = false;
  setVisibility("visible");
  installApi();
  root = createRoot(win.document.getElementById("root")!);
});
afterEach(async () => {
  await act(async () => root.unmount());
});

const render = (active: boolean, idleMs?: number) =>
  act(async () => root.render(<Probe active={active} idleMs={idleMs} />));

describe("useScreenWakeLock", () => {
  it("is 30 minutes by default", () => {
    assert.equal(SCREEN_WAKE_IDLE_MS, 30 * 60 * 1000);
  });

  it("requests the lock when active and releases when inactive", async () => {
    await render(true);
    await flush();
    assert.equal(requests.length, 1);
    assert.equal(held(), 1);
    await render(false);
    await flush();
    assert.equal(held(), 0);
  });

  it("does not request while inactive", async () => {
    await render(false);
    await flush();
    assert.equal(requests.length, 0);
  });

  it("releases on unmount", async () => {
    await render(true);
    await flush();
    await act(async () => root.unmount());
    assert.equal(held(), 0);
    root = createRoot(win.document.getElementById("root")!);
  });

  it("requests again when the browser dropped it and the page is visible again", async () => {
    await render(true);
    await flush();
    setVisibility("hidden");
    await requests[0].release();
    win.document.dispatchEvent(new win.Event("visibilitychange"));
    await flush();
    assert.equal(requests.length, 1, "no request while hidden");
    setVisibility("visible");
    win.document.dispatchEvent(new win.Event("visibilitychange"));
    await flush();
    assert.equal(requests.length, 2);
    assert.equal(held(), 1);
  });

  it("releases after the idle limit and takes the lock again on the next input", async () => {
    await render(true, 40);
    await flush();
    assert.equal(held(), 1);
    await act(async () => { await new Promise((r) => setTimeout(r, 90)); });
    assert.equal(held(), 0, "idle: lock released");
    win.dispatchEvent(new win.Event("keydown"));
    await flush();
    assert.equal(held(), 1, "input: lock back");
    assert.equal(requests.length, 2);
  });

  it("input before the limit keeps the idle clock from firing", async () => {
    await render(true, 120);
    await flush();
    await act(async () => { await new Promise((r) => setTimeout(r, 70)); });
    win.dispatchEvent(new win.Event("pointerdown")); // throttled restart is allowed to be skipped
    await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
    assert.equal(held(), 1, "still held before the limit");
  });

  it("stays silent and does nothing when the request is refused", async () => {
    rejectNext = true;
    await render(true);
    await flush();
    assert.equal(requests.length, 0);
    rejectNext = false;
    await render(false);
  });

  it("is a no-op without the API", async () => {
    delete navigatorStub.wakeLock;
    await render(true);
    await flush();
    assert.equal(requests.length, 0);
    await render(false);
  });

  it("a request that resolves after deactivation holds nothing", async () => {
    holdRequests = true;
    await render(true);
    await flush();
    assert.equal(requests.length, 1);
    await render(false);
    await act(async () => { deferred.forEach((resolve) => resolve()); });
    await flush();
    assert.equal(held(), 0, "late sentinel is released");
    assert.equal(listenerBalance, 0);
  });

  it("rapid on/off toggles end with no sentinel and no leaked listeners", async () => {
    holdRequests = true;
    for (let i = 0; i < 4; i += 1) {
      await render(true);
      await render(false);
    }
    await act(async () => { deferred.forEach((resolve) => resolve()); });
    await flush();
    assert.equal(held(), 0);
    assert.equal(listenerBalance, 0);
    holdRequests = false;
    await render(true);
    await flush();
    assert.equal(held(), 1, "a fresh activation still works");
    await render(false);
    await flush();
    assert.equal(held(), 0);
    assert.equal(listenerBalance, 0);
  });

  it("unmount while a request is pending releases it when it lands", async () => {
    holdRequests = true;
    await render(true);
    await flush();
    await act(async () => root.unmount());
    await act(async () => { deferred.forEach((resolve) => resolve()); });
    await flush();
    assert.equal(held(), 0);
    assert.equal(listenerBalance, 0);
    root = createRoot(win.document.getElementById("root")!);
  });
});
