import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { delayRoute } from "./helpers/lateCommit";

describe("delayRoute", () => {
  it("withholds the response, then commits the same request on deliver", async () => {
    const commits: string[] = [];
    const route: typeof fetch = async (_input, init) => {
      commits.push(String(init?.body));
      return new Response("{}", { status: 200 });
    };
    const delayed = delayRoute(route);
    let settled = false;
    void delayed.fetch("/x", { method: "POST", body: '{"a":1}' }).then(() => { settled = true; });
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(settled, false);
    assert.deepEqual(commits, []);
    assert.equal(delayed.body(), '{"a":1}');
    const res = await delayed.deliver();
    assert.equal(res.status, 200);
    assert.deepEqual(commits, ['{"a":1}']);
  });

  it("refuses to deliver when no request was issued", () => {
    assert.throws(() => delayRoute((async () => new Response()) as typeof fetch).deliver());
  });
});
