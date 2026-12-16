# 01_ARCH — Learning Architecture, Database Relations & Progress Tracking

**Module Code:** `RULES-ARCH`  
**Applies To:** Notion database schemas, properties, relations, page hierarchies, and progress tracking  
**Prerequisite:** Must adhere to `rules/00_core.md`  

---

## PART 1 — Three-Level Learning Hierarchy

The Learning System enforces three primary learning levels:

### 1. Topic
Represents an overall subject, learning track, or major learning goal. Its content should explain:
- What the Topic is about.
- Why it matters.
- Overall learning goals.
- Measurable learning outcomes.
- Related Chapters and their progress.
- Learning sequence and dependencies.
- Relevant Resources.
- Overall review and reflection.

### 2. Chapter
Represents a major learning section within a Topic. Its content should explain:
- The Chapter's role within its parent Topic.
- Chapter objectives and expected competencies.
- Important concepts and relationships.
- Related Units and their learning sequence.
- Prerequisites and dependencies where relevant.
- Relevant Resources.
- Suitable practice and review activities.

### 3. Unit
Represents an individual concept, skill, or learning objective. Its content should explain:
- The specific concept or skill.
- Core explanations and important details.
- Examples, demonstrations, diagrams, or code where appropriate.
- Practical exercises and application.
- Active Recall questions.
- Completion criteria.
- Mastery and review guidance.

---

## PART 2 — Relationships, Completeness & Mentions

### 4. Hierarchy & Relationship Invariants
Maintain the strict hierarchy:
$$\text{Topic} \longrightarrow \text{Chapters} \longrightarrow \text{Units}$$
- Resources must be connected to the relevant learning levels through existing relations.
- Do not create or infer relationships without evidence.

### 5. Property & Resource Relation Completeness Rule
When inspecting a Topic, Chapter, Unit, or Resource, always evaluate all database properties (such as `Goal`, `Objective`, `Completion Criteria`, `Learning Objective`, `Expected Output`, `Sources`, and `Resources` relations) to determine whether empty fields should be populated.
- If a Topic, Chapter, or Unit references a source (e.g., via the `Sources` property or an unlinked row in `Learning Resources`), AI must ensure the `Learning Resources` entry has complete metadata (`Resource title`, `Resource ID`, `Type`, `Topic / Area`, `URL`, `Key Notes`, `Last Reviewed`) and must link the `Resources` relation across all relevant levels (`Topic ↔ Resource`, `Chapters ↔ Resource`, `Units ↔ Resource`).

### 6. Inline Page Mention & Link Verification Rule
Whenever page content references any record ID that exists in the workspace (`Topic ID`, `Chapter ID`, `Unit ID`, `Full ID`, or `Resource ID` — such as [[MTH-T01-C08]], [[PHY-T01-C19]], [[PRG-T01-C02-U03]], or [[R012]]), AI must insert a clickable Notion page mention (`mention` of type `page`) rather than plain text.
- **Verify All Inline Mentions Render Properly:** Ensure that page mentions inside bold headings, callouts, and nested list items are properly tokenized as Notion `mention` objects and never left as raw double-bracketed IDs.
- Always inspect the saved page blocks after generation to confirm zero unresolved link tokens remain (`unlinked = 0`).

---

## PART 3 — Learning Progress & Mastery (Two Dimensions)

### 7. Separate Learning Progress from Mastery
The system tracks two distinct dimensions that must never be conflated:

#### Learning Progress — `Status`
`Status` represents progress through initial learning. Use the existing `Status` options and their established meanings:
- `Not started`
- `In progress`
- `Pending Review`
- `Done`
*Do not use `Status` to represent long-term memory retention.*

