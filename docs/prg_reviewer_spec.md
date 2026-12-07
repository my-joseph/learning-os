# PRG Code Reviewer — spec v1 (2026-11-16)

Status: implemented (R1–R4 complete; Studio review UI and multi-milestone project lab reviews are live).

## Why

Tests only prove that code does the right thing for the inputs they try. The learner also needs to know whether the code is
well built: names, one job per function, no hidden mutation, honest error handling, no needless complexity. Until now the
"review" step (`code_engine/review.py`) only copies a prompt to the clipboard: no fixed criteria, no record, nothing that
stops badly structured code from passing. This spec replaces that with a review that has fixed criteria, blocks a pass,
and keeps data.

## Verdict

A problem is **passed** only when all three layers agree:

| Layer | Checks | Run by | Deterministic |
| :-- | :-- | :-- | :-- |
| 1. Tests | Behaviour: visible tests + hidden tests (from the drill JSON, run in a temp dir) | `node --test` | yes |
| 2. Lint & types | Measurable smells: see rule set below; TypeScript also `tsc --strict --noEmit` | ESLint, tsc | yes |
| 3. Design review | What a tool cannot judge, against the archetype's rubric | Claude (`review-code` skill) | rubric-bound |

For a lab milestone, the visible and hidden suites each need a complete passing report. A missing suite or a runner
failure blocks the verdict, and hidden failures appear only in aggregate. Terminal drill submit (`npm run submit`) uses the
same complete-report rule: a scheduled suite with no complete report, or with no real test case, is one failed case and the question is Needs Retry. Runner-level failures are flagged as synthetic cases, so the declared-count case is not added twice for the same suite. Strict Node runs execute one scheduled test file per invocation under `--frozen-intrinsics` through a runner-controlled harness and authenticated report pipe separate from learner stdout/stderr, verifying clean module load, bounded/typed leaf-event metadata, and summary consistency, and grading directly from validated leaf events without post-import JUnit replay (never relying on test titles or 1:1 line/column heuristics); a file that fails to load, registers no tests, or emits missing, malformed, or inconsistent metadata becomes one synthetic suite failure and never counts as a caught trap mutant. When any
layer fails, the verdict is **revise**. Each submission is one attempt.

## Runner isolation (`code_engine/sandbox.py`)

Automated Layer 1 and Layer 2 execution (`code_engine.test_runner`, `code_engine.submit`, `code_engine.review_run`, `code_engine.lab_ingest`, `code_engine.verify`, `code_engine.lint_check`, `code_engine.ai_drill_ingest`, `labs/common/submit_lab.py`) runs through one shared isolation helper (`code_engine/sandbox.py`), and Studio's `/api/run-tests` and `/api/review-run` routes scrub their child Python environment and enforce process-group timeouts and output bounds via `practice-studio/src/lib/runnerEnv.ts`:

