import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { buildQueue, feedbackFor, requeueMissed, timeUp, type QueueEntry } from "../src/lib/english/words/sessionModel";
import { getDeviceId, IDLE_MS, ItemTimer, makeToken } from "../src/lib/english/words/timing";
import type { WordPlan } from "../src/lib/english/words/types";

const id = (c: string) => `w_${c.repeat(16)}`;
const item = (c: string) => `i_${c.repeat(16)}`;

function plan(over: Partial<WordPlan> = {}): WordPlan {
  return {
    state: "ok", today: "2030-01-01", caps: { maxDueItems: 12, maxNewPerDay: 2, newToday: 0, minutes: 10 },
    due: Array.from({ length: 15 }, (_, n) => ({ wordId: id(n.toString(16)), itemId: item(n.toString(16)) })),
    new: [{ wordId: id("a") }, { wordId: id("b") }, { wordId: id("c") }],
    speed: { eligible: 1, ready: [{ wordId: id("d"), itemId: item("d") }], calibrationTrials: 0, calibrationNeeded: 3 },
    ...over,
  };
}

describe("My words session model", () => {
  it("keeps the caps: at most 12 due items and the new words that fit today", () => {
    const { retrieval, speed } = buildQueue(plan());
    assert.equal(retrieval.filter((entry) => entry.mode === "due").length, 12);
    assert.equal(retrieval.filter((entry) => entry.mode === "new").length, 2);
    assert.equal(speed.length, 1);
    const room = buildQueue(plan({ caps: { maxDueItems: 12, maxNewPerDay: 2, newToday: 1, minutes: 10 } }));
    assert.equal(room.retrieval.filter((entry) => entry.mode === "new").length, 1);
  });

  it("puts due recall first, then new words, with the speed round kept apart", () => {
    const { retrieval, speed } = buildQueue(plan());
    const modes = retrieval.map((entry) => entry.mode);
    assert.deepEqual(modes, [...Array(12).fill("due"), "new", "new"]);
    assert.ok(speed.every((entry) => entry.mode === "speed"));
    assert.equal(new Set(retrieval.map((entry) => entry.id)).size, retrieval.length);
  });

  it("requeues a missed due item once, a few steps later, and never a retest, new word or speed trial", () => {
    const queue: QueueEntry[] = Array.from({ length: 6 }, (_, n) => ({ id: `due-${n}`, mode: "due", wordId: id("1"), itemId: item(String(n)) }));
    const next = requeueMissed(queue, 0);
    assert.equal(next.length, 7);
    assert.equal(next[4].retest, true);
    assert.equal(next[4].itemId, queue[0].itemId);
    assert.equal(requeueMissed(next, 4).length, 7, "a retest does not come back again");
    const short = requeueMissed(queue.slice(0, 2), 1);
    assert.equal(short.at(-1)?.retest, true, "near the end it goes to the end");
    assert.equal(requeueMissed([{ id: "n", mode: "new", wordId: id("1") }], 0).length, 1);
    assert.equal(requeueMissed([{ id: "s", mode: "speed", wordId: id("1"), itemId: item("1") }], 0).length, 1);
  });

  it("flags the time box at about 10 minutes", () => {
    assert.equal(timeUp(0, 9 * 60_000, 10), false);
    assert.equal(timeUp(0, 10 * 60_000, 10), true);
  });

  it("words every result with a text label, so status never rests on colour", () => {
    const results = ["correct", "spelling_slip", "valid_alternative", "wrong"] as const;
    for (const result of results) {
      const feedback = feedbackFor(result, "zorbant", "due", true);
      assert.ok(feedback.label.length > 0 && feedback.message.length > 0);
      assert.ok(feedback.message.toLowerCase().startsWith(result === "spelling_slip" ? "almost" : result === "valid_alternative" ? "that works" : result === "wrong" ? "not this time" : "correct"), "the message names the status");
    }
    assert.match(feedbackFor("spelling_slip", undefined, "due", false).message, /check the spelling/i);
    assert.match(feedbackFor("valid_alternative", "zorbant", "due", false).message, /That works too\. The word to practise is “zorbant”/);
    assert.match(feedbackFor("wrong", "zorbant", "due", true).message, /zorbant.*come back later/);
    assert.doesNotMatch(feedbackFor("wrong", "zorbant", "due", false).message, /come back later/);
  });

  it("never shows a failure in the speed round", () => {
    const missed = feedbackFor("wrong", "zorbant", "speed", false);
    assert.equal(missed.tone, "neutral");
    assert.doesNotMatch(`${missed.label} ${missed.message}`, /wrong|fail|incorrect/i);
  });
});

describe("My words timing", () => {
  it("measures the first keystroke as latency and the whole item as total time", () => {
    let now = 1000;
    const timer = new ItemTimer(() => now);
    now = 1800; timer.keystroke();
    now = 2500; timer.keystroke();
    now = 4000;
    assert.deepEqual(timer.finish(), { latencyMs: 800, totalMs: 3000, idle: false, tabSwitch: false });
  });

  it("has no latency when nothing was typed (a choice item)", () => {
    let now = 0;
    const timer = new ItemTimer(() => now);
    now = 500; timer.activity();
    now = 900;
    assert.equal(timer.finish().latencyMs, null);
  });

  it("flags a tab switch and a long pause", () => {
    let now = 0;
    const timer = new ItemTimer(() => now);
    timer.hidden();
    now = IDLE_MS + 1; timer.keystroke();
    const out = timer.finish();
    assert.equal(out.tabSwitch, true);
    assert.equal(out.idle, true);
  });

  it("makes random opaque tokens and a stable local device id", () => {
    assert.match(makeToken(), /^[A-Za-z0-9_-]{8,64}$/);
    assert.notEqual(makeToken(), makeToken());
    const store = new Map<string, string>();
    const storage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) };
    const first = getDeviceId(storage);
    assert.match(first, /^d_[0-9a-f]{16}$/);
    assert.equal(getDeviceId(storage), first);
    store.set("learningos.english.device", "laptop");
    assert.match(getDeviceId(storage), /^d_[0-9a-f]{16}$/);
    assert.match(getDeviceId(null), /^d_[0-9a-f]{16}$/);
  });
});
