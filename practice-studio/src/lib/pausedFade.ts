/**
 * Paused question: the question text (prompt, examples, constraints, figure) dims so a stopped clock is
 * hard to miss. The timer row, the Pause/Resume button and every answer input stay at full strength.
 * Tokens only: `opacity-subtle` (0.4), `duration-panel` (200 ms); no transition under reduced motion.
 */
export const PAUSED_FADE_CLASS = "opacity-subtle";
const FADE_MOTION = "transition-opacity duration-panel ease-standard motion-reduce:transition-none";

/** Fade only an open question: a clock stopped by a correct answer or Skip (`done`) never fades. */
export function shouldFadeQuestion(paused: boolean, done: boolean): boolean {
  return paused && !done;
}

export function pausedFadeClass(paused: boolean | undefined): string {
  return paused ? `${FADE_MOTION} ${PAUSED_FADE_CLASS}` : FADE_MOTION;
}
