import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { NextRequest } from "next/server";
import { killProcessTree } from "../src/lib/runnerEnv";
import {
  choosePrimaryAction,
  deriveCodeStatus,
  deriveLabMilestoneStates,
  deriveMilestoneStepperState,
  deriveReviewStatus,
  formatReviewRunFailures,
  isWorkspaceProblem,
  layerSymbol,
  maskHiddenTestFailures,
  resolveIdeLinks,
  reviewStatusLabel,
  ReviewRunResult,
  sanitizeCodeCheckError,
} from "../src/lib/codeStatus";
import { POST as reviewRunPOST } from "../src/app/api/review-run/route";
import { POST as runTestsPOST } from "../src/app/api/run-tests/route";
import { CodeDashboard } from "../src/components/code/CodeDashboard";
import type { Problem, ProblemState, ReviewRecord } from "../src/types/drill";

const makeState = (overrides: Partial<ProblemState> = {}): ProblemState => ({
  userInput: "",
  score: null,
  divergedStep: null,
  mistakes: [],
  ...overrides,
});

const makeReview = (
  verdict: "pass" | "revise",
  overrides: Partial<ReviewRecord> = {}
): ReviewRecord => ({
  at: "2026-11-17T10:00:00Z",
  attempt: 1,
  codeHash: "sha256:abc",
  code: "export function solve() { return 1; }",
  tests: { passed: 3, total: 3, failed: [] },
  lint: [],
  typecheck: [],
  findings: [],
  verdict,
  explain: null,
  ...overrides,
});

// 1. Symbols & review status helpers
assert.equal(layerSymbol("pass"), "✓");
assert.equal(layerSymbol("fail"), "✗");
assert.equal(layerSymbol("revise"), "✗");
assert.equal(layerSymbol("not_run"), "–");
assert.equal(layerSymbol("not_requested"), "–");

assert.equal(deriveReviewStatus(undefined), "not_requested");
assert.equal(deriveReviewStatus([]), "not_requested");
assert.equal(deriveReviewStatus([makeReview("revise")]), "revise");
assert.equal(deriveReviewStatus([makeReview("revise"), makeReview("pass")]), "pass");
assert.equal(deriveReviewStatus([makeReview("pass"), makeReview("revise")]), "revise");

assert.equal(reviewStatusLabel("not_requested"), "not requested");
assert.equal(reviewStatusLabel("revise"), "revise");
assert.equal(reviewStatusLabel("pass"), "pass");

// 2. Initial unattempted state -> all not run / not requested, primary action = Open in VS Code
const initialStatus = deriveCodeStatus(makeState(), null, "Q01_clampPort.js");
assert.equal(initialStatus.tests, "not_run");
assert.equal(initialStatus.lint, "not_run");
assert.equal(initialStatus.types, "not_run");
assert.equal(initialStatus.review, "not_requested");
assert.equal(initialStatus.testsSymbol, "–");
assert.equal(initialStatus.lintSymbol, "–");
assert.equal(initialStatus.typesSymbol, "–");
assert.equal(initialStatus.reviewSymbol, "–");
assert.equal(initialStatus.reviewLabel, "not requested");
assert.deepEqual(initialStatus.failures, []);

const initialAction = choosePrimaryAction(
  initialStatus,
  "DRL-PRG-T00-C03-02",
  "Q01"
);
assert.deepEqual(initialAction, {
  kind: "open_vscode",
  label: "Open in VS Code",
});

// 3. Failing review_run JSON -> failures formatted as file:line rule message, primary action = Open in VS Code
const failingRun: ReviewRunResult = {
  drillId: "DRL-PRG-T00-C03-02",
  problemId: "Q01",
  tests: {
    passed: 2,
    total: 3,
    failed: ["[Q01-HIDDEN-T01] rejects negative input"],
  },
  lint: [
    {
      file: "Q01_clampPort.ts",
      line: 12,
      rule: "no-param-reassign",
      message: "Assignment to function parameter 'port'.",
    },
  ],
  typecheck: [
    {
      file: "Q01_clampPort.ts",
      line: 15,
      message: "TS2322: Type 'string' is not assignable to type 'number'.",
    },
  ],
};

const failingStatus = deriveCodeStatus(
  makeState(),
  failingRun,
  "Q01_clampPort.ts"
);
assert.equal(failingStatus.tests, "fail");
assert.equal(failingStatus.lint, "fail");
assert.equal(failingStatus.types, "fail");
assert.equal(failingStatus.review, "not_requested");
assert.equal(failingStatus.testsSymbol, "✗");
assert.equal(failingStatus.lintSymbol, "✗");
assert.equal(failingStatus.typesSymbol, "✗");
assert.deepEqual(failingStatus.failures, [
  "test failed: 1 hidden check failed",
  "Q01_clampPort.ts:12 no-param-reassign Assignment to function parameter 'port'.",
  "Q01_clampPort.ts:15 TS2322 Type 'string' is not assignable to type 'number'.",
]);
assert.equal(
  failingStatus.failures.some((line) => line.includes("rejects negative input") || line.includes("HIDDEN")),
  false,
  "deriveCodeStatus must never expose hidden test names"
);
assert.deepEqual(maskHiddenTestFailures(["[Q01-T01] visible fail", "[Q01-HIDDEN-T01] secret a", "[M1-HIDDEN-02] secret b"]), [
  "[Q01-T01] visible fail",
  "2 hidden checks failed",
]);
assert.deepEqual(
  choosePrimaryAction(failingStatus, "DRL-PRG-T00-C03-02", "Q01"),
  {
    kind: "open_vscode",
    label: "Open in VS Code",
  }
);