- **Scrubbed environment:** Allowlist only (`PATH`, `HOME`/`TMPDIR` inside the per-run temp directory, locale, `TZ`, `CI`, `NO_COLOR`, plus explicit non-secret vars such as `LAB_SRC_DIR`). Never inherits `NOTION_TOKEN`, `NOTION_DATABASE_ID`, `NODE_OPTIONS`, or other credentials.
- **Symlink-safe ephemeral copy & trusted tool configs:** Drill workspaces, lab `src`, and validated test files are checked for symlinks and root containment before staging into a per-run temp directory outside the repository. Layer 2 ESLint and `tsc` run on staged copies with freshly generated canonical configs (ignoring learner-writable `eslint.config.*` and `tsconfig.json`), and `labs/common/submit_lab.py` runs discovered `tests/*.test.{ts,js}` via `run_node_isolated` and `tests/*.test.tsx` via `run_vitest_isolated` without any `/bin/sh -c` fallback.
- **Workspace and lab file selection:** Review uses the current problem's `workspaceFile` when present. Legacy drill review uses the generated filename for the problem and environment. Lab `visibleTests` patterns select files directly under `tests/`. The Python containment check also covers materialization targets, including optional files before they are created.
- **Resource, timeout, process-group, and output bounds:** POSIX `resource.setrlimit` (`RLIMIT_CPU`, `RLIMIT_FSIZE`, `RLIMIT_NOFILE`, `RLIMIT_CORE`), V8 `--max-old-space-size`, wall-time timeouts and exit cleanup that sweep the entire POSIX process group (`SIGTERM` then unconditional `SIGKILL` sweep, with `SIGTERM`/`SIGINT` forwarding across `start_new_session=True`), and hard byte caps on stdout/stderr.
- **Fail-closed OS/runtime confinement & platform limits:**
  - Direct Node runs (`node`, `node --test --test-isolation=none`, one test file per process) require Node 24 `--permission` with `--allow-fs-read` and `--allow-fs-write` restricted to the per-run sandbox (blocking outside reads/writes, `child_process`, and `worker_threads` on both macOS and Linux CI), failing closed with `SandboxUnavailableError` if unavailable.
  - On macOS, `/usr/bin/sandbox-exec` (Seatbelt) wraps all runners (including Vitest, ESLint, and `tsc`) to confine all writes to the per-run sandbox, deny `file-read*` of `.env`/`.env.*`, `progress/`, `pilot/progress/`, `sources/`, `issues/`, `drills/data/`, and `labs/_reference/` (across both the active checkout and git main checkout when running in a worktree) plus sensitive user home paths (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.config`, etc.), and deny network access (restricting Unix sockets to the per-run sandbox). Missing Seatbelt on macOS fails closed with `SandboxUnavailableError`.
  - On Linux, `unshare -r -n` removes network access when unprivileged user namespaces are allowed by the host kernel. Where unprivileged user namespaces or OS filesystem confinement are restricted without root (for example under Ubuntu AppArmor in CI), degradation is explicitly logged once to `stderr` and recorded on `SandboxResult`; direct Node runs still enforce `--permission`, and all runners still enforce scrubbed env, ephemeral temp-copy `cwd`, `setrlimit`, output caps, and process-group kill.

## Layer 2 — lint rule set (one config, repo root)

Shared rules in `tools/lint/base.js`; each drill workspace gets `eslint.config.mjs` (`.mjs` because drill code may be CommonJS) and each lab an `eslint.config.js`, so VS Code shows the same warnings
while the learner types (the ESLint extension picks it up). Tooling is installed once (root `package.json` dev deps), never
per workspace.

Errors (block a pass): `no-var`, `prefer-const`, `eqeqeq`, `no-unused-vars`, `no-param-reassign` (with `props: true`:
no mutation of arguments), `consistent-return`, `no-implicit-coercion`, `require-await`, `no-shadow`,
`no-unreachable`, `complexity` (max 8), `max-depth` (3), `max-params` (4), `max-lines-per-function` (40, skip blank and
comments). TypeScript adds `@typescript-eslint/no-explicit-any`, `no-floating-promises`, `no-misused-promises`,
`strict-boolean-expressions` (from T01-C02 on).

A drill may switch a rule off only with a reason in its spec (`lintOverrides: [{rule, reason}]`), e.g. a "fix the
mutation bug" drill whose starter mutates on purpose.

## Layer 3 — rubric

### Where the criteria live

Each archetype in `code_engine/reasoning_vault/<CHAPTER>.json` gets `qualityChecks`:

```json
"qualityChecks": [
  {"id": "QC-nullish-default", "check": "Defaults use ?? (or an explicit null/undefined test), never ||",
   "why": "|| replaces valid 0, false and '' with the default", "severity": "must"},
  {"id": "QC-guard-first", "check": "Invalid input is rejected at the top with early returns",
   "why": "the happy path stays flat and readable", "severity": "should"}
]
```

Plus a short universal list that applies to every problem (`code_engine/quality_checks.json`):

| id | check | severity |
| :-- | :-- | :-- |
| U-names | Names say what a value is or what a function does; no `data`, `temp`, `x` for domain values | must |
| U-one-job | Each learner-authored function does one job; pre-existing starter scaffolding is not a refactoring requirement | should (must from L3) |
| U-no-input-mutation | Arguments are not mutated unless the spec says so | must |
| U-errors | Errors are thrown or returned on purpose; best-effort cleanup may preserve an already-settled result | must |
| U-no-magic | Domain literals or values shared across uses become named constants; a one-use defensive bound is not automatically magic | should |
| U-no-dead-code | No commented-out code, unused branches or leftover `console.log` | should |
| U-simplest | No needless cleverness (nested ternaries, needless `reduce`); starter helpers are not learner design absent a structural task | should |
| U-no-floating-promise | Await or handle promises when the caller's contract depends on completion, including async cleanup in `finally` | must |
| U-no-special-case-patch | No branch keyed to one input just to pass a test (added after the PRG pilot, 2026-11-16) | must |
| U-no-shared-mutable-state | No module-level mutable state shared by all callers (added after the PRG pilot, 2026-11-16) | must |

`must` blocks a pass; `should` is advice and never blocks. Taste (brace style, `for` vs `forEach` when both are clear)
is not a finding at all.

Review applies to learner-authored changes. A static prediction array in a `predict-output` problem is judged by its tests; implementation-oriented continuation-order checks apply only when the learner implements asynchronous control flow.

### Review rules (the skill enforces them)

1. Every finding names a check id, a line, what is wrong and **why it matters**. No finding without a check id; a
   reviewer who wants a new criterion proposes it for the vault instead.
2. Hints, not rewrites: at most one line of code in a finding, and never the full solution. The question form is
   preferred ("What does `timeoutSec || 30` return when `timeoutSec` is 0?").
3. The reference solution is shown only after a pass, next to the learner's code, with one paragraph on the differences
   worth noticing (not a ranking).
4. After a pass, the learner answers one "explain" question (step 4 of the practice loop: why does it work, what would
   break it). The answer is recorded, not graded by tests.
5. The learner may dispute a finding. A dispute is logged with `python -m scripts.issues add` and the finding does not
   block while it is open. Upheld disputes change the rubric, so the same mistake is not repeated by the reviewer.

### Calibration (gates at drill ingest)

- The reference solution must pass layer 1 and 2 and have zero `must` findings from layer 3.
- Every `must` check in a drill's archetypes needs at least one **known-bad variant** (a short code snippet in the vault)
  that the check catches, so a check that never fires is visible. These variants double as mutation tests.

## Record (learner progress, not the drill file)

Each attempt is appended to the problem's `state.reviews[]` in `progress/<DRILL_ID>.json` under the [shared per-drill writer lock](../rules/01_arch.md). The stored shape is shown below.

```json
{"at": "2026-11-16T10:00:00Z", "attempt": 2, "codeHash": "sha256:…",
 "tests": {"passed": 9, "total": 10, "failed": ["[Q01-HIDDEN-T02] …"]},
 "lint": [{"rule": "no-param-reassign", "line": 12}],
 "findings": [{"check": "U-no-input-mutation", "severity": "must", "line": 12, "note": "…"}],
 "verdict": "revise", "explain": null, "disputes": []}
```

`scripts/weak_spots.py` counts check ids and lint rules across attempts ("you mutated an argument in 4 of the last 6
problems") and picks the next drill's archetypes from them, as it does for math traps. Mastery written to Notion counts a
problem as correct only on a pass.

## Who runs it

- Layers 1 and 2: `npm run check` in the workspace (and the Studio button later) — instant, free.
- Layer 3: the learner asks Claude in Claude Code ("ตรวจโค้ด DRL-PRG-… Q01"); the `review-code` skill runs layers 1–2,
  reads the code, the archetype rubric and the past review records, writes the review and the record. No paid API calls.
- The workspace README says how to ask for a review; `code_engine/review.py`'s clipboard prompt is retired.

## Build order (each one PR)

| PR | Content | By | Status |
| :-- | :-- | :-- | :-- |
| R1 | ESLint + tsc toolkit (`tools/lint/`), `npm run check` in generated workspaces and the lab, tests | Gemini | done |
| R2 | `qualityChecks` schema, universal list, backfill for the 3 PRG vaults, ingest gates (reference clean, known-bad caught) | Gemini, rubric content reviewed by Claude | done |
| R3 | `state.reviews[]` record + `scripts/review_record.py` CLI + weak_spots/mastery reading it, tests | Gemini | done |
| R4 | `review-code` skill (this document's rules), retire `code_engine/review.py` | Claude | done (`.claude/skills/review-code/SKILL.md`; clipboard prompt retired in R3) |

### R1 deviations from v1 draft
- **Isolated `tools/lint/` instead of repo-root `package.json`:** `practice-studio/` uses ESLint 8 + `.eslintrc` via `next lint`, so ESLint 9 + `typescript-eslint` + `typescript` + `globals` live in `tools/lint/` and each generated workspace / lab imports `prgConfig` from `tools/lint/base.js`.
- **Test-file allowances:** `*.test.*` relaxes `max-lines-per-function` and `max-params`, and `@typescript-eslint/no-floating-promises` allowlists `node:test` lifecycle calls (`test`, `describe`, `it`, `before`, `after`, `beforeEach`, `afterEach`) via `allowForKnownSafeCalls`.
- **Unused stub parameters:** `no-unused-vars` / `@typescript-eslint/no-unused-vars` ignores `^_`-prefixed names (`argsIgnorePattern: "^_"`), and starter code stubs prefix unused parameters with `_` rather than relaxing `no-unused-vars`.
- **Per-workspace `tsconfig.json`:** TypeScript workspaces and `LAB-PRG-T01-C04-02` include a `tsconfig.json` (`strict: true`, `noEmit: true`) so `projectService` and `tsc --noEmit` run deterministically without `allowDefaultProject` file-count limits.

### R2 deviations from v1 draft
- **`knownBad` on every check (including `should`):** Rather than restricting `knownBad` to `must` checks only, every universal and archetype `qualityChecks` entry includes `knownBad: { code, caughtBy }` (`"lint:<rule-id>"` or `"review"` — `"test"` is rejected because behaviour belongs in `hiddenTests`, not `qualityChecks`), and `python -m code_engine.quality_checks --check-vaults` + ingest verify that every `"lint:<rule-id>"` snippet actually triggers that ESLint rule. Checks may also include an optional `accepted` list of acceptable implementations as reviewer hints, while the check itself states a property of the code rather than a mandated API.
- **Ingest Layer 3 calibration scope:** At ingest, `code_engine/ai_drill_ingest.py` validates archetype `qualityChecks`, verifies `lint:<rule-id>` `knownBad` snippets, and runs Layer 2 ESLint (`lint_drill_doc`) on every problem's `solutionCode`; running an LLM review on `solutionCode` at ingest is left manual/out of scope per the no-paid-API-calls rule.

### R3 deviations from v1 draft
- **Per-finding `disputed` + stored `code` & `typecheck`:** Instead of a top-level `disputes: []` array on the review record, each disputed finding carries `disputed: {reason, issueId}` directly so `compute_verdict` and `weak_spots.py` can ignore disputed findings per-item; records also store `code` (full source text) and `typecheck: [{line, message}]` alongside `lint`.
- **Clipboard prompt retired in R3:** `code_engine/review.py`, `labs/common/review.py`, and `code_engine/workspace.py`'s README text were updated in R3 (ahead of R4) to point learners to `review code <DRILL_ID> <QID>` and `python -m code_engine.review_run`.

## Beyond v1 (implemented)

Studio UI for reviews is now live in `practice-studio/` (`CodeDashboard.tsx`, with separate `/math` and `/code` workspaces), and multi-milestone project labs use the same rubric per milestone via `code_engine.review_run`, `scripts.review_record`, `review-code`, and `code_engine.lab_ingest`.

Vault archetypes derived from source cards may record the contributing card IDs in `sourceCards`. The vault checker validates the list format. Use the source gap report to check whether its IDs resolve locally because source card files are gitignored.
