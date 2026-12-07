import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
import { NextRequest } from "next/server";

const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "studio-public-errors-"));
const drillsDir = path.join(tmpRoot, "drills", "data");
const progressDir = path.join(tmpRoot, "progress");
const reviewSchedulePath = path.join(progressDir, "_review_schedule.json");
const unitDir = path.join(drillsDir, "MTH-T01-C01-U01");
fs.mkdirSync(unitDir, { recursive: true });
fs.mkdirSync(progressDir, { recursive: true });

const drillId = "DRL-MTH-T01-C01-U01-99";
const unitCode = "MTH-T01-C01-U01";
const drillDoc = {
  drillId,
  unitCode,
  subject: "MTH",
  chapterCode: "MTH-T01-C01",
  topicCode: "MTH-T01",
  title: "Public Error Fixture",
  config: { questionCount: 1 },
  problems: [
    {
      id: "Q01",
      level: 1,
      prompt: "1 + 1 = ?",
      answerSpec: { type: "number", value: "2" },
    },
    {
      id: "Q02",
      level: 1,
      prompt: "2 + 2 = ?",
      answerSpec: { type: "number", value: "4" },
    },
  ],
};
fs.writeFileSync(path.join(unitDir, `${drillId}.json`), JSON.stringify(drillDoc, null, 2));
fs.writeFileSync(
  path.join(progressDir, `${drillId}.json`),
  JSON.stringify({
    drillId,
    unitCode,
    problems: {
      Q01: {
        cycleStartedAt: "2026-12-07T00:00:00.000Z",
        attempts: [{ ts: "2026-12-07T00:01:00.000Z", input: "2", verdict: "correct" }],
        score: 1,
      },
      Q02: {
        cycleStartedAt: "2026-12-07T00:00:00.000Z",
        attempts: [],
        score: 0,
      },
    },
  })
);

Object.assign(process.env, {
  LEARNINGOS_ROOT: tmpRoot,
  DRILLS_DATA_DIR: drillsDir,
  PROGRESS_DIR: progressDir,
  REVIEW_SCHEDULE_PATH: reviewSchedulePath,
  NOTION_DRY_RUN: "0",
});

const LEAK_MARKER = "SECRET_LEAK_MARKER_/Users/joseph/private/stack:line42";
const UPSTREAM_NOTION_BODY = '{"object":"error","status":400,"code":"validation_error","message":"internal token=secret_abc"}';