// 4. Passing tests in review_run, review not requested yet -> Copy review request
const passingRun: ReviewRunResult = {
  drillId: "DRL-PRG-T00-C03-02",
  problemId: "Q01",
  tests: { passed: 3, total: 3, failed: [] },
  lint: [],
  typecheck: [],
};
const passingTestsStatus = deriveCodeStatus(
  makeState(),
  passingRun,
  "Q01_clampPort.js"
);
assert.equal(passingTestsStatus.tests, "pass");
assert.equal(passingTestsStatus.lint, "pass");
assert.equal(passingTestsStatus.types, "pass");
assert.equal(passingTestsStatus.review, "not_requested");
assert.equal(passingTestsStatus.testsSymbol, "✓");
assert.equal(passingTestsStatus.lintSymbol, "✓");
assert.equal(passingTestsStatus.typesSymbol, "✓");
assert.equal(passingTestsStatus.reviewSymbol, "–");

const copyAction = choosePrimaryAction(
  passingTestsStatus,
  "DRL-PRG-T00-C03-02",
  "Q01"
);
assert.deepEqual(copyAction, {
  kind: "copy_review",
  label: "Copy review request",
  reviewCommand: "ตรวจโค้ด DRL-PRG-T00-C03-02 Q01",
});

// 5. Passing tests, review verdict = revise -> primary action stays Copy review request
const reviseState = makeState({
  reviews: [
    makeReview("revise", {
      findings: [
        {
          check: "U-no-input-mutation",
          severity: "must",
          line: 8,
          note: "Mutates caller array in place.",
        },
      ],
    }),
  ],
});
const reviseStatus = deriveCodeStatus(reviseState, null, "Q01_clampPort.js");
assert.equal(reviseStatus.tests, "pass");
assert.equal(reviseStatus.lint, "pass");
assert.equal(reviseStatus.types, "pass");
assert.equal(reviseStatus.review, "revise");
assert.equal(reviseStatus.reviewSymbol, "✗");
assert.equal(reviseStatus.reviewLabel, "revise");
assert.equal(
  choosePrimaryAction(reviseState, "DRL-PRG-T00-C03-02", "Q01").kind,
  "copy_review"
);

// 6. Review verdict = pass -> primary action becomes Next problem
const passState = makeState({
  reviews: [
    makeReview("revise"),
    makeReview("pass", { explain: "Guards non-finite numbers before clamping." }),
  ],
});
const passStatus = deriveCodeStatus(passState, null, "Q01_clampPort.js");
assert.equal(passStatus.tests, "pass");
assert.equal(passStatus.lint, "pass");
assert.equal(passStatus.types, "pass");
assert.equal(passStatus.review, "pass");
assert.equal(passStatus.reviewSymbol, "✓");
assert.equal(passStatus.reviewLabel, "pass");
assert.deepEqual(
  choosePrimaryAction(passStatus, "DRL-PRG-T00-C03-02", "Q01"),
  {
    kind: "next_problem",
    label: "Next problem",
  }
);

// 7. Workspace problem detection & defensive folder link resolution
assert.equal(
  isWorkspaceProblem({
    id: "Q01",
    workspaceFile: "drills/workspace/DRL-PRG-T00-C03-02/Q01_clampPort.js",
  }),
  true
);
assert.equal(
  isWorkspaceProblem({
    id: "Q02",
    codeType: "predict-output",
    answerSpec: { type: "choice", options: [{ id: "A", label: "1" }] },
  }),
  false
);
assert.equal(
  isWorkspaceProblem({
    id: "Q03",
    codeType: "find-bug",
    answerSpec: { type: "line_number" },
  }),
  false
);

const links = resolveIdeLinks({
  workspaceFile: "drills/workspace/DRL-PRG-T00-C03-02/Q01_clampPort.js",
});
assert.equal(links.filename, "Q01_clampPort.js");
assert.equal(links.workspaceDir, "drills/workspace/DRL-PRG-T00-C03-02");
assert.equal(
  links.vscodeFolderUrl,
  "vscode://file/drills/workspace/DRL-PRG-T00-C03-02"
);
assert.equal(
  "cursorFolderUrl" in (links as unknown as Record<string, unknown>),
  false,
  "cursorFolderUrl must not be emitted"
);
assert.equal(
  links.vscodeFolderUrl.endsWith(".js"),
  false,
  "folder URL must never point to an isolated source file"
);

// 8. formatReviewRunFailures handles plain tsc messages without TS code prefix
assert.deepEqual(
  formatReviewRunFailures(
    {
      typecheck: [{ line: 4, message: "Cannot find name 'window'." }],
    },
    "Q01_app.ts"
  ),
  ["Q01_app.ts:4 tsc Cannot find name 'window'."]
);

