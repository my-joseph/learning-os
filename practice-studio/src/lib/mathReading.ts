export const MAX_MATH_READING_INPUT_LENGTH = 200;
export const MAX_ENGLISH_READING_LENGTH = 800;

export type MathReadingStatus = "match" | "mismatch" | "unsupported";

export function isMathReadingStatus(value: unknown): value is MathReadingStatus {
  return value === "match" || value === "mismatch" || value === "unsupported";
}
