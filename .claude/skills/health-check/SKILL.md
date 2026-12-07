---
name: health-check
description: Run a read-only LearningOS health audit, then prepare a ranked Thai fix plan. Use when the learner says "ตรวจสุขภาพระบบ" or "health check".
---

# Health check

Audit only. Do not change application or curriculum files during the audit. Speak to the learner in polite Thai; write worker reports in English and the final report in Thai. Follow `.claude/skills/dispatch-worker/SKILL.md` for worker setup, routing, and lifecycle.

## 1. Pin the audit

- Resolve `MAIN` from `git worktree list`, capture `AUDIT_SHA=$(git -C "$MAIN" rev-parse HEAD)` once, and pass it to every check and worker. Create `$MAIN/pilot/health-<YYYY-MM-DD>/logs/`; do not inspect or modify learner `progress/`.
- Record `AUDIT_SHA`, date, commands, exit statuses, and skipped checks in `checks.md`. Workers use isolated worktrees at `AUDIT_SHA`; do not audit a moving checkout or ephemeral sibling worktrees. Read-only references to main-checkout `.env`/`sources/` may be passed by absolute path when needed; never copy `.env` or learner data.
- Never write to Notion. Do not globally export `LEARNINGOS_PILOT=1` or `NOTION_DRY_RUN=1` into checks. Pytest sets a per-test `PROGRESS_DIR`, clears ambient Notion credentials, and blocks in-process `urllib` requests. Run it with an OS guard as described below to cover subprocesses.

## 2. Run automated checks (no AI)

Run in one clean, dedicated worktree at `AUDIT_SHA`, with required local dependencies linked read-only where practical (for example `.venv` and `practice-studio/node_modules`). Save category logs under `logs/`. Preserve full failure tracebacks and useful diagnostic metadata; never redact the error that explains a failure.

1. `.venv/bin/ruff check .` and `.venv/bin/ruff format --check .`.
2. Create a dedicated scratch directory outside both the main checkout and the audit worktree. Use it for `TMPDIR` and put any explicit pytest base inside it. Link the shared lint toolkit's `node_modules` (under `tools/lint`, in the main checkout) read-only into the audit worktree (like `.venv`), or ESLint and the React drill runner fail for a missing install. Keep the test logs in the dated audit folder. Verify the guard denies a subprocess read and write against a synthetic file before running the suite. Remove the external scratch directory after the checks.
   - **Run A (guarded):** `env -u LEARNINGOS_PILOT -u NOTION_DRY_RUN -u NOTION_TOKEN .venv/bin/python -m pytest -n auto -q --tb=long --junitxml=<audit>/logs/pytest-a.xml` inside an OS sandbox (for example, `sandbox-exec` on macOS). Deny read and write access to both checkouts' `progress/`, `pilot/progress/`, and real `.env*` files, and deny outbound IP network access. Use a disposable runner with those paths absent and networking disabled if an OS sandbox is unavailable.
   - **Prove the cause (inside the outer guard, before Run B):** run `/usr/bin/sandbox-exec -p '(version 1)(allow default)' /usr/bin/true` and record its `sandbox_apply: Operation not permitted`. macOS refuses a nested Seatbelt, so tests that start their own `sandbox-exec` (`code_engine/sandbox.py`) fail in Run A. The test output shows only the `SandboxUnavailableError` sentence (`sandbox.py:993-995`), because the probe at `sandbox.py:192-207` drops stderr. If the probe succeeds, there is no nested-sandbox failure and no Run B.
   - **Run B (nested-sandbox rerun):** `.venv/bin/python -m scripts.nested_sandbox_ids <audit>/logs/pytest-a.xml > <audit>/logs/run-b-ids.txt` selects only failed node IDs whose failure contains that exact sentence and whose file is on its reviewed allowlist. Rerun exactly those IDs serially (`-p no:xdist`) outside the outer Seatbelt with the same `env -u LEARNINGOS_PILOT -u NOTION_DRY_RUN -u NOTION_TOKEN`, external `TMPDIR` and `--basetemp`, and unchanged `tests/conftest.py`. All other failures stay real failures. Run B is limited to the allowlisted files and is not fully sandboxed: `tests/conftest.py` still sets a per-test `PROGRESS_DIR`, clears `NOTION_TOKEN`, blocks in-process `urllib`, and rejects a `TMPDIR`/basetemp inside a checkout, and the runners' own Seatbelt (`code_engine/sandbox.py`, `_build_seatbelt_profile`) denies network, `.env*`/`progress/`/`sources/`/`drills/data/` reads and writes outside the per-run sandbox. But named tests (`tests/test_prg_workspace_safety.py:90` `npm run lint`, `:437` `npm run check:q01`, `:526` `python -m code_engine.test_runner`; `tests/test_sandbox_sigterm_race.py:204,343` driver `python -c` children) run trusted repo tools unsandboxed on synthetic tmp input with the inherited tmp `PROGRESS_DIR` and cleared `NOTION_TOKEN`. A test file that is new to the Run B set needs a review before it is rerun or added to the allowlist.
   - Record both runs and the cause probe (command, exit status, pass/fail counts, selected count) in `checks.md`. A Run A failure not selected for Run B, or any Run B failure, is a real failure; the verdict is Run A with only selected failures, plus Run B passing. If Run B cannot run, record the check as incomplete, never as passed.