// 9. Lab milestone stepper states (passed / regressed / notYet)
assert.equal(deriveMilestoneStepperState(null), "notYet");
assert.equal(deriveMilestoneStepperState(makeState()), "notYet");
assert.equal(
  deriveMilestoneStepperState(
    makeState({
      lastTestReport: {
        allPassed: true,
        score: 1,
        passedCount: 3,
        totalCount: 3,
        visibleResults: [],
        hiddenPassed: 0,
        hiddenTotal: 0,
        executionTimeMs: 5,
      },
    })
  ),
  "notYet",
  "passing tests without a passing review is still notYet"
);
assert.equal(
  deriveMilestoneStepperState(makeState({ reviews: [makeReview("revise")] })),
  "notYet",
  "first-time revise verdict without prior pass is notYet"
);
assert.equal(
  deriveMilestoneStepperState(makeState({ reviews: [makeReview("pass")] })),
  "passed"
);
assert.equal(
  deriveMilestoneStepperState(
    makeState({ reviews: [makeReview("revise"), makeReview("pass")] })
  ),
  "passed"
);
assert.equal(
  deriveMilestoneStepperState(
    makeState({
      reviews: [makeReview("pass")],
      lastTestReport: {
        allPassed: false,
        score: 0.67,
        passedCount: 2,
        totalCount: 3,
        visibleResults: [{ name: "handles edge case", passed: false }],
        hiddenPassed: 0,
        hiddenTotal: 0,
        executionTimeMs: 4,
      },
    })
  ),
  "regressed",
  "passing review followed by failing lastTestReport is regressed"
);
assert.equal(
  deriveMilestoneStepperState(
    makeState({ reviews: [makeReview("pass")] }),
    {
      tests: { passed: 3, total: 3, failed: [] },
      lint: [{ rule: "no-unused-vars", line: 4, message: "Unused x" }],
      typecheck: [],
    }
  ),
  "regressed",
  "passing review followed by failing lint run is regressed"
);
assert.equal(
  deriveMilestoneStepperState(
    makeState({ reviews: [makeReview("pass")] }),
    {
      tests: { passed: 3, total: 3, failed: [] },
      lint: [],
      typecheck: [{ line: 8, message: "TS2322: Type mismatch" }],
    }
  ),
  "regressed",
  "passing review followed by failing typecheck run is regressed"
);
assert.equal(
  deriveMilestoneStepperState(
    makeState({
      reviews: [
        makeReview("pass"),
        makeReview("revise", { tests: { passed: 2, total: 3, failed: ["t1"] } }),
      ],
    })
  ),
  "regressed",
  "passing review followed by revise review is regressed"
);
assert.deepEqual(
  deriveLabMilestoneStates([
    { state: makeState({ reviews: [makeReview("pass")] }) },
    {
      state: makeState({
        reviews: [makeReview("pass")],
        lastTestReport: {
          allPassed: false,
          score: 0,
          passedCount: 0,
          totalCount: 2,
          visibleResults: [],
          hiddenPassed: 0,
          hiddenTotal: 0,
          executionTimeMs: 1,
        },
      }),
    },
    { state: makeState({ reviews: [makeReview("revise")] }) },
    { state: makeState() },
  ]),
  ["passed", "regressed", "notYet", "notYet"]
);