#### Knowledge Mastery — `Mastery (0–4)`
`Mastery` represents the learner's current ability to recall, explain, and apply knowledge independently:
- **0 — Unranked / No Recall:** Not yet tested or completely unable to retrieve.
- **1 — Familiar:** Requires heavy prompting; recognizes terms but cannot derive or write independently.
- **2 — Competent with Guidance:** Solves standard textbook problems; occasional calculation or syntax slip.
- **3 — Autonomous & Fluent:** Rapidly solves unseen problems; correctly identifies edge cases and traps.
- **4 — Mastered / Intuitive:** Effortless recall, explains first principles simply (Feynman), synthesizes across subjects.

*Mastery must be assessed through actual recall and application, not familiarity alone. A Unit may remain `Done` even when its `Mastery` decreases over time. Do not change `Status` simply because the learner has forgotten previously learned material.*

### 7a. Scoring contract
The scoring rule is specified authoritatively in [`docs/studio_design.md`](../docs/studio_design.md), **“Scoring rule”**, and implemented by `practice-studio/src/lib/scoring.ts` and `progress_store.score_problem`. Apply these outcomes to the current cycle only:
- First-try clean correct: `1.0`.
- Otherwise-correct (retry, help, or partial credit): `0.5`.
- Wrong or skipped: `0`.
- PRG work awaiting review: `null` until a review supplies a score.
- Lock an item after a correct check. Reset starts a new cycle at `cycleStartedAt` and retains prior history. A write that names an older cycle, or an older Similar `generation` (Reset increments it), is rejected with 409. Every Similar write names its `generation` (a missing or stale one is 409), and a token Reset keeps a bounded `operationId` receipt so a replay returns the committed generation. Similar Steps need current-generation evidence (a substantive check or Skip) at both the mutation and the read, and a worked example never reuses an item reserved for Try. Retried help writes with the same `operationId` are recorded once. A retried Reset or Reset all with the same `operationId` returns the committed cycle (`replayed`), and a client that gets a timeout or 409 re-reads the saved state and adopts the server cycle.
- Reset retains learner-selected mistake tags and clears checker-added tags from earlier cycles.
- Deleting a local drill from the Practice Studio removes its canonical content JSON only. It retains the learner's progress file and drill workspace; future autosaves for that deleted drill are rejected, so no orphan progress is recreated.
- Drill and lab content, review schedules, and learner progress are opened as regular files within their configured storage boundaries. Readers skip unsafe file entries. Writes to an unsafe progress path fail before replacing a record.
- Python and Practice Studio share a per-drill writer lock at `progress/<DRILL_ID>.json.lock` in the selected progress directory. Each writer reads, merges, and atomically replaces the JSON under that lock. Readers use the committed JSON and skip lock entries. A writer waits up to 2 seconds for a busy lock. A dead owner or a lock at least 30 seconds old can be reclaimed, and the previous owner loses the ability to publish its temporary file. Release the lock before any await, network call, or subprocess.
- Self-score may only lower an automatic score; it cannot raise a wrong/skipped result.
- Marking a diverged step adds a note only and does not change the score.

**Manual timer persistence boundary.** Main Math/PHY and PRG questions may correct the current cycle's aggregate timer through the serialized `POST /api/reveal` route using `action: "set-duration"`, `version: 1`, `cycleStartedAt`, a bounded operation ID, and an integer `durationMs` from 0 through 86,400,000 ms. The route is not valid for English, Similar, or Daily Review items. The write, cycle fence, and idempotency receipt lookup happen together under the per-drill progress lock; a stale cycle returns 409 without writing. The write replaces only `durationMs` and appends a bounded, text-free `durationEditReceipts` entry. `/api/save-state` is never allowed to overwrite either server-owned timer field. Automatic attempt telemetry remains capped at 600,000 ms.

**Math answer reading.** A typed Math drill question or Similar with explicit public `readingPractice: "v1"` may show an optional English wording field below the primary answer. The learner can leave it blank and submit Math as usual. A wording check is read-only and does not count as an attempt, score, help, or evidence for Steps or review. Neither input from the wording check is retained in progress, logs, or Notion. PRG follows its existing scoring and answer workflow.

When wording here and the named scoring rule differ, use the authoritative scoring rule and update this summary in the same documentation change.

