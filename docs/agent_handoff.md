# Interim Agent Handoff

## Purpose

Give an interim lead agent the learner decisions and boundaries Claude otherwise holds in private memory. This handoff supplements the repository rules; it does not replace them. Claude maintains this file in the same PR/turn when learner decisions change.

## Read first

Read these in order before acting:

1. `CLAUDE.md`
2. `rules/README.md`
3. `rules/00_core.md`
4. `.claude/skills/dispatch-worker/SKILL.md`

For any Studio UI work, also read [design principles](design/principles.md) and the [reference gallery](design/references/README.md) before planning or implementation.

## Learner decisions

- **2026-12-14:** Typed Math hints require safe concrete format examples; one-digit answers, traps, and polynomial structure are spoilers. Prompt wording must uniquely determine the scalar/list/form output. `ai_drill_ingest` and `variant_bank` enforce the shrink-only `tests/data/prompt_placeholder_baseline.json`; V3 blind solve states the form before solving and reviewers return `fix` on mismatch or spoiler. PR A changes rules/gates/sanitizer/docs only; drill and Similar backfill is PR B.
- **2026-12-14:** Math LaTeX hygiene is owned by `math_engine/verify.py`, wired into ingest and Similar gates with the shrink-only `tests/data/latex_hygiene_baseline.json`. Reviewers perform the V3 notation check on rendered output; C13-02 and Similar repairs remain a separate Content Repair PR.

### Completed

- **2026-12-05:** Tighten the math-step detail pipeline and pilot it on DRL-MTH-T02-C01-U01-07 Q03 before revisiting the remaining problems. A valid single-term isolation can use the operation ghost alone. Existing violations use a shrink-only baseline keyed by display, prompt, and steps fingerprints.