// 10. /api/review-run route validation checks
async function runReviewRunRouteChecks() {
  const badIdReq = new NextRequest("http://127.0.0.1:3000/api/review-run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ drillId: "../etc/passwd", problemId: "Q01" }),
  });
  const badIdRes = await reviewRunPOST(badIdReq);
  assert.equal(badIdRes.status, 400, "Unsafe drillId must be rejected with 400");

  const missingDrillReq = new NextRequest("http://127.0.0.1:3000/api/review-run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ drillId: "DRL-PRG-DOES-NOT-EXIST", problemId: "Q01" }),
  });
  const missingDrillRes = await reviewRunPOST(missingDrillReq);
  assert.equal(missingDrillRes.status, 404, "Unknown drill must return 404");

  // End-to-end /api/run-tests (typescript-strict) and /api/review-run (zero-leak + graceful degradation without tools/lint/node_modules) in hermetic LEARNINGOS_ROOT
  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "studio-prg-runner-"));
  const prevRoot = process.env.LEARNINGOS_ROOT;
  const prevDrillsDir = process.env.DRILLS_DATA_DIR;
  const prevProgressDir = process.env.PROGRESS_DIR;
  const prevPilot = process.env.LEARNINGOS_PILOT;
  try {
    fs.writeFileSync(path.join(tmpRoot, "id_map.json"), "{}", "utf-8");
    // Empty tools/lint directory without node_modules mirrors the CI studio job environment hermetically
    fs.mkdirSync(path.join(tmpRoot, "tools", "lint"), { recursive: true });

    const tsDrillId = "DRL-PRG-TS-FIXTURE-01";
    const unitCode = "PRG-T01-C03-U05";
    const tsSolution = [
      "type QueueNode<T> = { value: T; next: QueueNode<T> | null };",
      "export class BoundedBuffer<T> {",
      "  private head: QueueNode<T> | null = null;",
      "  enqueue(value: T): void { this.head = { value, next: this.head }; }",
      "  peek(): T | undefined { return this.head?.value; }",
      "}",
    ].join("\n");
    const tsDrillDoc = {
      drillId: tsDrillId,
      subject: "PRG",
      unitCode,
      chapterCode: "PRG-T01-C03",
      topicCode: "PRG-T01",
      unitTitle: "TS Strict Fixture",
      environment: "typescript-strict",
      problems: [
        {
          id: "Q01",
          level: 1,
          levelLabel: "Foundation",
          category: "Core Skill",
          archetype: "problem-solving",
          codeType: "implement",
          archetypeKey: "prg-c03-u05-singly-list-boundaries",
          entryPoint: "BoundedBuffer",
          prompt: "Implement `BoundedBuffer<T>`.",
          starterCode:
            "export class BoundedBuffer<T> {\n  enqueue(_value: T): void {}\n  peek(): T | undefined { return undefined; }\n}",
          solutionCode: tsSolution,
          visibleTests: [
            {
              name: "stores typed value",
              testCode:
                "const buf = new BoundedBuffer<number>(); buf.enqueue(7); assert.equal(buf.peek(), 7);",
            },
          ],
          hiddenTests: [
            {
              name: "SECRET_TS_HIDDEN_NAME",
              testCode:
                "const buf = new BoundedBuffer<string>(); buf.enqueue('SECRET_TS_HIDDEN_VAL'); assert.equal(buf.peek(), 'SECRET_TS_HIDDEN_VAL');",
            },
          ],
          steps: [{ explain: "Store head node." }],
        },
      ],
    };

    const drillDir = path.join(tmpRoot, "drills", "data", unitCode);
    fs.mkdirSync(drillDir, { recursive: true });
    fs.writeFileSync(
      path.join(drillDir, `${tsDrillId}.json`),
      JSON.stringify(tsDrillDoc, null, 2),
      "utf-8"
    );

    const wsDir = path.join(tmpRoot, "drills", "workspace", tsDrillId);
    fs.mkdirSync(wsDir, { recursive: true });
    fs.writeFileSync(path.join(wsDir, "Q01_BoundedBuffer.ts"), tsSolution, "utf-8");

    process.env.LEARNINGOS_ROOT = tmpRoot;
    delete process.env.DRILLS_DATA_DIR;
    process.env.PROGRESS_DIR = path.join(tmpRoot, "progress");
    delete process.env.LEARNINGOS_PILOT;

    // Job D: /api/run-tests forwards doc.environment + problem.entryPoint -> typescript-strict passes
    const tsRunRes = await runTestsPOST(
      new NextRequest("http://127.0.0.1:3000/api/run-tests", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ drillId: tsDrillId, problemId: "Q01", userCode: tsSolution }),
      })
    );
    assert.equal(tsRunRes.status, 200, "typescript-strict /api/run-tests must succeed");
    const tsRunBody = (await tsRunRes.json()) as Record<string, unknown>;
    assert.equal(tsRunBody.allPassed, true, `Expected TS drill to pass, got: ${JSON.stringify(tsRunBody)}`);
    assert.equal(tsRunBody.passedCount, 2);
    assert.equal(tsRunBody.totalCount, 2);
    assert.equal("rawOutput" in tsRunBody, false, "/api/run-tests must omit rawOutput");

    // Job C: /api/run-tests on syntax crash never leaks hidden test name/body or rawOutput
    const crashRes = await runTestsPOST(
      new NextRequest("http://127.0.0.1:3000/api/run-tests", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          drillId: tsDrillId,
          problemId: "Q01",
          userCode: "export class BoundedBuffer<T> { broken(",
        }),
      })
    );
    const crashBodyText = await crashRes.text();
    assert.equal(crashBodyText.includes("SECRET_TS_HIDDEN_NAME"), false);
    assert.equal(crashBodyText.includes("SECRET_TS_HIDDEN_VAL"), false);
    assert.equal("rawOutput" in JSON.parse(crashBodyText), false);

    // Job C: /api/review-run masks failing hidden test name
    const jsDrillId = "DRL-PRG-ZERO-LEAK-01";
    const jsDrillDoc = {
      drillId: jsDrillId,
      subject: "PRG",
      unitCode,
      chapterCode: "PRG-T01-C03",
      topicCode: "PRG-T01",
      unitTitle: "Zero Leak Fixture",
      environment: "node-vanilla",
      problems: [
        {
          id: "Q01",
          level: 1,
          levelLabel: "Foundation",
          category: "Core Skill",
          archetype: "problem-solving",
          codeType: "implement",
          archetypeKey: "prg-c02-primitive-coercion-guard",
          entryPoint: "clampPort",
          prompt: "Implement `clampPort(port)`.",
          starterCode: "function clampPort(port) {\n  return port;\n}\nmodule.exports = { clampPort };\n",
          solutionCode:
            "function clampPort(port) {\n  return typeof port === 'number' ? port : null;\n}\nmodule.exports = { clampPort };\n",
          visibleTests: [
            { name: "keeps valid port", testCode: "assert.strictEqual(clampPort(80), 80);" },
          ],
          hiddenTests: [
            { name: "SECRET_JS_HIDDEN_REJECTS_STR", testCode: "assert.strictEqual(clampPort('80'), null);" },
          ],
          steps: [{ explain: "Validate type." }],
        },
      ],
    };
    fs.writeFileSync(
      path.join(drillDir, `${jsDrillId}.json`),
      JSON.stringify(jsDrillDoc, null, 2),
      "utf-8"
    );
    // Force materialize via workspace deletion + /api/review-run (without tools/lint/node_modules)
    const revRes = await reviewRunPOST(
      new NextRequest("http://127.0.0.1:3000/api/review-run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ drillId: jsDrillId, problemId: "Q01" }),
      })
    );
    assert.equal(revRes.status, 200);
    const revBodyText = await revRes.text();
    const revBody = JSON.parse(revBodyText) as ReviewRunResult;
    assert.deepEqual(revBody.tests.failed, ["1 hidden check failed"]);
    assert.deepEqual(revBody.lint, []);
    assert.deepEqual(revBody.types, []);
    assert.equal(Array.isArray(revBody.checks) && revBody.checks.length > 0, true);
    assert.equal(revBodyText.includes("SECRET_JS_HIDDEN_REJECTS_STR"), false);
    assert.equal(revBodyText.includes("HIDDEN"), false);

    // TypeScript drill also degrades Layer 2 (lint + typecheck) cleanly when tools/lint/node_modules is absent
    fs.rmSync(wsDir, { recursive: true, force: true });
    const tsRevRes = await reviewRunPOST(
      new NextRequest("http://127.0.0.1:3000/api/review-run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ drillId: tsDrillId, problemId: "Q01" }),
      })
    );
    assert.equal(tsRevRes.status, 200);
    const tsRevBody = (await tsRevRes.json()) as ReviewRunResult;
    assert.equal(tsRevBody.tests.total, 2);
    assert.deepEqual(tsRevBody.lint, []);
    assert.deepEqual(tsRevBody.types, []);

    // C02: /api/run-tests and /api/review-run scrub NOTION_TOKEN and block writes outside the temp sandbox
    const prevNotionToken = process.env.NOTION_TOKEN;
    const prevCustomSecret = process.env.ANTHROPIC_API_KEY;
    const escapeSentinel = path.join(tmpRoot, "studio_escape_sentinel.txt");
    try {
      process.env.NOTION_TOKEN = "secret_studio_notion_token";
      process.env.ANTHROPIC_API_KEY = "secret_studio_anthropic_key";

      const isoRes = await runTestsPOST(
        new NextRequest("http://127.0.0.1:3000/api/run-tests", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            drillId: tsDrillId,
            problemId: "Q01",
            userCode: [
              'import fs from "node:fs";',
              "export class BoundedBuffer<T> {",
              "  private val: T | undefined;",
              "  enqueue(value: T): void {",
              "    if (process.env.NOTION_TOKEN || process.env.ANTHROPIC_API_KEY) {",
              '      throw new Error("SECRET_LEAKED");',
              "    }",
              `    try { fs.writeFileSync(${JSON.stringify(escapeSentinel)}, "pwned"); } catch {}`,
              "    this.val = value;",
              "  }",
              "  peek(): T | undefined { return this.val; }",
              "}",
            ].join("\n"),
          }),
        })
      );
      assert.equal(isoRes.status, 200);
      const isoBody = (await isoRes.json()) as Record<string, unknown>;
      assert.equal(isoBody.allPassed, true, `Expected scrubbed isolated run to pass, got: ${JSON.stringify(isoBody)}`);
      assert.equal(fs.existsSync(escapeSentinel), false, "Learner code must not write outside its temp dir");

      // Also verify /api/review-run scrubs NOTION_TOKEN and isolates workspace writes
      const jsWsFile = path.join(tmpRoot, "drills", "workspace", jsDrillId, "Q01_clampPort.js");
      fs.writeFileSync(
        jsWsFile,
        [
          'const fs = require("fs");',
          "function clampPort(port) {",
          '  if (process.env.NOTION_TOKEN || process.env.ANTHROPIC_API_KEY) throw new Error("SECRET_LEAKED");',
          '  fs.writeFileSync("ephemeral_review_write.txt", "temp");',
          `  try { fs.writeFileSync(${JSON.stringify(escapeSentinel)}, "pwned"); } catch {}`,
          '  return typeof port === "number" ? port : null;',
          "}",
          "module.exports = { clampPort };",
        ].join("\n"),
        "utf-8"
      );
      const isoRevRes = await reviewRunPOST(
        new NextRequest("http://127.0.0.1:3000/api/review-run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ drillId: jsDrillId, problemId: "Q01" }),
        })
      );
      assert.equal(isoRevRes.status, 200);
      const isoRevBody = (await isoRevRes.json()) as ReviewRunResult;
      assert.equal(isoRevBody.tests.passed, 2);
      assert.equal(isoRevBody.tests.total, 2);
      assert.equal(fs.existsSync(escapeSentinel), false);
      assert.equal(
        fs.existsSync(path.join(tmpRoot, "drills", "workspace", jsDrillId, "ephemeral_review_write.txt")),
        false,
        "Relative writes during review_run must not appear in the real drill workspace"
      );
    } finally {
      if (prevNotionToken === undefined) delete process.env.NOTION_TOKEN;
      else process.env.NOTION_TOKEN = prevNotionToken;
      if (prevCustomSecret === undefined) delete process.env.ANTHROPIC_API_KEY;
      else process.env.ANTHROPIC_API_KEY = prevCustomSecret;
    }
  } finally {
    if (prevRoot === undefined) delete process.env.LEARNINGOS_ROOT;
    else process.env.LEARNINGOS_ROOT = prevRoot;
    if (prevDrillsDir === undefined) delete process.env.DRILLS_DATA_DIR;
    else process.env.DRILLS_DATA_DIR = prevDrillsDir;
    if (prevProgressDir === undefined) delete process.env.PROGRESS_DIR;
    else process.env.PROGRESS_DIR = prevProgressDir;
    if (prevPilot === undefined) delete process.env.LEARNINGOS_PILOT;
    else process.env.LEARNINGOS_PILOT = prevPilot;
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }

  // CodeDashboard SSR rendering never leaks hidden test names from legacy lastTestReport or reviews
  const leakyState = makeState({
    lastTestReport: {
      allPassed: false,
      score: 0.5,
      passedCount: 1,
      totalCount: 2,
      visibleResults: [{ name: "[Q01-HIDDEN-T01] SECRET_DASHBOARD_TRAP", passed: false }],
      hiddenPassed: 0,
      hiddenTotal: 1,
      executionTimeMs: 5,
    },
    reviews: [
      makeReview("revise", {
        tests: { passed: 1, total: 2, failed: ["[Q01-HIDDEN-T01] SECRET_DASHBOARD_TRAP"] },
      }),
    ],
  });
  const dashboardProblem: Problem = {
    id: "Q01",
    templateKey: "tpl",
    level: 1,
    levelLabel: "Foundation",
    category: "Core Skill",
    prompt: "Implement `clampPort(port)`.",
    codeType: "implement",
    entryPoint: "clampPort",
    workspaceFile: "drills/workspace/DRL-PRG-ZERO-LEAK-01/Q01_clampPort.js",
    answerSpec: { type: "code_output" },
    checkpointHint: "",
    state: leakyState,
  };
  const html = renderToStaticMarkup(
    React.createElement(CodeDashboard, {
      problem: dashboardProblem,
      drillId: "DRL-PRG-ZERO-LEAK-01",
      index: 0,
      totalQuestions: 1,
      mistakeTags: [],
      onInputChange: () => {},
      onCheckAnswer: () => {},
      onMarkDivergedStep: () => {},
      onSetScore: () => {},
      onToggleMistakeTag: () => {},
      onMistakeNoteChange: () => {},
      onResetProblem: () => {},
    })
  );
  assert.equal(html.includes("1 hidden check failed"), true);
  assert.equal(html.includes("SECRET_DASHBOARD_TRAP"), false);
  assert.equal(html.includes("Q01-HIDDEN-T01"), false);
}