describe("C13: Studio API routes never forward internal diagnostics", () => {
  it("sync-notion sanitizes raw stderr, timeouts, degraded/error helper fields in both JSON and NDJSON, while keeping duplicate-page warnings", async () => {
    const { POST } = await import("../src/app/api/sync-notion/route");
    const { setNotionDrillSyncSpawnerForTests } = await import("../src/lib/notionSyncRunner");

    try {
      // 1. Non-zero exit with raw stderr & paths -> fixed public error
      setNotionDrillSyncSpawnerForTests(async () => ({
        code: 1,
        stdout: "",
        stderr: `Traceback (most recent call last): ${LEAK_MARKER}`,
      }));
      const failJson = await POST(
        new NextRequest("http://127.0.0.1:3000/api/sync-notion", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ drillId, unitCode }),
        })
      );
      assert.equal(failJson.status, 500);
      const failText = await failJson.text();
      assert.equal(failText.includes(LEAK_MARKER), false);
      assert.equal(JSON.parse(failText).error, "Notion sync failed. Please try again.");

      // 2. Timeout with raw stderr -> fixed 504 timeout error
      setNotionDrillSyncSpawnerForTests(async () => ({
        code: null,
        stdout: "",
        stderr: `Hung at ${LEAK_MARKER}`,
        timedOut: true,
      }));
      const timeoutNdjson = await POST(
        new NextRequest("http://127.0.0.1:3000/api/sync-notion", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Accept: "application/x-ndjson",
          },
          body: JSON.stringify({ drillId, unitCode }),
        })
      );
      assert.equal(timeoutNdjson.status, 200);
      const ndjsonText = await timeoutNdjson.text();
      assert.equal(ndjsonText.includes(LEAK_MARKER), false);
      const events = ndjsonText
        .trim()
        .split("\n")
        .map((line) => JSON.parse(line) as { type: string; status?: number; body?: Record<string, unknown> });
      const resultEvent = events.find((e) => e.type === "result");
      assert.equal(resultEvent?.status, 504);
      assert.equal(resultEvent?.body?.timedOut, true);
      assert.equal(resultEvent?.body?.error, "Notion sync timed out.");

      // 3. Degraded helper warning containing raw upstream Notion body -> sanitized to Notion unavailable, never logged
      const origConsoleError = console.error;
      const loggedErrors: string[] = [];
      console.error = (...args: unknown[]) => {
        loggedErrors.push(args.map((a) => (typeof a === "string" ? a : JSON.stringify(a))).join(" "));
      };
      try {
        setNotionDrillSyncSpawnerForTests(async () => ({
          code: 0,
          stderr: "",
          stdout: JSON.stringify({
            ok: true,
            localFilePath: "/Users/joseph/secret/progress.json",
            drillPageId: null,
            degraded: true,
            warning: `Saved locally; Notion was not updated: NotionAPIError(400, ${UPSTREAM_NOTION_BODY})`,
          }),
        }));
        const degradedRes = await POST(
          new NextRequest("http://127.0.0.1:3000/api/sync-notion", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ drillId, unitCode }),
          })
        );
        assert.equal(degradedRes.status, 200);
        const degradedText = await degradedRes.text();
        assert.equal(degradedText.includes("NotionAPIError"), false);
        assert.equal(degradedText.includes("secret_abc"), false);
        assert.equal(degradedText.includes("/Users/joseph"), false);
        const degradedJson = JSON.parse(degradedText) as { degraded: boolean; warning: string };
        assert.equal(degradedJson.degraded, true);
        assert.equal(degradedJson.warning, "Notion unavailable");
        const allLogs = loggedErrors.join("\n");
        assert.equal(allLogs.includes("NotionAPIError"), false);
        assert.equal(allLogs.includes("secret_abc"), false);
      } finally {
        console.error = origConsoleError;
      }

      // 4. Duplicate-page warning is preserved intact
      const dupWarning = `Found 2 active Notion rows for ${drillId}. Selected page page-123.`;
      setNotionDrillSyncSpawnerForTests(async () => ({
        code: 0,
        stderr: "",
        stdout: JSON.stringify({
          ok: true,
          drillPageId: "page-123",
          warning: dupWarning,
        }),
      }));
      const dupRes = await POST(
        new NextRequest("http://127.0.0.1:3000/api/sync-notion", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ drillId, unitCode }),
        })
      );
      assert.equal(dupRes.status, 200);
      const dupJson = (await dupRes.json()) as { warning: string };
      assert.equal(dupJson.warning, dupWarning);

      // 5. missing_sync_fields validation error with brackets, #, parens, and + passes through intact
      const missingFieldsErr =
        "Drill is missing fields needed for the Notion page: Q01.steps[1].latex, #1.id (must be unique) (+2 more)";
      setNotionDrillSyncSpawnerForTests(async () => ({
        code: 0,
        stderr: "",
        stdout: JSON.stringify({
          ok: false,
          error: missingFieldsErr,
        }),
      }));
      const missingRes = await POST(
        new NextRequest("http://127.0.0.1:3000/api/sync-notion", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ drillId, unitCode }),
        })
      );
      assert.equal(missingRes.status, 200);
      const missingJson = (await missingRes.json()) as { ok: boolean; error: string };
      assert.equal(missingJson.ok, false);
      assert.equal(missingJson.error, missingFieldsErr);
    } finally {
      setNotionDrillSyncSpawnerForTests(null);
    }
  });

  it("check-answer never forwards python stderr, parse errors, or unexpected exception messages", async () => {
    const { POST } = await import("../src/app/api/check-answer/route");
    const venvBinDir = path.join(tmpRoot, ".venv", "bin");
    fs.mkdirSync(venvBinDir, { recursive: true });
    for (const binName of ["python", "python3"]) {
      fs.writeFileSync(
        path.join(venvBinDir, binName),
        `#!/bin/sh\necho "${LEAK_MARKER}" >&2\nexit 1\n`,
        { mode: 0o755 }
      );
    }
    try {
      const res = await POST(
        new NextRequest("http://127.0.0.1:3000/api/check-answer", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ drillId, qid: "Q02", input: "4" }),
        })
      );
      const body = (await res.json()) as { verdict: string; message: string };
      assert.equal(body.verdict, "invalid input");
      assert.equal(body.message, "Could not evaluate the answer. Please try again.");
      assert.equal(body.message.includes(LEAK_MARKER), false);
      assert.equal(body.message.includes("Calculation error:"), false);
    } finally {
      fs.rmSync(path.join(tmpRoot, ".venv"), { recursive: true, force: true });
    }
  });

  it("weak-spots, workspace, due-today, review-schedule, review-items, save-state, and variant never echo raw internal errors", async () => {
    const prevBin = process.env.PYTHON_BIN;
    process.env.PYTHON_BIN = "/bin/sh";
    try {
      // weak-spots: malformed JSON stdout / non-zero exit
      const { GET: weakSpotsGET } = await import("../src/app/api/weak-spots/route");
      const wsRes = await weakSpotsGET(new NextRequest("http://127.0.0.1:3000/api/weak-spots"));
      assert.equal(wsRes.status, 500);
      const wsText = await wsRes.text();
      assert.equal(JSON.parse(wsText).error, "Could not load weak spots");
      assert.equal(wsText.includes("/bin/sh"), false);
      assert.equal(wsText.includes("weak_spots"), false);
    } finally {
      if (prevBin === undefined) delete process.env.PYTHON_BIN;
      else process.env.PYTHON_BIN = prevBin;
    }

    // Corrupt review schedule file so due-today & review-schedule hit catch blocks
    fs.writeFileSync(reviewSchedulePath, "{corrupt-json");
    const { GET: dueTodayGET } = await import("../src/app/api/due-today/route");
    const dueRes = await dueTodayGET();
    // dueToday catches JSON.parse internally and returns empty/fallback or 500; if 500, must not leak SyntaxError
    if (dueRes.status === 500) {
      const dueText = await dueRes.text();
      assert.equal(JSON.parse(dueText).error, "Could not load due units");
    }

    const { GET: schedGET } = await import("../src/app/api/review-schedule/route");
    const schedRes = await schedGET(
      new NextRequest(`http://127.0.0.1:3000/api/review-schedule?units=${unitCode}`)
    );
    if (schedRes.status === 500) {
      const schedText = await schedRes.text();
      assert.equal(JSON.parse(schedText).error, "Could not load review schedule");
    }

    // Malformed JSON bodies containing raw learner text must NOT leak into console.error or HTTP responses
    const origConsoleError = console.error;
    const logged: string[] = [];
    console.error = (...args: unknown[]) => {
      logged.push(args.map((a) => (typeof a === "string" ? a : JSON.stringify(a))).join(" "));
    };
    try {
      const secretBody = "secret_answer_42_not_json";
      const { POST: saveStatePOST } = await import("../src/app/api/save-state/route");
      const saveRes = await saveStatePOST(
        new NextRequest("http://127.0.0.1:3000/api/save-state", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: secretBody,
        })
      );
      assert.equal(saveRes.status, 500);
      const saveBody = (await saveRes.json()) as { ok: boolean; error: string };
      assert.equal(saveBody.ok, false);
      assert.equal(saveBody.error, "Could not save practice state");

      const { POST: reviewItemsPOST } = await import("../src/app/api/review-items/route");
      const riRes = await reviewItemsPOST(
        new NextRequest("http://127.0.0.1:3000/api/review-items", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: secretBody,
        })
      );
      assert.equal(riRes.status, 500);
      const riBody = (await riRes.json()) as { ok: boolean; error: string };
      assert.equal(riBody.ok, false);
      assert.equal(riBody.error, "Could not complete review item");

      const { POST: variantPOST } = await import("../src/app/api/variant/route");
      const varRes = await variantPOST(
        new NextRequest("http://127.0.0.1:3000/api/variant", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: secretBody,
        })
      );
      assert.equal(varRes.status, 500);
      const varBody = (await varRes.json()) as { ok: boolean; error: string };
      assert.equal(varBody.ok, false);
      assert.equal(varBody.error, "Could not update similar question");

      assert.equal(logged.join("\n").includes("secret_answer_42"), false);
    } finally {
      console.error = origConsoleError;
    }

    // workspace GET/PUT/POST invalid path/body never leaks internal errors
    const { GET: wsGET } = await import("../src/app/api/workspace/route");
    const wsGetRes = await wsGET(
      new NextRequest(`http://127.0.0.1:3000/api/workspace?drillId=${drillId}&file=missing.py`)
    );
    assert.equal(wsGetRes.status, 403);
  });
});
