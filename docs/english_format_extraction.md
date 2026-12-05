# English format extraction foundation

This foundation defines the format-card contract, local migration and catalogue checks. Section planning, extraction workers, persistent ledger, originality comparison, and format-card-driven Studio or practice generation are future work. Practice built directly from the learner's own vocabulary bank (My words, [Sentence Builder](english_sentence_builder.md)) is separate from this foundation and does not use format cards. The existing math and programming source commands do not support English, and their PDF discovery skips the English source folders.

Use the [A1 route allowlist](sources.md#english-a1-expansion) for manual, source-free format review. Registered beginner or mixed sections require a task-level judgment. Registering a listening or speaking resource does not grant a supported skill value or convert it to reading.

## Format card v1

The [JSON Schema](../english_engine/format_schema.json) governs the combined catalogue. The task description includes a stable kebab-case format ID, name, skill, stimulus relationship, instruction pattern, response type, checking contract, traps, accessibility notes and personal vocabulary eligibility. Each string is at most 200 Unicode code points, including nested entries. The schema rejects extra keys. Arrays that describe provenance, traps and access needs must be populated. An editorial review checks that descriptions convey reusable interactions and contain no source wording, text, translations, distinctive arrangements, names, numbers, options, images, audio or answers from the source.

Source references are bibliographic metadata, with public HTTPS URL, registered section ID, activity locator, rights and allowed use. Reject credential-bearing URLs and unrecognised query parameters. The portable catalogue does not contain private file paths, query secrets or source material. Store pilot and ongoing cards only in gitignored `sources/_cores/`. Treat checked source files and local indexes as separate from card and CI inputs. Rights and allowed processing are attached to the specific section, asset and route, under the [registry](sources.md#english-source-families). Registration for manual personal use supplies no permission for scraping, bulk download, remote AI processing, or distribution of copies. Use answer keys only to confirm how a format is checked.

Keep the check version, mode, case handling, punctuation handling and credit policy explicit. Use `unverified` for pilot behavior that awaits a grading decision. Choice, multi-select and matching compare IDs. Ordering compares sequences, and typed answers can compare a fixed result or accepted alternatives. General structured or writing interactions may need self-check or advisory review. The schema and catalogue invariants check structure and policy consistency. Independent review is required for source fidelity, rights, pedagogy and accessibility.

### Identity and level evidence

A format ID identifies a skill, its relationship to the stimulus, interaction and versioned check. Examples, publisher, source level and topic do not enter the ID. An exact interaction observed at two levels shares an ID even when the authored item differs in vocabulary and support. If a new requirement changes the construct being checked, use a distinct ID. Preserve the previous ID as an alias for a true merge. For a split, keep a migration record of the retired ID, successor IDs and which observations moved. Refuse ambiguous observation moves or collisions pending explicit review. The supplied merge helper only unions observations with the same ID and contract and rejects conflicting evidence. Apply reviewed evidence corrections as replacement operations, with an audit record, when the ledger is implemented.

Use one stable section ID per resource edition and bounded section. Record page or activity range for PDFs and exact URL path plus heading or anchor for HTML. A whole book, unit or exam part qualifies as one section only when the claim and permission cover it. Use the pair of section ID and activity locator to scope each observation, with the band distinguishing separate valid observations of a mixed resource. Keep publisher level evidence and judgments distinct.

- `sourceBand` records a specific publisher level or `unlabelled`. Publisher evidence records the claim, link, activity coverage and verification status. A course or test-part claim applies at its stated scope. It does not establish the difficulty of each task.
- `observedLevels` is the ordered set of bands from verified publisher observations. A1 and B2 leave A2 and B1 unobserved. Revoked or unverified evidence contributes no observed band.
- `judgedLevels` stores project judgments with band, reason, reviewer, mapping version and approval status. A judged band can support planning after approval of the exact activities, without being counted as publisher-observed. Exam and score labels are separate registry metadata. IELTS, TOEIC, CU-TEP and Thai grade or exam labels do not supply CEFR bands by themselves.
- `personalVocabEligible` is a suitability signal for authoring. It supplies neither level evidence nor usage evidence.

### Pilot migration

The pre-foundation pilot used the number 1 for a draft shape with a single `cefr` authoring target. It was never a released schema. Detect the pilot by the presence of that field. Published v1 has no `cefr` field. Keep the pilot IDs and every provenance field. Assign deterministic temporary section IDs from the public asset and activity locator. On future registry adoption, map them to the registered section IDs and retain the old IDs as aliases. The migration uses the old format identifier as the initial stimulus relationship label, and leaves unspecified grading policy unverified.

The pilot has 30 A1-targeted cards, of which 22 carry reported A1 publisher labels and 8 lack one. Seven of the eight have only unlabelled references. The other has A2 plus unlabelled references. All eight migrate to an explicit unverified A1 judgment with the reason that there is no matching labelled reference. Retain original A2 observations as A2 evidence. Existing reported labels remain visible in the metadata and enter `observedLevels` once their precise scope is verified. The two A2-targeted extensions stay outside A1 coverage. Keep the pre-foundation JSONL as a local rollback source. The migration helper accepts reviewed evidence for exact reference keys, writes a separate local catalogue and refuses overwrites. The local pilot migrated to `sources/_cores/ENG-formats-v1.jsonl` with 32 IDs and 58 references, including 22 with verified A1 publisher labels and eight unverified A1 targets. Verification establishes the publisher's scoped claim, while exact candidate activity approval remains a future planner step.

## Planned level selection and ledger

The future English plan requires an exact level. Its intended interface is `source_find ENG --plan --level A1`. It selects all eligible registered sections matching A1 across families, then applies deterministic ranking, family diversity and budgets. A verified publisher mapping or an approved project judgment must cover the exact spans chosen. Split mixed sections at their activity boundary. Exclude answer-key-only, unresolved, scope-only and restricted routes from the extraction queue. Preflight permissions before index reads, caching and resume. Movers and Flyers share one asset but remain separate section IDs for A1 and A2. Unmapped exam parts remain visible in the [backlog](english_source_backlog.md).

Key the ledger by `(sectionId, level)`. Freshness combines a source hash or relevant asset revision and a canonical structural schema hash, extraction prompt hash and rules version. Include the selection mapping and processing-boundary revision in the freshness record. Missing revision evidence prevents a freshness claim. A cached plan and continuation use the same key and fingerprint, isolated per band. A stale, failed or abandoned run remains eligible.

Record covered spans and the remaining work when budgets stop midway. A retry updates observation records keyed by section, level, activity and format. Publish the resulting pair and its completion together, or reconcile a pending transaction before reporting completion. On a completed retry replace only that pair's previous observations. Keep other sections' and levels' contributions. Mark a pair complete after all permitted spans have been processed and validated, including a zero-result or duplicate-only outcome. A planned section or a partial batch cannot mark the pair complete.

Derive level status by joining eligible sections to their current ledger entries. An extracted pair is complete and fresh. Pending, partial, stale, unresolved and blocked remain distinguishable. Report counts complete over eligible per band and avoid inflating counts with overlapping parent collections or editions.

For each planned English band, inherit the current [Sources novelty stop](../rules/07_problem_generation.md). Stop at budget exhaustion or after two consecutive completed batches each add fewer than two format IDs new to that band. A new level observation on an existing catalogue ID counts once at the newly covered band. A repeated observation within that band supplies provenance without incrementing novelty. Report the stop reason, family and section coverage, and remaining eligible work. This stop does not establish exhaustive coverage.

Verification cases for implementation include mixed Movers/Flyers selection, an unmapped exam part, permission revocation on resume, stale source and mapping revisions, an incomplete batch resumed within a section, crash recovery before completion, repeated batches and zero-result completion.

## Originality review design

Compare the complete candidate item family locally against permitted source sections, including the stimulus, prompts, choices, keyed content and item arrangement. Short common A1 phrasing alone provides weak evidence. A distinctive short phrase or detail, corroborating similarities across components, and a distinctive arrangement each warrant independent review. Look for rearranged and translated copying during review. Rewrite distinctive matches from scratch and recheck. The included triage helper accepts synthetic comparison signals and returns a review flag. It does not compare corpora, detect translations, or certify originality. Never put source or learner text in failure output, examples, logs or public fixtures.

## Cards, archetypes and items

Format cards describe question shapes only. The language-vault archetype layer, described in [english_archetypes.md](english_archetypes.md), references cards by `formatId` and sits between card and item (card → archetype → item). Quarantine and migration of existing cards are deferred.

## Studio capability priorities

| Priority | Capability | Formats and checks | Accessibility / dependencies |
| --- | --- | --- | --- |
| 1 | Single choice | Literal detail, fact check, title, dialogue reply, grammar and vocabulary choice. Compare option IDs. Evidence choice needs its own reading-evidence contract and numeric check. | Reuse labelled radio groups with the stimulus in reading order. Keep distractor feedback attached to the appropriate skill. |
| 1 | Typed with accepted alternatives | Evidence copy, answer-bank entry, spelling, lexical and grammar gaps. Compare approved alternatives where allowed and set case, spacing and punctuation per target. | Label every blank and retain access to the stimulus. Separate text normalization from authored skill. |
| 1 | Self-check writing | Guided writing, revision, picture description and dialogue. Reuse draft/rewrite and checklist interaction. Route open responses to self-check or advisory review. | Label a multiline editor and checklist. Offer equivalent scene descriptions. |
| 2 | Ordering | Event, dialogue and token order. Compare sequence IDs or explicitly accepted sequences. | Offer keyboard move controls and announce order. |
| 2 | Matching | Vocabulary, question/reply, sentence halves and scene matching. Compare relation pairs. | Offer labelled pair selectors and neutral text equivalents. |
| 2 | Multi-select | All mentioned details. Compare keyed sets independent of order. | Use labelled checkboxes and distinguish an unanswered group from a valid empty selection. |
| 3 | Grid or compound fields | Details from multiple texts and decision plus evidence. Check fields individually with a defined assessment contract. | Label by row and column or subquestion and keep the stimulus reachable. |

Priority is a design recommendation, not an implementation order. The current English Studio supports detail choice, evidence copy and a bespoke profile draft/rewrite panel; the Sentence Builder adds local chunk ordering of the learner's own bank sentences (keyboard move controls, one check) outside the format-card pipeline. Other capabilities in the matrix remain proposals for format-card items. No Studio items or practice are created by this foundation.

## Personal vocabulary in future practice

Mix suitable words from the personal vocabulary bank with new words flexibly. Vary the selections to avoid repeating the same words. Choose words that fit the level, task and intended sense. `personalVocabEligible` identifies formats that can use a bank word naturally.

Generate bank-derived practice locally and store it only under gitignored `progress/_english/`. Keep the bank, its words, derived prompts and items, and identifying metadata out of repository files, PRs, teammate messages, logs, telemetry and external model requests. Format-card practice from bank words stays deferred until explicitly authorized and local data handling is verified. The learner authorized the local [Sentence Builder](english_sentence_builder.md) (2026-12-05), which follows these data rules and is not a format-card item.
