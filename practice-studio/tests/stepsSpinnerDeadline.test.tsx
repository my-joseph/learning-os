import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { executeSaveAndRevealDetailed } from "../src/hooks/useDrill";
import { withDeadline } from "../src/lib/revealClient";
import { delayRoute } from "./helpers/lateCommit";
import type { DrillDocument } from "../src/types/drill";

function doc(): DrillDocument {
  return {
    drillId: "DRL-MTH-TEST-01",
    problems: [{ id: "Q01", state: { cycleStartedAt: "2026-12-05T10:00:00.000Z" } }],
  } as unknown as DrillDocument;
}

describe("Steps spinner always ends (aad5fd)", () => {
  it("1. a hung save cannot hold the steps fetch forever", async () => {
    const hungSave = () => new Promise<boolean>(() => {});
    const reveal = delayRoute((async () => new Response("{}", { status: 200 })) as typeof fetch);
    const out = await Promise.race([
      executeSaveAndRevealDetailed(doc(), "Q01", ["steps"], reveal.fetch, hungSave, 30),
      new Promise<"stuck">((r) => setTimeout(() => r("stuck"), 500)),
    ]);
    assert.notEqual(out, "stuck", "spinner would spin forever");
    assert.equal((out as { timedOut: boolean }).timedOut, true);
    assert.ok((out as { errors: Record<string, string> }).errors.steps, "retry error is shown");
  });

  it("2. withDeadline resolves with the fallback when the work never settles", async () => {
    const v = await withDeadline(new Promise<string>(() => {}), 20, "late");
    assert.equal(v, "late");
    assert.equal(await withDeadline(Promise.resolve("ok"), 20, "late"), "ok");
  });

  it("3. a rejecting task passes through withDeadline", async () => {
    await assert.rejects(withDeadline(Promise.reject(new Error("x")), 20, "late"), /x/);
  });

  it("4. every assist reveal path is wrapped in the overall ceiling", async () => {
    const fs = await import("node:fs");
    for (const f of ["src/hooks/useDrill.ts", "src/components/review/DailyReviewPage.tsx"]) {
      const src = fs.readFileSync(f, "utf8");
      assert.match(src, /withDeadline\(run\(\)[^;]*REVEAL_TOTAL_TIMEOUT_MS/, f);
    }
  });
});
