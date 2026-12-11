import type { ReviewChannel } from "./reviewRows";

/** Review practice lives on the practice page: `/english/practice?review=reading|writing`. Anything else is ignored. */
export const reviewHref = (channel: ReviewChannel) => `/english/practice?review=${channel}`;

export function parseReviewParam(value: unknown): ReviewChannel | undefined {
  return value === "reading" || value === "writing" ? value : undefined;
}