### 8. Spaced Review Properties & Intervals
Where available in the database, use:
- `Mastery (0–4)`
- `Last Reviewed`
- `Next Review`

Do not create duplicate properties if equivalent properties already exist. The current evidence-based unit schedule is 2 / 5 / 17 / 45 days for Mastery 1 / 2 / 3 / 4 respectively. This unit-level schedule is separate from the per-item schedule in §9a.

### 9. Spaced Review Workflow
A review session should follow this sequence:
1. Recall without opening notes.
2. Explain the concept in the learner's own words.
3. Apply the knowledge through an exercise or example.
4. Check notes and Resources.
5. Identify forgotten or misunderstood concepts.
6. Update `Mastery`.
7. Update `Last Reviewed`.
8. Schedule `Next Review`.

The Review Queue view should surface Units whose `Next Review` date is due.

Studio reports a failed unit review as part of a partial Notion sync and retries each affected unit individually. The sync stamp advances after all required writes succeed. A drill-page create whose response is lost is reconciled by querying the Drill ID before any new create, and a sync stops with a recoverable failure when it cannot confirm the page. When several active drill pages share one Drill ID, the sync uses the lowest page id and Studio shows a warning. When a retry replaces a trashed drill page, the sync repoints the drill-page mention in its own dated Mistake Log entry and changes nothing else in that section.

After a successful sync, the Studio Review & Sync card shows the recorded unit mastery and next review date when available. A drill that covers several units shows the earliest next review with that unit's mastery.