3. In `practice-studio/`: `npm run lint`, `npm run build`, and `npm run test:telemetry`.
4. `.venv/bin/python -m code_engine.quality_checks --check-vaults` and `.venv/bin/python -m code_engine.lint_check --all`.
5. For every `labs/LAB-*/`, run `npm run check:reference`; report each lab result.
6. Run `.venv/bin/python -m math_engine.variant_bank --check <file> --no-originality` for every `drills/variants/*.json`. Run `.venv/bin/python -m math_engine.variant_bank --coverage-gate` as a coverage report (informational) and `--coverage <active MTH unit>` for active math units. Summarize only failures and coverage gaps below three.
7. Run `.venv/bin/python scripts/audit_solution_leaks.py` and `.venv/bin/python scripts/audit_solution_leaks.py --display` separately. The default is the gate; display findings are advisory. Do not quote flagged prompt or answer text.
8. Import `UNITS_DB` from `notion_sync.id_map` (a code constant, not an `id_map.json` key) and query it read-only with `notion_sync.id_map.query_all` (paginated) for `Status = In progress`. Map each page to its unit code through the `Full ID` property (`notion_sync.id_map.prop_text`), skipping archived pages and `RETIRED-*` codes as `notion_sync/id_map.py` does. With 0 active units, record 0 pages audited (not a FAIL) and skip the audit command. Otherwise run `.venv/bin/python -m scripts.page_audit --exact --with-parent-chapters <UNIT_CODE>... >> logs/page-audit.log 2>&1` once for all active units. It adds each unit's parent chapter once and never descends into sibling units; keep `2>&1` because a parent chapter missing from `id_map.json` is reported on stderr only. Never use the recursive form (`page_audit <CHAPTER>`) here. An unknown unit code exits 2. Report counts and only FAIL/WARN pages. If Notion is unavailable, record the check as skipped.
9. Run `.venv/bin/python -m scripts.issues list`; retain open-issue `id`, `kind`, `severity`, `where`, and one-line `what` in logs. Never include learner progress contents.
10. Do not run `scripts.source_find <UNIT> --plan`: it writes to `sources/_index/`. Use `scripts.source_find.find_unregistered_source_folders("$MAIN/sources")` for the read-only registry/folder check, and validate existing `sources/_cores/*.jsonl` cards in memory with `math_engine.source_cores.validate_core_card`; report unregistered folders and invalid cards only.
11. Compare drill/lab IDs and active references against `id_map.json` using read-only inspection. Report missing/orphaned IDs, invalid unit/chapter/reference keys, duplicate Notion page IDs, and active references to `RETIRED-*`. Never edit `id_map.json`.
12. Read-only git hygiene: check `core.hooksPath`, tracked `.env*`, `progress/`, `pilot/`, `scratch/`, and `sources/` files; list worktrees and merged-branch candidates without removing anything.
13. Run `.venv/bin/python -m scripts.doc_refs` to verify paths, module commands, CLI flags, npm scripts, and skill references across skills, rules, and docs.
14. Run `.venv/bin/python -m scripts.self_review --no-progress --compare-at <YYYY-MM-DD> --json` (read-only) to collect ranked auto-signals and the before/after delta table from the issue log, the main checkout's `pilot/agent-usage.jsonl`, merged PR rework, and `doc_refs`. Use `--usage PATH` to select a different usage log. The report identifies the usage source and whether it exists. Use the latest `since` date in `docs/self_review_addressed.json` as the default comparison boundary when no date is supplied. Include the comparison table in the Thai report, and list post-boundary runs with fewer than five runs as insufficient data.

- Use `python -m scripts.source_gap <UNIT> --no-progress` for any source gap audit. This leaves bridge eligibility unassessed.

## 3. Launch read-only worker audits

