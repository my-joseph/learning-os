/**
 * Client-side timing for one word item. Latency is the time from showing the item to the FIRST keystroke (the speed
 * measure); total time is secondary and stays on the page (the record has no field for it). A tab or window switch and
 * a long pause both flag the trial, which the engine then discards; the flags never change a stage.
 */
export const IDLE_MS = 30_000;

export interface ItemTiming {
  latencyMs: number | null;
  totalMs: number;
  idle: boolean;
  tabSwitch: boolean;
}

export class ItemTimer {
  private readonly now: () => number;
  private startedAt: number;
  private lastEvent: number;
  private firstKeyAt: number | null = null;
  private idle = false;
  private tabSwitch = false;

  constructor(now: () => number = () => Date.now()) {
    this.now = now;
    this.startedAt = this.lastEvent = now();
  }

  private mark(): number {
    const at = this.now();
    if (at - this.lastEvent > IDLE_MS) this.idle = true;
    this.lastEvent = at;
    return at;
  }

  /** Any pointer, focus or key activity on the item. */
  activity(): void {
    this.mark();
  }

  /** A typed character. Only the first one sets the latency. */
  keystroke(): void {
    const at = this.mark();
    if (this.firstKeyAt === null) this.firstKeyAt = at;
  }

  /** The tab was hidden or the window lost focus while the item was open. */
  hidden(): void {
    this.tabSwitch = true;
  }

  finish(): ItemTiming {
    const at = this.mark();
    return {
      latencyMs: this.firstKeyAt === null ? null : Math.max(0, Math.round(this.firstKeyAt - this.startedAt)),
      totalMs: Math.max(0, Math.round(at - this.startedAt)),
      idle: this.idle,
      tabSwitch: this.tabSwitch,
    };
  }
}

const HEX = "0123456789abcdef";

function randomHex(length: number): string {
  const bytes = new Uint8Array(length);
  globalThis.crypto.getRandomValues(bytes);
  return Array.from(bytes, (byte) => HEX[byte % 16]).join("");
}

/** A random opaque token for a session or an attempt (8-64 characters from [A-Za-z0-9_-]). */
export function makeToken(): string {
  return `t${randomHex(24)}`;
}

export const DEVICE_STORAGE_KEY = "learningos.english.device";

/** A random local device id (d_ + 16 hex). Stored in this browser only; derived from nothing about the device. */
export function getDeviceId(storage: Pick<Storage, "getItem" | "setItem"> | null): string {
  const stored = storage?.getItem(DEVICE_STORAGE_KEY);
  if (stored && /^d_[0-9a-f]{16}$/.test(stored)) return stored;
  const id = `d_${randomHex(16)}`;
  try {
    storage?.setItem(DEVICE_STORAGE_KEY, id);
  } catch {
    // Storage blocked: the id lasts for this page only, and calibration is asked again next time.
  }
  return id;
}

export const CALIBRATION_WORDS = ["window", "garden", "market", "bridge", "pocket"] as const;
