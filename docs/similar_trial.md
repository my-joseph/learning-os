# Similar trial

Similars are optional (learner decision 2026-12-04). The reporting target is <!-- rule-fact:similar_min_variants -->1 eligible Similar per parent problem. New Similar tabs, Worked Example picks, and coverage reports require an explicit link to that parent drill and question at the same archetype and level. Linked active legacy stock qualifies. Opened Similar tabs in the current cycle stay available through their saved progress tokens, including if their variant is later quarantined. Check whether Worked Example has already used the available variant before estimating availability. The learner can request a near-repeat through Similar or broader practice in a scoped drill. The coverage gate only reports shortfalls (`NOTE` for added drills, `WARNING` for existing ones) and never fails CI; a Similar that exists must still pass every variant gate. A problem with no Similar shows no Similar tab, and a request returns an empty, exhausted state. A missing event base SHA or an all-zero SHA makes every drill new for this comparison.

## Authoring a parameter instance

The trial supports one family, `radical-equation-v1`, for the L3 radical-equation case check. It uses four bounded positive integer parameters named `a`, `b`, `d`, and `c`. The family requires two distinct rational candidates, exactly one real solution, and rejection of the same candidate class. It rules out denominator and coefficient degeneracies and trivial cancellation or guesses. Its numeric answer and worked path retain the same form as the independently checked parent. Other families, free-form edits, new contexts and context changes use the full workflow in [rule 07](../rules/07_problem_generation.md).

Authors can use `python -m math_engine.variant_bank --instance-template A B D C` to render a candidate parent problem for the full blind-solve and review workflow. Ingest that parent as a regular drill problem or variant after it passes independently. Keep the template's wording and steps. Use its drill problem locator (`DRL-.../Q...`) or the ID of an active reviewed variant in the destination bank with a valid drill parent link. The generated instance stores the drill parent link and its separate certification source.

In the usual `--add` draft, an instance entry contains only `parameterInstance`. Within it, supply `parent` and a `parameters` object with the four integer values. The bank computes the item and its provenance. Use `--sources-dir` to select the local source cache when needed. The batch is saved only after uniqueness, leak, quality, distractor provenance and originality checks pass. Missing originality data requires the full authoring workflow. On an ordinary draft entry, provide `parentDrillId` and `parentProblemId`. The `--check` command requires both fields when the canonical Git base supplies no legacy evidence. This applies to external banks. With `--add` you can instead supply `parentProblem: "DRILL/QID"` and the bank writes both fields. A new, changed or removed story requires a fresh independent context verdict and review.

New typed MTH Similars, including generated parameter instances, use the same temporary reading check as new drill items. Support is checked on the instance's own answer. The bank saves only the version marker when supported. See [the authoring rule](../rules/07_problem_generation.md#math-answer-reading-for-new-items).

## Linking legacy banks

Run `python -m math_engine.variant_bank --link-parents <UNIT|all>` for an ID-only preview. Add `--apply` to write unique links and record ambiguous variant IDs with their candidate drill problem IDs in the main checkout's `pilot/jobs/similar-ambiguous.json`. Only active variants participate in the migration. Entries with no current candidate are listed as orphans.

## Measurement

For each authoring batch, record aggregate requested and ready counts, elapsed authoring time and time to fulfil, failed checks by kind, and tokens split into uncached input, cache reads, cache writes when reported, and output. Mark missing metrics as unmeasured and keep raw prompts, answers and learner records out of the log. Report any observed stock exhaustion and voluntary learner feedback separately. Use these observations to describe the trial. The sample provides no causal estimate of cost savings, retention or mastery.
### Placeholder contract

Generated typed-answer Similar items inherit the zero-leak `inputHint` and answer-form contract in [rules/07_problem_generation.md](../rules/07_problem_generation.md#math-placeholder-and-answer-form-clarity-contract); the public Studio fallback remains in `practice-studio/src/lib/redact.ts` (`computeSafePlaceholder`).