`[code]` Drill practice updates these automatically: when a drill with an attempt is synced, `notion_sync.drill_sync.update_unit_reviews` writes, for every unit the drill covers, an evidence-based `Mastery (0–4)` from the learner's last 10 items in that unit (`scripts.weak_spots.evaluate_mastery` / `suggest_mastery(..., return_cap=True)` and `review_update`: 1 under 50%; 3 when at least 3 recent L3+ items average ≥ 70%, no weak spot is open, and the unit has at least one correct L4+ item with no hint ("challenge"); otherwise 2), `Last Reviewed` = the attempt date, and `Next Review` = attempt date + 2 / 5 / 17 / 45 days for Mastery 1 / 2 / 3 / 4. Assisted items (hints, equation set-up, or solution steps revealed before answering) are weighted at half of fluent items (`0.5` vs `1.0`) and never qualify as the L4+ challenge, capping Mastery at 2 and returning a cap reason so Practice Studio can display why a unit is capped. Drills cannot show Mastery 4 (Feynman explanation, cross-subject synthesis): only the learner sets 4, and a learner-set 4 is kept while the evidence still says 3.
`[code]` Math steps may carry the optional display fields `op` (one operation applied to both sides of the previous line), `work` (ordered working lines before the result) `group` (a heading above a contiguous run of steps) and `state` (an optional "Current equations" box on a group's last step). They live inside `steps[]`, so Studio redaction hides them until the steps unlock, worked examples keep them (`formatWorkedExampleVariant`), and Notion sync does not export them. Rules: [03_stem §1](03_stem.md). Studio display: see docs/studio_design.md "Math step display".

### 9a. Per-item review engine
Unit Mastery in Notion (§8–9) and the per-item review engine are two separate review layers. Do not replace one schedule with the other.

The per-item engine is implemented in `scripts/review_items.py` and `practice-studio/src/lib/reviewItems.ts`. Parity is checked by `practice-studio/tests/reviewItemsParity.test.ts`. It stores item schedules in `progress/review_items.json` (pilot: `pilot/progress/review_items.json`) and uses five review stages with intervals of **1 / 3 / 7 / 16 / 35 days**. Correct without help advances one stage, correct with help keeps the stage, and wrong halves the stage (floor, minimum 1) and makes the item due tomorrow. The CLI labels this as `review stage N/5` and includes `reviewStage` alongside the legacy `level` in each JSON item. Storage and the Studio API use `level` for this stage. In `scripts.drill_review`, `level` is problem difficulty.

The engine orders due work by priority and supports interleaving. Daily Review starts a server cycle on the first practice action and resumes unfinished cycles after reload. A practice reset keeps the item's prior schedule. Reset in an unfinished Daily Review cycle also retains any hint or equation set-up already opened. Completion uses the first substantive check or explicit Skip and its server event date. Same-day retries keep that day's existing level, due date, and outcome. The engine isolates variants from the original item's score and review item. It also supports the current review scopes and bridge items. Item-level schedule state stays in `review_items.json` / progress storage; it is not the Notion unit Mastery property or the unit cache `progress/_review_schedule.json`.

Studio’s **Practise** action uses `/review?scope=mistake:<key>` with an opaque key for recorded misses in a single workspace. This scope allows early practice in a session of up to eight items. It does not add items to Due today and uses the same completion and same-day scheduling rules.

Similar sessions are stored under `problems[qid].variants` in drill progress. `similarSlots` is the ordered array of opaque tokens for opened practice tabs and can grow until the bank is exhausted. New Similar tabs and Worked Example picks require an active variant linked to the exact parent drill and problem at the same archetype and level. Quarantine (`status: "quarantined"` on a variant or bank) excludes variants from new picks. Opened Similar tabs retain their current-cycle order and can be reopened, checked and revealed even after the link or quarantine status changes. The server verifies the opaque token for the exact drill and problem against saved progress and grades using the recorded variant ID’s answer specification. Legacy reservations without a serve or attempt remain eligible for opening on demand. Review and stepper practice counts include every Similar tab attempted in the current cycle.

**Timer display vs recorded duration (Studio):** recorded per-attempt `durationMs` is capped at 10 min (600000 ms) for stats protection; the on-screen question timer is not capped. It counts real time past 10:00 and shows a red over-time cue (see `docs/studio_design.md`, Question timer). The question clock stops once the problem is locked after a correct answer, and a page refresh resumes the in-progress attempt from `sessionStorage` without adding closed or hidden time (same section). A faint **Reset question timer** button next to the clock (`onResetTimer`, hidden when locked, on Similar tabs, and in Daily Review) restarts that question's visible clock at `00:00` (surviving page refresh) while keeping recorded `durationMs` in progress. While a clock runs the page holds a Screen Wake Lock (`useScreenWakeLock`: released on pause, lock, leaving quiz and after 30 min without input; silent no-op without the API), and a paused question's text fades to `opacity-subtle`; neither changes timing or recorded `durationMs` (`docs/studio_design.md`, Question timer).

Manual correction is a separate current-cycle write: the main Math/PHY/PRG timer may use `POST /api/reveal` `set-duration` (0–86,400,000 ms) with a cycle fence and bounded idempotency receipt. It replaces only the aggregate timer under the per-drill lock; `/api/save-state` cannot change it. Similar, Daily Review, and English timers remain excluded.

**Assist reveal deadline (Studio):** the "Loading steps…" and equation set-up spinners always end. The progress save, recovery and each `/api/reveal` fetch have an 8 s deadline, and a 25 s ceiling covers the whole reveal (including the queue wait); a request that never answers becomes an inline warning with Retry, and a late reply cannot restart the spinner, on the main question and in Daily Review (see `docs/studio_design.md`, Similar and Daily Review).

### 10. English Studio routes

ENG → Notion practice sync PR 5 and PR 6 are built as strictly opt-in from the English Studio, channel-separated, and zero-leak; Phase 1 still has no automatic live learner sync. `POST /api/english/sync-notion` accepts only a validated unit/channel/dry-run body, uses a per-channel lock and counts-only responses, and combined mode sends independent Reading and Writing requests. It uses one stable `DRILLS_DB` row per `unit × skillChannel`, excludes `ENG-PRAC-*` and `DRL-ENG-*` from `id_map.json`, and aggregates `review:<channel>` sessions cross-unit without guessing unmapped unit mastery. English Unit `Mastery (0–4)`, `Last Reviewed` and `Next Review` use a conservative dedicated ENG evidence rule and the ENG 1/3/7/16/35-day review loop, separate from Math `weak_spots`, `review_items` and `_review_schedule.json`; the text-free Unit due data is stored under `progress/_english/unit_review_schedule.json`. See [English unified practice — Notion practice sync](../docs/english_unified_practice.md#notion-practice-sync-planned-decided-2026-12-14).

For the shared typed-answer `inputHint`/placeholder contract and Studio redaction fallback, see [07_problem_generation.md § Math placeholder and answer-form clarity contract](07_problem_generation.md#math-placeholder-and-answer-form-clarity-contract) and `practice-studio/src/lib/redact.ts` (`computeSafePlaceholder`).

The English A1 profile practice surface uses `/english/[unit]` and `GET` / `POST /api/english/[unit]`, with the curriculum code as the route parameter (currently `ENG-T01-C01-U04`). Keep English in `practice-studio/src/lib/english/` with separate public item types, a server-only unit bank, and its evaluator. Do not route English through `practice-studio/src/lib/routes.ts`, the MTH/PRG drills API, or MTH/PRG review and progress storage. Stage B answers, checklist choices, and writing drafts stay in page state and clear on refresh; the unit route does not write learner data, call a model, or send writing to analytics.

For this English API, unknown unit codes return 404. The API bounds and validates submitted answers before evaluation and returns feedback only from POST.

Planned English drills on request (Ph2, not built; decided 2026-12-09, see [English unified practice](../docs/english_unified_practice.md#english-word-drills-on-request-planned-decided-2026-12-09)): an English drill list endpoint and drill route feed `CurriculumTreeGroups`. English never uses the MTH/PRG drills API, `DrillListItem` or `routes.ts`, English drills never go in `id_map.json`, and the English drill root is separate from `DRILLS_DATA_DIR`. Unit drills are committed; word drills live only in a gitignored local English root under `progress/_english/`. The trigger is chat to LEAD only; the Studio gets no button or queue. Planned (Ph7): each word drill's build brief (opaque ids and settings only, no items) is written to Notion on that word's page in the learner's Vocabulary database, a new engine-to-Notion write beyond `vocab_bank add`; never to the repo. Results stay local.

Subjects: the Studio subject picker reads one config, `practice-studio/src/lib/subjects.ts` (`SUBJECTS`; adding a subject is one entry). English is a subject but NOT a drill `Workspace`: `Workspace` stays `"math" | "code"` and English is still not routed through `routes.ts`. Every `/english/*` page runs inside the Studio 3-pane shell (`practice-studio/src/app/english/layout.tsx` wraps `practice-studio/src/components/english/EnglishShell.tsx`: same sidebar tree, pinned Practice, My words and Sentence Builder rows, the right review panel (`practice-studio/src/components/english/ReviewPanel.tsx`: Due today, Practise, What I get wrong; below 1024 px it opens as a Drawer), English as current subject). English stays outside `Workspace` and `routes.ts`, and all `/english/*` URLs keep working.

The Studio sidebar tree (Topic → Chapter → Unit → item) is one shared component, `CurriculumTreeGroups` in `practice-studio/src/components/shell/CurriculumTree.tsx`, used by Math, Programming and English. A unit with no questions yet is shown greyed and cannot be selected or focused. English adds a skill row under each unit (Reading, Writing, Listening, Mixed) through the same component (`PickerSetEntry.disabled`, a `skill` visible row at depth 4); Listening and any skill with no items are greyed the same way, and Mixed needs both Reading and Writing.

`/english` opens the last-used English page, else Practice (`practice-studio/src/components/english/EnglishHome.tsx`); the sidebar tree opens reading, writing and mixed practice at `/english/practice?unit=ENG-Txx-Cxx-Uxx&channel=reading|writing|mixed` (both values allowlisted, anything else ignored; the page has no unit picker or channel choice, and a bare `/english/practice` moves to the last practised or first available unit and skill), the personal word session `/english/words` ("My words") with `GET` / `POST /api/english/words`, and a unit's Stage B writing drill (`/english/<unit>`, for example "Write a profile"), which appears as a leaf under that unit's Writing skill in the tree and opens in the centre (it makes Writing available even when the bank has no writing items; Mixed still needs both bank skills). The read-only `GET /api/english/curriculum` (`practice-studio/src/app/api/english/curriculum/route.ts`) sends the unit list from the `id_map.json` titles for the sidebar tree: titles and codes only, no ids or answers. The My words session is a separate surface for vocabulary practice. It calls the Python bridge `english_engine/word_session.py` (one JSON request on stdin, one reply on stdout, an allowlisted environment) and makes no model calls. It writes only text-free records (opaque ids, results, latency, flags, dates, plus a hint ledger of opaque session and item ids) to the gitignored `progress/_english/`, through the bridge's lock file and `save_store`; it never writes MTH/PRG progress. It reads the local snapshot and the learner's optional `usage_checks.json` from the same folder, refusing any path outside it. A server-side lapse counts misses on separate local days, not page loads. The route sends no answer key, accepted set or other learner word to the client (the plan and summary hold opaque ids and counts, and only one key-free item is sent at a time), and `POST` accepts only same-origin `application/json` with validated fields. See `docs/english_word_fluency.md`. The unified practice blueprint and implementation status is in [English unified practice](../docs/english_unified_practice.md); steps 2, 3, 4a, 4b-1, 4b-2 and 4c are built (4c is the Studio page `/english/practice` with `GET` / `POST /api/english/practice`, which calls `english_engine.unified_session` through `runPracticeBridge`, forwards only allowlisted fields, never sends `today` or `fresh`, keeps guided writing text in the browser and sends guided answers only as `{cmd, sessionId, itemId, checks:[bool]}`; the review commands `review_due`, `wrong_list` and `review_practice {skillChannel}` are allowlisted too, their replies are cut to `{name, skillChannel, misses, recurring}` and `{dueCount, byChannel}` by `practice-studio/src/lib/english/reviewRows.ts`, the page reads `?review=reading|writing` (allowlisted, anything else ignored), and an empty review is the `nothing_to_review` 409 error): the word-match record (`english_engine/word_matches.py`, local `progress/_english/word_matches.json` and `word_match_salt`, counts-only CLI `python -m english_engine.word_matches coverage|delta --dry-run`, no model call), the matcher and cross-model reviewer (`english_engine/word_match_run.py`, `python -m english_engine.word_match_run match [--limit N] [--dry-run]`, the first English model call: `claude` CLI headless with no tools, sending only `word`, `pos` and `meaning` of non-Draft words, counts-only output), the unified practice results store (`english_engine/unified_results.py`, local `progress/_english/unified_results.json`, idempotent per `(sessionId, itemId)`, load-time shape / write-time vault validation, compacted at 90 days / 2,000 recent rows, unit results never feed `word_stages.json` or `sentences.json` (planned Ph8, not built: word-drill results move the word's My words stage), counts-only CLI `python -m english_engine.unified_results summary [--json]`), and the reading item bank, builder and session bridge (`english_engine/item_banks/ENG-T01-C01-reading.json` covered by `archetype_vault` privacy scan, `english_engine/unified_items.py` with no personal bank word read at all, and `english_engine/unified_session.py` storing text-free sessions in gitignored `progress/_english/unified_sessions.json` via the stdin/stdout JSON bridge `python -m english_engine.unified_session`, single-lock idempotent write to `unified_results.json`, never touching `word_stages.json` or `sentences.json`; bridge commands `units`, `start`, `start_combined`, `item`, `answer`, `summary`, `combined_summary`, `review_due`, `wrong_list`, `review_practice`), the Ph1 review loop (`english_engine/unified_review.py` with text-free gitignored `progress/_english/unified_review.json` keyed by unit × archetype × channel × `trapTag`, fed from the `answer` path under the same lock, stages at the Math intervals 1/3/7/16/35 days, no learner, word or item text), plus the Chapter 2 banks (`ENG-T01-C02-reading.json`, `ENG-T01-C02-writing.json`, units U01, U02 and U04; U03 and U05 are `draft` archetypes with no items and are not listed; only `reviewed` archetypes serve items and reach the word matcher (`archetype_vault.is_reviewed`), status is an allowlist checked at load, and a typed gap ignores one trailing `.`, `?` or `!`), plus the writing bank (`ENG-T01-C01-writing.json`: typed gap, token order, edit mechanics auto-graded locally; guided mini-paragraph and dialogue accept only `{cmd, sessionId, itemId, checks:[bool]}` and record `self_checked`, so learner text never reaches the server), combined Reading → Writing as two independent sessions (`start_combined`, `combined_summary`), no client-supplied `today` (server clock only), and `fresh` that never discards an unfinished same-day session.

Unified practice uses the shared Math choice, navigation and timer components. **Previous** and **Next** can open unanswered served items in either direction. The `item` command accepts an optional `itemId` for a served item of the same session. `answer` accepts any unanswered served item in an eligible session, subject to the hidden-form exception below. `cursor` points to the first unanswered index, and `done` means every item is answered. The route cuts the `progress` list in `start` and `item` replies to opaque `{itemId, answered}` pairs. Unfinished drafts and display timing live in page memory for the round. See [Studio question navigation and timer](../docs/studio_design.md#question-timer).

During testing it serves only `mc`, `gap-fill` and `short-writing` without a rubric, as configured by `SERVED_RESPONSE_FORMS` in `english_engine/unified_items.py`. Hidden forms stay in the banks. A hidden item ID or an answer to an old session with an unanswered hidden item returns `stale_item` before any attempt is written. Opening practice again replaces the affected session when a served item is available.

The My words bridge and route reject answers that normalize to empty before grading or reserving a due slot. Speed item loads and answers use the shared daily clock and zero due slots. English practice files and the lock shared with vocabulary capture use regular-file containment at the active progress root, including `PROGRESS_DIR`. English JSON writes use unique temporary files and atomic replacement under the shared lock.

[Sentence Builder](../docs/english_sentence_builder.md) lives at `/english/sentences`. Its `GET` / `POST /api/english/sentences` bridge writes only opaque IDs, dated confirmation choices, shared daily time-box/budget and round state, dates and writing check flags (pruned by local day) to the gitignored `progress/_english/sentences.json`. POST accepts bounded same-origin JSON and passes validated fields through stdin with an allowlisted environment. The original stays server-side during the chunk exercise until a check. The accepted order set stays server-side. Confirmations happen as an end-of-round batch ("Check these sentences for next time"), and a sentence confirmed in a round is never ordered earlier than the next local day. The route retains no free writing and reads neither private scene field. It shares one 10-minute box and 12 due-item budget per local day with My words, caps S1/S2 per local day across repeated opens, and writes no word-stage or spontaneous-use evidence. Both seen (served as shuffled chunks) and skipped sentences stop supplying fresh My words sentence-choice or sentence-cloze items (and skipped sentences are omitted from the stage-1 meet card and writing overlap checks).

The **New word** dialog on English pages keeps **Save as draft** entries in browser storage. Drafts can be reopened and edited in the same browser and never reach practice or Notion. Only **Save word** and its explicit duplicate confirmation submit to `POST /api/english/vocab`. The same-origin JSON body is capped at 8 KiB and accepts `New word`, `Learning` and `Pending review`. The bridge runs `english_engine.vocab_bank add --stdin-json` in an allowlisted environment and returns only sync and recall eligibility status or a defined error code with `Cache-Control: no-store`. A confirmed Notion write removes the local draft even if the local snapshot update fails. An uncertain write keeps the draft and requires the learner to check Notion before retrying. The CLI still supports legacy Notion `Draft` entries, and My words, Sentence Builder and the gap report skip those entries until the learner finishes and syncs them.