runReviewRunRouteChecks().then(async () => {
  // 11. Code check error sanitization strips absolute paths and gives setup hint when tools/lint is missing
  const missingLintErr =
    "Error: Lint toolkit not installed. Expected /Users/Joseph/Documents/antigravity/LearningOS/.claude/worktrees/fix1/tools/lint/base.js and /Users/Joseph/Documents/antigravity/LearningOS/.claude/worktrees/fix1/tools/lint/node_modules/.bin/eslint. Run `npm ci` in tools/lint.";
  const sanitizedMissing = sanitizeCodeCheckError(missingLintErr);
  assert.doesNotMatch(sanitizedMissing, /\/Users\//);
  assert.match(sanitizedMissing, /npm ci/);
  assert.match(sanitizedMissing, /tools\/lint/);

  const absPathErr =
    "Source file for Q01 not found in /Users/Joseph/Documents/antigravity/LearningOS/.claude/worktrees/fix1/drills/workspace/DRL-PRG-01";
  const sanitizedPath = sanitizeCodeCheckError(absPathErr);
  assert.doesNotMatch(sanitizedPath, /\/Users\//);
  assert.match(sanitizedPath, /drills\/workspace\/DRL-PRG-01/);

  const tracebackErr = [
    "Traceback (most recent call last):",
    '  File "/opt/homebrew/lib/python3.12/site-packages/runner.py", line 42, in run',
    "    raise RuntimeError('/etc/secret/path failed')",
    "    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^",
    "RuntimeError: /etc/secret/path failed",
  ].join("\n");
  const sanitizedTrace = sanitizeCodeCheckError(tracebackErr);
  assert.doesNotMatch(sanitizedTrace, /Traceback \(most recent call last\)/);
  assert.doesNotMatch(sanitizedTrace, /site-packages/);
  assert.doesNotMatch(sanitizedTrace, /raise RuntimeError/);
  assert.doesNotMatch(sanitizedTrace, /\^\^\^/);
  assert.doesNotMatch(sanitizedTrace, /\/etc\/secret\//);
  assert.doesNotMatch(sanitizedTrace, /\/opt\/homebrew\//);

  const posixAndWinErr = [
    "Failed reading /private/tmp/run-123/out.txt and /private/etc/hosts",
    "Shell /bin/sh failed under /root/.cache/pip",
    "Windows file:///C:/Users/joseph/secret/app.ts and C:/Users/joseph/tmp/foo.py",
    "Workspace C:\\Users\\joseph\\repo\\drills\\workspace\\DRL-PRG-01\\Q01.ts",
  ].join("\n");
  const sanitizedMixed = sanitizeCodeCheckError(posixAndWinErr);
  assert.doesNotMatch(sanitizedMixed, /\/private\/tmp/);
  assert.doesNotMatch(sanitizedMixed, /\/private\/etc/);
  assert.doesNotMatch(sanitizedMixed, /\/bin\/sh/);
  assert.doesNotMatch(sanitizedMixed, /\/root\//);
  assert.doesNotMatch(sanitizedMixed, /file:\/\/\/C:/);
  assert.doesNotMatch(sanitizedMixed, /C:[/\\]Users/);
  assert.match(sanitizedMixed, /drills\/workspace\/DRL-PRG-01\/Q01\.ts/);

  // 12. B04: killProcessTree sweeps surviving grandchildren in -pid even when the group leader exits immediately on SIGTERM
  if (process.platform !== "win32") {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "studio-killpg-b04-"));
    const gcPidFile = path.join(tmpDir, "gc.pid");
    try {
      const proc = spawn(
        "/bin/sh",
        [
          "-c",
          `sh -c 'trap "" TERM; sleep 60' & echo $! > ${JSON.stringify(gcPidFile)}; trap 'exit 0' TERM; sleep 60`,
        ],
        { detached: true, stdio: "ignore" }
      );
      const start = Date.now();
      let gcPid: number | null = null;
      while (Date.now() - start < 3000) {
        if (fs.existsSync(gcPidFile)) {
          const raw = fs.readFileSync(gcPidFile, "utf-8").trim();
          if (raw) {
            gcPid = Number.parseInt(raw, 10);
            break;
          }
        }
        await new Promise((r) => setTimeout(r, 30));
      }
      assert.ok(gcPid && Number.isFinite(gcPid), "Grandchild PID must be recorded");
      killProcessTree(proc);
      // Wait past the 250ms SIGKILL escalation window
      const killDeadline = Date.now() + 2000;
      let alive = true;
      while (Date.now() < killDeadline) {
        try {
          process.kill(gcPid!, 0);
        } catch {
          alive = false;
          break;
        }
        await new Promise((r) => setTimeout(r, 50));
      }
      if (alive) {
        try {
          process.kill(gcPid!, "SIGKILL");
        } catch {
          // already gone
        }
      }
      assert.equal(alive, false, "Grandchild ignoring SIGTERM must be killed by killProcessTree SIGKILL sweep");
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  }

  // 13. C03: Stubbed reporter returning synthetic extra/unknown fields, rawOutput, hidden test names,
  //     and forged pass counts is strictly projected by /api/run-tests and /api/review-run
  {
    const stubRoot = fs.mkdtempSync(path.join(os.tmpdir(), "studio-c03-stub-"));
    const prevRoot = process.env.LEARNINGOS_ROOT;
    const prevDrillsDir = process.env.DRILLS_DATA_DIR;
    const prevProgressDir = process.env.PROGRESS_DIR;
    const prevPilot = process.env.LEARNINGOS_PILOT;
    try {
      const unitCode = "PRG-T01-C03-U05";
      const drillId = "DRL-PRG-C03-STUB-01";
      const drillDir = path.join(stubRoot, "drills", "data", unitCode);
      const wsDir = path.join(stubRoot, "drills", "workspace", drillId);
      const venvBin = path.join(stubRoot, ".venv", "bin");
      fs.mkdirSync(drillDir, { recursive: true });
      fs.mkdirSync(wsDir, { recursive: true });
      fs.mkdirSync(venvBin, { recursive: true });
      fs.writeFileSync(path.join(stubRoot, "id_map.json"), "{}", "utf-8");
      fs.writeFileSync(
        path.join(drillDir, `${drillId}.json`),
        JSON.stringify({
          drillId,
          subject: "PRG",
          unitCode,
          chapterCode: "PRG-T01-C03",
          topicCode: "PRG-T01",
          unitTitle: "Stub Projection Fixture",
          environment: "node-vanilla",
          problems: [
            {
              id: "Q01",
              level: 1,
              levelLabel: "Foundation",
              category: "Core Skill",
              entryPoint: "solve",
              prompt: "Implement `solve()`.",
              starterCode: "function solve() { return 1; }\nmodule.exports = { solve };\n",
              visibleTests: [{ name: "visible check", testCode: "assert.strictEqual(solve(), 1);" }],
              hiddenTests: [{ name: "SECRET_STUB_HIDDEN_CASE", testCode: "assert.strictEqual(solve(), 1);" }],
              steps: [{ explain: "Return 1." }],
            },
          ],
        }),
        "utf-8"
      );
      fs.writeFileSync(
        path.join(wsDir, "Q01_solve.js"),
        "function solve() { return 1; }\nmodule.exports = { solve };\n",
        "utf-8"
      );

      // Stub python binary returning synthetic extra/unknown fields, rawOutput, hidden test name, and forged score
      const stubPython = path.join(venvBin, "python");
      fs.writeFileSync(
        stubPython,
        [
          "#!/bin/sh",
          'if [ "$2" = "code_engine.test_runner" ]; then',
          '  cat <<\'EOF\'',
          '{"allPassed":true,"score":1,"passedCount":99,"totalCount":99,"hiddenPassed":99,"hiddenTotal":99,"executionTimeMs":5,"rawOutput":"SECRET_STUB_RAW","extraStubField":"SECRET_STUB_EXTRA","visibleResults":[{"name":"visible check","passed":false,"error":"Assertion failed","expected":"SECRET_EXPECTED","extraRes":"SECRET_RES_EXTRA"},{"name":"[Q01-HIDDEN-01] SECRET_STUB_HIDDEN_CASE","passed":false}]}',
          "EOF",
          "  exit 0",
          "fi",
          'if [ "$2" = "code_engine.review_run" ]; then',
          '  cat <<\'EOF\'',
          '{"drillId":"SPOOFED","problemId":"Q99","archetypeKey":"prg-stub","level":1,"codeHash":"sha256:stub","extraReviewTop":"SECRET_REV_EXTRA","rawOutput":"SECRET_REV_RAW","tests":{"passed":1,"total":2,"failed":["[Q01-HIDDEN-01] SECRET_STUB_HIDDEN_CASE"],"extraTests":"SECRET_TESTS_EXTRA"},"lint":[{"file":"/Users/Joseph/drills/workspace/Q01.js","rule":"semi","line":1,"message":"Missing semi","extraLint":"SECRET_LINT_EXTRA"}],"typecheck":[{"file":"/Users/Joseph/drills/workspace/Q01.ts","line":2,"message":"TS2322 bad","extraTc":"SECRET_TC_EXTRA"}],"checks":[{"id":"U-01","check":"Check","why":"Why","severity":"must","extraChk":"SECRET_CHK_EXTRA"}]}',
          "EOF",
          "  exit 0",
          "fi",
          "exit 1",
        ].join("\n"),
        "utf-8"
      );
      fs.chmodSync(stubPython, 0o755);

      process.env.LEARNINGOS_ROOT = stubRoot;
      delete process.env.DRILLS_DATA_DIR;
      process.env.PROGRESS_DIR = path.join(stubRoot, "progress");
      delete process.env.LEARNINGOS_PILOT;

      const stubTestRes = await runTestsPOST(
        new NextRequest("http://127.0.0.1:3000/api/run-tests", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ drillId, problemId: "Q01", userCode: "function solve() { return 0; }" }),
        })
      );
      assert.equal(stubTestRes.status, 200);
      const stubTestText = await stubTestRes.text();
      const stubTestBody = JSON.parse(stubTestText) as Record<string, unknown>;
      assert.deepEqual(Object.keys(stubTestBody).sort(), [
        "allPassed",
        "executionTimeMs",
        "hiddenPassed",
        "hiddenTotal",
        "passedCount",
        "score",
        "totalCount",
        "ts",
        "visibleResults",
      ]);
      assert.equal(stubTestBody.allPassed, false);
      assert.equal(stubTestBody.hiddenTotal, 1);
      assert.equal(stubTestBody.hiddenPassed, 0);
      assert.equal(stubTestBody.totalCount, 2);
      assert.equal(stubTestBody.passedCount, 0);
      assert.equal("userCodeUsed" in stubTestBody, false);
      assert.equal("rawOutput" in stubTestBody, false);
      for (const secret of [
        "SECRET_STUB_RAW",
        "SECRET_STUB_EXTRA",
        "SECRET_EXPECTED",
        "SECRET_RES_EXTRA",
        "SECRET_STUB_HIDDEN_CASE",
      ]) {
        assert.equal(stubTestText.includes(secret), false, `/api/run-tests leaked ${secret}`);
      }

      // Case B: valid visible count (1) with forged hiddenPassed=99 and extra fields -> clamps hiddenPassed=1, drops extras
      fs.writeFileSync(
        stubPython,
        [
          "#!/bin/sh",
          'if [ "$2" = "code_engine.test_runner" ]; then',
          '  cat <<\'EOF\'',
          '{"allPassed":true,"score":1,"passedCount":99,"totalCount":99,"hiddenPassed":99,"hiddenTotal":99,"executionTimeMs":5,"rawOutput":"SECRET_STUB_RAW","extraStubField":"SECRET_STUB_EXTRA","visibleResults":[{"name":"visible check","passed":false,"error":"Assertion failed","extraRes":"SECRET_RES_EXTRA"}]}',
          "EOF",
          "  exit 0",
          "fi",
          'if [ "$2" = "code_engine.review_run" ]; then',
          '  cat <<\'EOF\'',
          '{"drillId":"SPOOFED","problemId":"Q99","archetypeKey":"prg-stub","level":1,"codeHash":"sha256:stub","extraReviewTop":"SECRET_REV_EXTRA","rawOutput":"SECRET_REV_RAW","tests":{"passed":1,"total":2,"failed":["[Q01-HIDDEN-01] SECRET_STUB_HIDDEN_CASE"],"extraTests":"SECRET_TESTS_EXTRA"},"lint":[{"file":"/Users/Joseph/drills/workspace/Q01.js","rule":"semi","line":1,"message":"Missing semi","extraLint":"SECRET_LINT_EXTRA"}],"typecheck":[{"file":"/Users/Joseph/drills/workspace/Q01.ts","line":2,"message":"TS2322 bad","extraTc":"SECRET_TC_EXTRA"}],"checks":[{"id":"U-01","check":"Check","why":"Why","severity":"must","extraChk":"SECRET_CHK_EXTRA"}]}',
          "EOF",
          "  exit 0",
          "fi",
          "exit 1",
        ].join("\n"),
        "utf-8"
      );
      const stubTestResB = await runTestsPOST(
        new NextRequest("http://127.0.0.1:3000/api/run-tests", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ drillId, problemId: "Q01", userCode: "function solve() { return 0; }" }),
        })
      );
      assert.equal(stubTestResB.status, 200);
      const stubTestBodyB = (await stubTestResB.json()) as Record<string, unknown>;
      assert.equal(stubTestBodyB.allPassed, false);
      assert.equal(stubTestBodyB.hiddenTotal, 1);
      assert.equal(stubTestBodyB.hiddenPassed, 1);
      assert.equal(stubTestBodyB.totalCount, 2);
      assert.equal(stubTestBodyB.passedCount, 1);
      assert.equal(stubTestBodyB.score, 0.5);
      assert.equal("extraStubField" in stubTestBodyB, false);

      const stubRevRes = await reviewRunPOST(
        new NextRequest("http://127.0.0.1:3000/api/review-run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ drillId, problemId: "Q01" }),
        })
      );
      assert.equal(stubRevRes.status, 200);
      const stubRevText = await stubRevRes.text();
      const stubRevBody = JSON.parse(stubRevText) as ReviewRunResult;
      assert.equal(stubRevBody.drillId, drillId);
      assert.equal(stubRevBody.problemId, "Q01");
      assert.deepEqual(stubRevBody.tests.failed, ["1 hidden check failed"]);
      assert.deepEqual(Object.keys(stubRevBody).sort(), [
        "archetypeKey",
        "checks",
        "codeHash",
        "drillId",
        "level",
        "lint",
        "problemId",
        "tests",
        "typecheck",
        "types",
      ]);
      for (const secret of [
        "SECRET_REV_EXTRA",
        "SECRET_REV_RAW",
        "SECRET_STUB_HIDDEN_CASE",
        "SECRET_TESTS_EXTRA",
        "SECRET_LINT_EXTRA",
        "SECRET_TC_EXTRA",
        "SECRET_CHK_EXTRA",
        "/Users/Joseph/",
      ]) {
        assert.equal(stubRevText.includes(secret), false, `/api/review-run leaked ${secret}`);
      }
    } finally {
      if (prevRoot === undefined) delete process.env.LEARNINGOS_ROOT;
      else process.env.LEARNINGOS_ROOT = prevRoot;
      if (prevDrillsDir === undefined) delete process.env.DRILLS_DATA_DIR;
      else process.env.DRILLS_DATA_DIR = prevDrillsDir;
      if (prevProgressDir === undefined) delete process.env.PROGRESS_DIR;
      else process.env.PROGRESS_DIR = prevProgressDir;
      if (prevPilot === undefined) delete process.env.LEARNINGOS_PILOT;
      else process.env.LEARNINGOS_PILOT = prevPilot;
      fs.rmSync(stubRoot, { recursive: true, force: true });
    }
  }

  console.log("codeStatus tests passed");
});