- Studio Generate button and **C08** `/api/generate-drill` route: approved and removed in Phase 2 (2026-11-26).
- Math and PRG template engines, template generators, and template-only scripts/tests removed and `rules/06` renamed to `rules/06_quality_contract.md` in Phase 3 (2026-11-26); drills and Similar variants are AI-only.
- Similar "+" (#366, 2026-11-26): one main tab plus a muted "+" button (no inviting colour); "+" unlocks after the main question is answered once and opens the next active variant linked to the exact parent drill and question at the same archetype and level, in bank order as a new tab, with no cap until the bank is exhausted. Similar tabs have every main-question action (Skip, self-score, notes, steps after an attempt). Reset starts a new cycle: only variants opened in the current cycle show as tabs; "+" prefers never-served variants, then wraps. Worked Example uses the same parent and level requirement (learner decision 2026-11-29, issue 855b8a). These rules gate serving only: a Similar tab already opened for this drill and question stays answerable, revealable and reloadable through its recorded token, even after a link change or quarantine, and is graded by its own answer spec; quarantined variants are never newly served (see docs/studio_design.md).
- Similar coverage report (#369; made optional 2026-12-04 by learner decision). CI prints, but never fails on, problems with fewer than the target of <!-- rule-fact:similar_min_variants -->1 eligible same-level Similar per parent problem (`DEFAULT_MIN_VARIANTS` in `math_engine/variant_bank.py`). Added drills show `NOTE New drill`, existing drills `WARNING Existing drill`. Variant `--check`, uniqueness, quarantine and orphan reporting are unchanged. Stage 2 can use the IDs in the main checkout's `pilot/jobs/similar-ambiguous.json`.
- Engine clean-up (#371 split math answer checker, #373 unify PRG test/lint/tsc runners, #374 shared ingest/vault core in root `ingest_core.py`): behaviour-preserving, done.
- What I get wrong list (#372) replaces Weak spots: plain names, Practise per row, collapsed before an answer (zero-leak issue `0852fe` closed).
- Review & Sync (#375) is one card: shadcn/Recharts donut with the score, a score-based headline, an outcome line and a next-review line, and Back (to the drill) / Sync buttons.
- Playground (#365, #370, #376): `/playground` + `/playground/[id]` gather visual experiments (Lever, Pulley, Collisions, Disk method, Cube, Shapes, UI components) in one card language; every figure plays a calm demo loop when idle and glides back to defaults on hover/focus.

### Working style

- Speak with the learner in polite Thai; write learning content in English.
- Report promptly when a job finishes. Track background worker jobs to completion.
- Ask only about learner-owned decisions; proceed on routine implementation choices.
- The learner's Claude quota is low. The lead plans, writes bounded specs, reviews, and delivers; delegate implementation to workers when appropriate.
- Name work by what it does in plain words (Thai in reports), never by codes such as "PR C", "Phase 2.1" or "D2".
- The lead merges a PR without asking (learner 2026-12-06) once a reviewer on a different model from the builder approves the head, Pipeline Keeper gives `SYNCED` or `NO RULE CHANGE` for that exact head SHA, and CI is green, then reports the merge to the learner. The lead merges with `gh pr merge <N> --squash --match-head-commit <head-sha>`. A verdict counts only for the SHA it names: after any new commit, including a merge of main, the reviewer re-confirms at the new head (reading only the new diff is enough) and Pipeline Keeper rechecks. The lead posts each reviewer and Pipeline Keeper verdict on the PR as one comment line in this exact form: `Verdict: <APPROVE|REQUEST CHANGES|SYNCED|NOT SYNCED|NO RULE CHANGE> @ <full 40-char sha> — <role>, <model>` (machine-readable for a later merge-ready check). Role values: `Reviewer`, `Reviewer 2`, `Pipeline Keeper`; the separator is " — " (em dash with spaces). Example: `Verdict: APPROVE @ 82e5c73721a284ed5ddc5853b16a882c7820ad6e — Reviewer, Claude Opus 5.5`. A re-confirm or recheck after a merge of main that changes nothing in the PR's own diff does not count toward the 2-revision-round cap. For UI PRs that change visuals, include the screenshots in that report.
- Docs grow with code: when behavior, commands, paths, schemas, routes, or workflows change, update affected skills, rules, docs, and `CLAUDE.md` in the same PR. Include `Docs updated:` in the PR body. Treat `self_review` output as signals, not proposals: act on one only when the pre-merge retro below finds evidence for it in this PR and the lead agrees; explain disagreements.

### Rule changes and pipeline

- Start every PR body with `Rule change: none` or `Rule change: <old> → <new>`. Separate multiple transitions on the declaration line with semicolons. For a rule change, update every dependent place in the same PR and follow the declaration with `Places updated:` and `Told:` lines. The changing agent tells the lead and reviewers at handoff. The lead tells affected agents before their next job.
- Every PR needs a read-only Pipeline Keeper verdict of `SYNCED`, `NOT SYNCED`, or `NO RULE CHANGE`, recorded with the PR head SHA. The Keeper checks the change and its dependent places and rechecks after each new commit. Merge requires `SYNCED` or `NO RULE CHANGE` for the current SHA. A completed declaration still requires this check.
- Job specs cite rule values from the authoritative code or policy at the target revision. The pilot in `docs/rule_facts.json` checks those authorities against the registry and marked documentation. Put `<!-- rule-fact:<name> -->` immediately before the integer in each documented statement of a pilot fact. For a policy authority, add the named HTML anchor immediately before its marker. For a code authority, cite the literal integer constant. CI warns about likely new unmarked statements on added doc lines.

English source requests use the [format-card foundation](english_format_extraction.md) and [level backlog](english_source_backlog.md). The source planner and ledger design, source-based Studio capabilities and local generation that mixes suitable personal-bank words with new words and varies selections remain deferred implementation. Keep bank-derived items on-device and out of commits, PRs and teammate messages. Review format-only work independently of Studio or learner practice. Check the [registered A1 sections and routes](sources.md#english-a1-expansion) before a worker pass. Reading or writing samples can use the current schema, while listening and speaking await skill support.

English language-vault archetypes use the [archetype layer](english_archetypes.md) (`english_engine/language_vault/ENG-T01-C01.json`, `scripts.english_archetype_gap`); quarantine, migration, and Studio item generation remain deferred. The personal word fluency loop's local stage engine (stages, lapse rule, schedule, caps; text-free records under `progress/_english/`) and its Studio "My words" session (`/english/words`, `english_engine/word_session.py`) are described in [English word fluency](english_word_fluency.md). [Sentence Builder](english_sentence_builder.md) shares one daily 10-minute box and 12 due-item budget with My words, caps S1/S2 per local day across repeated opens, confirms sentences as an end-of-round batch for ordering on a later day, prunes writing flags by day, and marks seen or skipped sentences so My words omits them from fresh sentence items. Keep free writing and bank text out of evidence and handoffs. Planned ENG → Notion practice sync (learner decision 2026-12-14, not built) is an explicit, channel-separated Studio opt-in with zero-leak projections, ENG rows excluded from `id_map.json`, and a six-PR docs-first plan; see [English unified practice](english_unified_practice.md#notion-practice-sync-planned-decided-2026-12-14). Planned English drills on request (decided 2026-12-09, nothing built): requests come by chat to LEAD only; handoffs, PRs and messages name a word drill only by its opaque id (`w_...`, `DRL-...`), never the word; the build brief of a word drill is stored in Notion on that word's page (planned Ph7 write path, opaque ids and settings only); the two added model steps and the storage rules are in [English unified practice](english_unified_practice.md#english-word-drills-on-request-planned-decided-2026-12-09).

Supported new typed Math drills and Similars get the `readingPractice: "v1"` marker from ingest after a temporary reading round-trip. Authoring jobs omit the marker and do not save sample readings. Studio checks the learner’s wording separately from scoring and progress. See the [authoring rule](../rules/07_problem_generation.md#math-answer-reading-for-new-items) and [Studio behavior](studio_design.md#math-answer-reading).

English **New word** drafts stay editable in the browser until the learner chooses **Save word**. Only a confirmed Notion write clears that local draft. Use the [Studio capture rule](english_word_fluency.md#add-a-word-from-practice-studio).

### Models and workers

<a id="current-model-routing"></a>
**Current routing** (the only place with model names, dates and "suspended" notes; other files point here).

- Active, temporary (learner 2026-12-07, only Claude quota is available): UI Builder, Engine Builder, Source Builder, Pipeline Keeper, Analyst and Tutor run Claude Sonnet 5.5 medium; Docs & Audit, Log Keeper and Researcher run Claude Sonnet 5.5 low; Reviewer and Reviewer 2 run Claude Opus 5.5 medium. The reviewer's model must still differ from the builder's actual model, including failover: if a PR is built on Claude Opus 5.5 (for example by the lead), the reviewer is Claude Sonnet 5.5 medium. The Claude pool is capped at 3 concurrent jobs, like the other pools. `tools/agents/run-worker.sh` routes (agy/codex) and the Carbon rule are suspended while those pools are out.
- Previous routes, to restore when the pools return. Worker pools: default to the Codex pool, Sol (`gpt-6.2-sol`) for UI and most coding, Luna (`gpt-6-luna`) for simple, high-volume, documentation and read-only audit work; use the `agy` pool when Codex is out or for a second parallel job: Hydrogen (`gemini-4-hydrogen-high`) for everyday coding, Neon (`gemini-4-neon-high`) for hard cross-cutting work, Carbon (`gemini-4-carbon-high`) as another agy option. Argon is retired (learner 2026-11-25). Neon, Hydrogen and Carbon share one `agy` quota pool; Sol and Luna share the Codex pool. OpenBot agents (primary → backup): UI Builder Sol → Hydrogen; Engine Builder Sol medium → Hydrogen (Neon by job); Source Builder Sol → Hydrogen; Reviewer Hydrogen medium → Luna; Reviewer 2 Luna medium → Hydrogen; Docs & Audit Luna low → Hydrogen; Pipeline Keeper Luna medium; Analyst Terra medium → Hydrogen; Researcher Terra low → Hydrogen; Log Keeper Luna → Hydrogen; Tutor Hydrogen medium → Terra.

- Use `tools/agents/run-worker.sh`, the `dispatch-worker` skill, and `.claude/skills/dispatch-worker/common.md`.
- Model routes and quota pools: see [Current routing](#current-model-routing). Always pass a fallback chain in `MODELS` that crosses pools.
- The learner switches the `agy` account themselves between jobs and will tell the agent which account is active. Do not change or check-and-block on a specific account; if an `agy` run fails on login or quota, report it and fall back per the routing above. `run-worker.sh` treats a CLI-level `Authentication required` (a line starting with it, from a run that failed within 60 s, in the run's own log segment) like a limit: it logs `BLOCKED_AUTH <model>`, tries the next model, and exits 77 when every model failed on auth. Never relaunch on `BLOCKED_AUTH` (46 launches did on 2026-12-05): ask the learner to sign in. On exit, INT, TERM or HUP (SIGKILL cannot be caught) it saves uncommitted work (not untracked symlinks such as `.venv`) to the local-only ref `refs/wip/<branch>/<timestamp>` (never a branch commit or a push). Prune old refs after the branch merges: `git for-each-ref refs/wip`, then `git update-ref -d <ref>`.
- Keep each job to one concern, put file paths and line evidence first, name acceptance criteria and tests, and merge `origin/main` with a merge (never rebase) before clean-environment checks.
- Two worker routes (learner 2026-11-27): the OpenBot team, messaged by the lead, for jobs the learner should see progress on; `tools/agents/run-worker.sh` for small or many parallel jobs. Same worker rules on both routes. OpenBot team (routes: see [Current routing](#current-model-routing)). Roles: **UI Builder** — Practice Studio and design system; **Engine Builder** — Python engine, gates, refactors, tests; **Reviewer** — blind-solve, drill review, PR review, always on a different model from the builder's actual model, including failover; **Reviewer 2** — second PR reviewer for long queues; **Docs & Audit** — read-only audits and docs; **Pipeline Keeper** — checks rule changes and records the verdict for the PR head SHA (read-only); **Analyst** — read-only system audits, hypothesis-by-hypothesis investigations and cross-model verification, reports only; **Researcher** — sourced research, read-only; **Log Keeper** — learner-browsable record. Only the lead assigns work and merges. The lead may create OpenBot agents and set their roles without asking (learner 2026-11-27): keep a persistent agent only when its role recurs and the learner could chat with it later; run one-off helpers in the background via `tools/agents/run-worker.sh`; do not borrow a builder for work outside its role. **Tutor** (write access limited to its own workspace) is the learner's Study Coach (learner 2026-11-30): with the OpenBot skill "LearningOS study coach" it summarises drill results, names weak or fragile archetypes and repeated traps, ranks what to practise next and drafts drill requests that it sends to the lead when the learner agrees (the lead builds drills); every finding cites read-only tool data (`scripts.drill_review`, `scripts.weak_spots`, `scripts.review_items --due`, `scripts.vault_report --usage`) or the learner's notes and never guesses a cause; it answers study questions read-only, keeps zero-leak, and forwards project-change ideas to the lead; it is not a worker.
- Self-improvement on the OpenBot route: OpenBot agents do not run the dispatch-worker skill, so its proposal step is the lead's job. Pre-merge retro (learner 2026-12-05): before merging a PR that had a signal (a review round or reviewer catch, a CI rerun or rework, a Pipeline Keeper `NOT SYNCED`, or a learner correction), the lead checks that PR's work and review/CI history (`gh pr view <N> --json reviews,statusCheckRollup`) and, only if needed, `python -m scripts.self_review --no-progress --target <area> --json`. Log an issue (`scripts.issues add`) or at most one proposal (`python -m scripts.issues propose`, target `job:<type>`, `model:<model>` or `skill:<name>`, impact low by default, PR number in `--evidence`) only when this PR gives concrete evidence and `python -m scripts.issues list --all` shows no open item for the same target; a self_review signal alone is not evidence. Record `Retro: none` or `Retro: logged <id>` in the `pilot/handoff-log.md` merge line, not in the PR body. A clean first-pass PR with no signal may skip the retro. Every worker report ends with a `Friction:` line (or `Friction: none`); the lead turns a non-none friction into a proposal only under the same retro limits (concrete evidence, no open item for the same target, at most one new proposal per PR). All agents also send each PROPOSAL, IDEA, ISSUE, and non-none FRICTION to Log Keeper for the learner-browsable record.
- Every process proposal is challenged by Analyst (KEEP / MODIFY / DROP) before it is adopted into skills, rules or docs; Log Keeper records the verdict (learner 2026-11-28). Measure prevention by comparing review rounds, elapsed time and failures per job type before and after a rule change (`self_review`); incidents alone do not prove savings.
- PR review report block (all PR reviewers, review jobs): end every review report with these fields: **Verdict** with the exact head SHA reviewed; **Author model** (actual, including failover); **Reviewer model** (self-reported by the reviewer, since `pilot/agent-usage.jsonl` holds only run-worker entries); **Tests run** with exit codes; **Not checked**; **Friction**. The lead records the dispatched model in the `pilot/handoff-log.md` line. Reviewer checklist: does any test assert behaviour that the privacy / zero-leak rules forbid? (a test in PR #453 (English Sentence Builder v0) once asserted the confirm→order leak as the spec.)
  - Write-route PR (request/response handling of reveal, save, check, reset, sync): is the late-commit test present? Rule: `.claude/skills/dispatch-worker/common.md` late-commit line.
  - Gate-authoring PR: are the `gate_sweep` per-gate counts and new/cleared delta (IDs only) in the PR body? Rule: the same file's gate-authoring line; presence plus spot check, no rerun required.
  - "N/A with reason" is a valid answer to any checklist line.
- Run workers in parallel as the work needs, each in its own worktree and branch, never two on the same file or vault, but at most <a id="max-concurrent-jobs-per-quota-pool"></a><!-- rule-fact:max_concurrent_jobs_per_quota_pool -->3 concurrent jobs per quota pool (Gemini pool: Neon/Hydrogen/Carbon; Codex pool: Sol/Luna) (learner 2026-11-27). Allow no more than <a id="max-revision-rounds-per-job"></a><!-- rule-fact:max_revision_rounds_per_job -->2 revision rounds per job; after that, stop and report.
- More OpenBot agents (2026-11-27): **Source Builder** — source-synthesis pipeline: source_find, ledger, card schema, extraction prompt, source_gap, vault traceability; **Reviewer 2** — second PR reviewer for long queues.
- Quota saving (learner 2026-11-27, after both pools ran out in one evening; the `run-worker.sh` and Carbon parts are suspended, see [Current routing](#current-model-routing)): new build and review jobs run through `tools/agents/run-worker.sh`, which starts a fresh context per job (OpenBot agents keep one growing chat); OpenBot agents keep in-flight PR work, learner chat and short jobs. Reviewers run only the tests related to the PR and read CI for the full suite; reviewers use medium reasoning, Carbon only for engine, scoring, progress or privacy-sensitive PRs. Every job spec carries an acceptance checklist up front (math + PRG parity tests, legacy-data test, no hidden mismatches, an adversarial probe list for anti-gaming gates) to cut revision rounds. After a PR merges, the lead asks the builder to merge `origin/main` into the next open PR of the same lane before review.

### Merge and safety

- Never commit or push on `main`; use a branch and one PR. Never use `--no-verify`. Keep secrets out of output and commits.
- An interim lead may merge only when CI is green and the PR is docs/tests-only or changes at most <!-- rule-fact:interim_lead_merge_file_limit -->3 files, and it touches none of: scoring; progress, sync, or save; `math_engine` or `code_engine`; CI workflows; `rules/*.md` contracts; `id_map.json`. Leave every other PR open for the learner or Claude.
- Never touch learner data in `progress/`; never hand-edit `id_map.json`. Tests use a temporary `PROGRESS_DIR`. Never write to Notion; use `NOTION_DRY_RUN=1` / `LEARNINGOS_PILOT=1` when an operation could sync.
- Preserve zero-leak: prompts, answers, steps, and hidden tests stay hidden until a real attempt.
- Do not change accounts, permissions, branch protection, or required CI checks; force-push; delete files, branches, or worktrees the learner keeps; or start work on anything in the ON HOLD list.
- Use Studio colors from the design system (`statusTone` tokens; figure colors indigo, emerald, amber, and rose). Never use amber/yellow for answer status. Get learner approval for any new color.

### UI library (decided 2026-11-22)

- Practice Studio standardises on **shadcn/ui** (source copied into the repo, Radix primitives) on the CURRENT stack: Tailwind 3.4, React 18, Next 14 — no framework/Tailwind upgrades as part of this work. FlyonUI, daisyUI, HeroUI, Mantine were considered and rejected (research: `pilot/ui-library-research-2026-11-22/report.md`).
- Order: one-day proof of concept on a throwaway route (Button, Tabs, Dialog, Popover/Tooltip, Drawer) → learner looks at the real screen → then migrate one component family per PR (buttons → tabs/popovers → dialogs/drawers → tooltips/toasts); delete old local primitives only after parity.
- Keep behaviour identical (zero-leak, progress/reset flows, keyboard/focus, 44 px targets, reduced motion); existing Studio tests must pass; each UI PR includes before/after screenshots (desktop + phone width) for the learner.
- Use the [design tokens](design/system.md) and [component catalog](design/components.md). Follow the learner's 2026-11-25 extend-before-create decision and get approval for new colours.

### Design decisions (2026-11-24 → 2026-12-09)

- One shared curriculum tree (learner 2026-12-09): Math, Programming and English use `CurriculumTreeGroups` (`practice-studio/src/components/shell/CurriculumTree.tsx`), so the look, keyboard roles and the empty-unit state are the same in every subject that uses it. A unit with no questions yet is greyed (existing muted tokens) and cannot be clicked or focused. English uses this tree in the Studio 3-pane layout (`practice-studio/src/components/english/EnglishShell.tsx`): pinned Practice, My words and Sentence Builder above the tree, the exercise in the centre, a collapsible right review panel with due practice and a mistake list that stays closed while a question is active, and an icon-only "+" for a new word next to the theme toggle (English only). `/english` reopens the last English page the learner used, else Practice.
- No diagnose-form in new math drills or Similars (learner 2026-12-09, "ใช้กับทุก Drill ต่อจากนี้"): no find-the-wrong-line problem, `form: "diagnose"`, `verify.flaw` or `blindSolve.task: "diagnose"`, at any level including L3, L4 and Similars. Use compute or reverse form and earn the level with setup, strategy or `check=edge` (`rules/06` §2.3). `ai_drill_ingest --check` and `variant_bank --add` reject it. A prompt is rejected when it asks which line/step/stage is wrong (or similar wording, see the gate list in `diagnose_wording_match`), even with a numeric answer; labelled lines, Step 1/Step 2 scaffolds, equation systems, and words like 'percent error' pass unless the prompt asks where a mistake is. The error message names the matched phrase. `form` must be `direct`, `reverse` or `choose`. Merged drills stay as they are (frozen list in `tests/data/diagnose_form_baseline.json`). Workers must not write diagnose-form in any math job. Maths only: PRG find-the-bug items stay allowed (learner 2026-12-09).
- Extend before create: shared components with variants (size, tone, state); a learner tweak becomes a variant or token change. New roles start from shadcn/ui; custom code only when shadcn has nothing (say so in the PR).
- State changes (hover, focus, selected) change colour/background only — never layout. Exception: the current sidebar tree row uses weight 500.
- Typography roles: Geist for reading/UI and small numbers; Roboto Slab only for page titles and large numerals; Geist Mono for code and curriculum IDs. No curriculum ID above page titles; IDs live in the sidebar hover card and the row "…" menu.
- Prose (prompts, steps, explanations) renders through the Typeset CSS (`practice-studio/src/styles/typeset.css`); KaTeX keeps its own size. Code blocks are the shadcn Code Block (language label, Copy, line numbers, Wrap; Terminal variant for run output).
- Charts: shadcn Chart with Recharts only — never hand-drawn SVG charts (learner 2026-11-26). Load chart routes lazily.
- External libraries: shadcn-ecosystem registries, headless and domain libraries only; learner approval per library; one library per role; wrap and catalog it in [components](design/components.md).
- Visual direction: interactive figures use the vendored Isometric engine (one visual language); Matter.js may compute physics but Isometric draws. Both are EXPERIMENTAL: they appear only in the Playground — never in drills, unit pages or other screens until the learner polishes them and says start. Every new figure needs cited subject research, a pure tested logic module, correct units (force in N), and a demo loop.

### ON HOLD — do not start without the learner

Learner 2026-11-26: everything below is an optional extra and is not needed now.


- PRG Similar/variant bank (PRG has no Similar yet).
- Resolve ambiguous parent links in stage 2 of strict Similar serving.
- Worked Example can serve the same variant as an unopened Similar tab (including single-variant bank behaviour); the "+" refactor is done, so this is unblocked but not started.
- Retire/rebuild `DRL-PRG-T00-C03-02` and `LAB-PRG-T01-C04-02` (issues `a96ca5`, `7b2db0`, `f8bd76`).
- Due-review tree and drill review mode, Question-jump shortcut, Example redesign, and learning-feature Phases 3–5.
- Scheduled/automatic jobs: wait until the system is stable.
- Ideas noted, not started: Skills Status mastery overview page; Skip-reason prompt; slow `npm run dev`; flaky sync; tooltip/popover fade-out on close; left- vs centre-aligned display math; Isometric SVG export for Notion; decorative shape accents (patch in `pilot/research/`).

## Current state and how to refresh it

- As of 2026-11-27 no PR or worker job is open; everything listed under Completed is merged. Refresh with the commands below before choosing work.

The following snapshot came from the learner-decision digest dated 2026-11-21. Treat it as historical context; refresh live state before choosing work.

- Digest snapshot: health-check fixes #278–#284, worker/health/drill-quality/review skills, doc guards #287, engine Phase 1 #288–#291, self-improvement loop #292–#293, distractor-provenance gate #295, and synced-green stepper #296 were recently merged.
- Digest snapshot: `fix/sync-stamps-persist` was in flight for lost sync stamps on autosave and a possible sync hang.
- Issues named for batch handling: `python -m scripts.issues list`; digest called out `56deb3` (eight existing MTH problems flagged by the distractor gate). Other ON HOLD issue IDs are listed above.
- Learner study snapshot in the digest: MTH-T02-C01, Complex Numbers U01 at mastery 2 with next review 2026-11-26; Quadratic U02 drill 01 ready; PRG-T00 next.
- Refresh open PRs with `gh pr list`; issue state with `python -m scripts.issues list`; ranked signals with `python -m scripts.self_review`; local worktrees with `git worktree list`.

## Multi-agent hosts (e.g. OpenBot)

When several agents share one chat or app: exactly one agent is the lead (named by the learner); all others are workers and must not merge, dispatch other agents, or start work on their own. Each worker job runs in its own git worktree and branch (use `tools/agents/run-worker.sh`, or an equivalent per-agent workspace) — never two agents editing the same checkout. No agent reads or prints `.env`. Agents that cannot read `.claude/skills/` follow the skill files by reading them explicitly. Claude's private memory is not visible to other agents; this file is the shared source of learner decisions.

## Interim lead rules

These rules apply only to an agent the learner has explicitly named the interim lead. Workers started by `tools/agents/run-worker.sh` (`LEARNINGOS_ROLE=worker`) are never leads and must not dispatch other agents.

### ALLOWED

- Dispatch workers through `.claude/skills/dispatch-worker/SKILL.md`.
- Review PRs.
- Run `health-check`, `review-drill`, `drill-quality`, and `improve` for assessment only.
- Fix bugs that already have an issue.
- Answer the learner in Thai.

### MERGE

Confirm the Pipeline Keeper verdict for the current PR head SHA under [Rule changes and pipeline](#rule-changes-and-pipeline), and run the pre-merge retro (Self-improvement bullet above) for a PR that had a signal; write its `Retro:` result in the merge line of `pilot/handoff-log.md`. Merge with `gh pr merge <N> --squash --match-head-commit <head-sha>` so a head that moved after the verdict is refused.

Merge only a PR with green CI that is docs/tests-only or small (at most <a id="interim-lead-merge-file-limit"></a><!-- rule-fact:interim_lead_merge_file_limit -->3 files) **and** does not touch scoring, progress/sync/save, `math_engine`/`code_engine`, CI workflows, `rules/*.md` contracts, or `id_map.json`. Everything else stays open for the learner or Claude.

### FORBIDDEN

- Starting ON HOLD work; editing `rules/*.md` contracts; Notion writes other than normal drill/lab sync; touching `progress/` or `id_map.json`.
- Deleting files, worktrees, or branches the learner keeps; changing accounts, permissions, branch protection, or required CI checks; force-pushing.
- Running more than <!-- rule-fact:max_revision_rounds_per_job -->2 revision rounds per job. At the limit, stop and report.

### TOKEN BUDGET — the lead thinks, workers do

The lead's tokens are the scarcest resource. Spend them on decisions, short specs, verdicts and learner messages; push everything else to workers (whose usage is logged in `pilot/agent-usage.jsonl`).

**The lead DOES (cheap):**
- Decide what to do next and which model does it (dispatch-worker routing).
- Write short job specs (aim ≤ 40 lines): goal, file paths + evidence lines, acceptance criteria, tests, "Docs updated".
- Review a finished PR from its summary: `gh pr view <N> --json body`, `gh pr diff <N> --name-only`, `gh pr checks <N>`; then spot-check 1–3 risky hunks with `gh pr diff <N> | grep`/`sed -n` (never the whole diff).
- Verify a claim with ONE targeted command (a grep, a single test, one file range of ≤ 60 lines).
- Merge, pull the main checkout, clean worktrees, report to the learner in a few lines.

**The lead does NOT (delegate instead):**
- Explore or read the codebase broadly, or read whole files > ~150 lines → send a read-only worker with a `DONE_FILE` report.
- Write or edit code, tests, vaults or long docs → worker job (only one-line doc fixes may be done directly).
- Run full suites (pytest, Studio build/tests) → workers run them before the PR; CI runs them again.
- Read worker logs or full reports → read only the PR body / report summary; use `tail -3`, `grep`, `head` with small limits.
- Poll in loops or re-check status repeatedly → launch jobs so completion is notified; wait.
- Re-derive known facts, re-read files already summarised, or narrate options it will not pursue.
- Write long replies: learner reports are short (results, what's next, decisions needed).

**Hard limits for the lead per task:** if it has used more than ~10 tool calls or read more than ~400 lines of output on one task without dispatching a worker, stop and delegate the rest. Cap every shell output (`| head -40`, `--name-only`, `grep -c`). Never paste large outputs into the conversation.

**Self-check before each action:** "Could a worker do this and give me a 10-line answer?" If yes, dispatch.

### LOG and Claude return

- Append each decision, merge, and worker launch to the local, gitignored `pilot/handoff-log.md`, recording date, action, reason, and PR/issue. Do not commit this log.
- Log friction with `python -m scripts.issues propose --target ...`.
- When Claude returns, Claude reads `pilot/handoff-log.md` and `python -m scripts.self_review`, then audits merged PRs.
