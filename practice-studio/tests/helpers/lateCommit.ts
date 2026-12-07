import assert from "node:assert/strict";

/**
 * Late-commit fault injection for Studio write routes ("server committed, response lost or late").
 *
 * `delayRoute(route)` returns a `fetch` stand-in that records the request and never answers, so the
 * client deadline fires while the transport still "holds" it. `deliver()` later runs the real route
 * with that exact request, which commits the write. Model these three scenarios:
 *   1. Write commits, response withheld past the client deadline, client retries.
 *   2. The held request is delivered after a Reset.
 *   3. The held request is delivered after the item is reopened.
 * The Python counterpart for Notion writes is tests/_notion_fault_sim.py (commit-then-fail fake).
 */
export function delayRoute(route: typeof fetch) {
  let request: Parameters<typeof fetch> | undefined;
  return {
    fetch: ((...args: Parameters<typeof fetch>) => {
      request = args;
      // The client deadline expires while the transport still holds the request.
      return new Promise<Response>(() => {});
    }) as typeof fetch,
    body: () => String(request?.[1]?.body),
    deliver: () => {
      assert.ok(request, "The timed-out action must have issued its request");
      return route(...request);
    },
  };
}