- Use isolated worktrees pinned at `AUDIT_SHA`, one unique absolute `DONE_FILE` per report under the dated folder, and bounded prompts. Make reports English with severity, exact `file:line`, reproducible evidence, impact, suggested scoped fix, and a proposed fix-PR mapping.
- Make each area churn-aware: start with `git log --since=<last audit date> --stat` (use the latest dated health/review audit; state if none exists), then inspect changed/high-churn files plus subsystem coverage. Audit current code, not only the diff.
- **Area A — Runtime correctness** (`correctness.md`; Hydrogen or Neon): TypeScript/Python state and scoring parity; save/sync and server-owned field preservation; review, Similar/variants, bridge scope; source synthesis/originality and drill quality; PRG review/lab pipeline; `notion_sync` behavior and dry-run/pilot guards. Recheck open findings from prior audits as fixed/open/regressed.
- **Area B — Drift and delivery controls** (`drift.md`; Luna): `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, `rules/`, `docs/`, `.claude/skills/`, relevant memory notes, CI workflows, `tests/conftest.py`, and `.githooks/`. Check test markers against CI path filters, lab coverage, env isolation, hooks, and secret/progress path hygiene. Use `location | doc says | current reality (file:line) | fix | learner decision?`.
- **Area C — Studio API security and zero-leak** (`api-security.md`; Hydrogen or Neon): inspect all 17 routes in `practice-studio/src/app/api/**` for `isSafeId` and path containment, response leaks of answers/steps/hidden test names, and preservation of server-owned fields. Include PRG review/lab pipeline, `notion_sync`, CI/hooks, and `conftest.py` boundaries where they intersect API behavior; coordinate overlaps with Areas A/B.
- Model routing follows `.claude/skills/dispatch-worker/SKILL.md`: Neon for cross-cutting correctness, Hydrogen for focused correctness/API review, Luna for documentation/drift. For **every** drift finding, verify it again against current `main` before reporting; drop findings disproved by current main and historical-design, stale-path, or timestamp-only noise (including recent verification dates whose commands still match). Record the verified current-main location/evidence.
- Never use detached shell backgrounding. Track workers to completion and inspect every report. Do not delete worktrees or branches during the audit.

## 4. Verify and merge findings into a plan

- Recheck surprising failures and every worker finding against its cited current source. Separate **confirmed** findings (reproduced or directly evidenced) from **plausible** risks (credible but unverified); keep new issues separate from prior-audit carryovers. Drop history/timestamp noise.
- Write `$MAIN/pilot/health-<date>/report.md` in polite Thai. Include `AUDIT_SHA`, date, concise automated-check totals with only failing/warning items, the self-review before/after delta table, ranked findings with evidence and impact, top `scripts.self_review` improvement proposals, skipped checks, and missing evidence.
- Map every finding to one bounded proposed fix PR (or explicitly state why no fix PR is proposed). Group only independent findings with non-overlapping scope; identify learner-owned decisions and the decision needed. Keep confirmed findings distinct from plausible risks and cleanup.
- Do not fix findings unless the learner explicitly says to fix them. After writing the report, remove only temporary audit worktrees created for this run; preserve all other worktrees and branches.

## 5. Safety and report boundary

- Read-only audit: never write to Notion, `progress/`, drills, vaults, `id_map.json`, or source materials, including `sources/_index/`. Write audit artifacts only under the dated `pilot/health-*` folder.
- Never log drill/variant answers, worked-solution steps, hidden test code/assertions, `.env` values, or learner progress contents. Keep full pytest failure tracebacks, CLI stderr/exit codes, page-audit FAIL/WARN lines, and issue metadata listed in §2; these diagnostics are not secrets.
- Preserve mock UI data and any worktree/branch the learner asked to keep.

## Final check

- [ ] `checks.md`, worker reports, and `report.md` refer to the same `AUDIT_SHA`.
- [ ] Report contains check outcomes, confirmed vs plausible findings, top `scripts.self_review` proposals, a fix-PR mapping for each finding, learner decisions, and skipped/missing checks.
- [ ] No Notion writes, learner data, answer/step/hidden-test content, or temporary audit processes remain.

## Self-review

After the run, compare the outcome against this skill's goal. For each friction (unclear step, missing tool, gate miss, rework, reviewer catch, or learner correction) that has concrete evidence from this run and no open item for the same target in `.venv/bin/python -m scripts.issues list --all`, log `.venv/bin/python -m scripts.issues propose --target skill:health-check --evidence "<what happened>" --proposal "<concrete change>"` (or `.venv/bin/python -m scripts.issues add --kind <kind> --severity batch --source author --where <where> --what "<what>" --target skill:health-check`). If the fix is a small, scoped edit to this `SKILL.md`, make it in the same PR. If the run ends in a PR, this is that PR's pre-merge retro (`docs/agent_handoff.md`, Self-improvement): at most one new proposal per PR, and a `self_review` signal alone is not evidence.
