import { useEffect } from "react";

/** No pointer, key, scroll or touch input for this long: let the display sleep as usual. */
export const SCREEN_WAKE_IDLE_MS = 30 * 60 * 1000;

const INPUT_EVENTS = ["pointerdown", "pointermove", "keydown", "wheel", "scroll", "touchstart"] as const;
/** Bursts of pointermove or scroll restart the idle timer at most this often. */
const IDLE_RESTART_THROTTLE_MS = 1000;

/**
 * Keeps the screen awake (Screen Wake Lock API) while `active` is true, so the question clock is not
 * stopped by the display sleeping. Releases on inactive, unmount and after SCREEN_WAKE_IDLE_MS without
 * input (the next input takes it again). The browser drops the lock when the page is hidden, so it is
 * requested again when the page becomes visible. With no API, or a refused request (Safari or Firefox,
 * an insecure page, low battery), it does nothing and never shows an error. It never touches the timing
 * rules: hidden time still does not count.
 */
export function useScreenWakeLock(active: boolean, idleMs: number = SCREEN_WAKE_IDLE_MS): void {
  useEffect(() => {
    if (!active) return;
    if (typeof navigator === "undefined" || typeof document === "undefined") return;
    const wakeLock = (navigator as Navigator & { wakeLock?: WakeLock }).wakeLock;
    if (!wakeLock || typeof wakeLock.request !== "function") return;

    let cancelled = false;
    let idle = false;
    let pending = false;
    let sentinel: WakeLockSentinel | null = null;
    let idleTimer: ReturnType<typeof setTimeout> | null = null;
    let lastRestart = 0;

    const drop = (s: WakeLockSentinel | null) => {
      if (!s || s.released) return;
      try {
        void Promise.resolve(s.release()).catch(() => {});
      } catch {
        // Nothing to do: the lock is already gone.
      }
    };

    const acquire = async () => {
      if (cancelled || idle || pending) return;
      if (sentinel && !sentinel.released) return;
      if (document.visibilityState === "hidden") return;
      pending = true;
      try {
        const next = await wakeLock.request("screen");
        if (cancelled || idle) {
          drop(next);
          return;
        }
        sentinel = next;
        next.addEventListener?.("release", () => {
          if (sentinel === next) sentinel = null;
        });
      } catch {
        // Refused (battery saver, insecure context, not allowed): keep the current behaviour, silently.
      } finally {
        pending = false;
      }
    };

    const startIdleTimer = () => {
      if (idleTimer !== null) clearTimeout(idleTimer);
      lastRestart = Date.now();
      idleTimer = setTimeout(() => {
        idleTimer = null;
        idle = true;
        const s = sentinel;
        sentinel = null;
        drop(s);
      }, idleMs);
    };

    const handleInput = () => {
      if (cancelled) return;
      if (idle) {
        idle = false;
        startIdleTimer();
        void acquire();
        return;
      }
      if (Date.now() - lastRestart >= IDLE_RESTART_THROTTLE_MS) startIdleTimer();
    };

    const handleVisibility = () => {
      if (document.visibilityState === "visible") void acquire();
    };

    startIdleTimer();
    void acquire();
    document.addEventListener("visibilitychange", handleVisibility);
    for (const name of INPUT_EVENTS) window.addEventListener(name, handleInput, { passive: true, capture: true });

    return () => {
      cancelled = true;
      if (idleTimer !== null) clearTimeout(idleTimer);
      document.removeEventListener("visibilitychange", handleVisibility);
      for (const name of INPUT_EVENTS) window.removeEventListener(name, handleInput, { capture: true });
      const s = sentinel;
      sentinel = null;
      drop(s);
    };
  }, [active, idleMs]);
}
