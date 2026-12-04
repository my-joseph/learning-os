# English archetype layer

The English synthesis chain mirrors math: **source -> format card -> archetype -> item**.

- **Format card** (`sources/_cores/ENG-formats-v1.jsonl`, local): how a task looks and is checked, unit-free.
- **Archetype** (`english_engine/language_vault/<CHAPTER>.json`, committed): what language point a unit tests, which formats test it, typical errors, and generic contexts.
- **Item**: a Studio item authored from an archetype using one of its bound formats.

## Schema and validation

The [archetype schema](../english_engine/archetype_schema.json) governs language-vault files (`schemaVersion: 1`). Every archetype is source-free, carries its own `version`, and includes:

- `archetypeKey`, `name`, `unitCode`, `scope` (`unit` or `cross-unit`), `kind` (`language-point` or `composite-pack`), `status` (`draft`, `reviewed`, or `retired`), and `skill`.
- `level`: `targetBand` plus `evidence` (`observed` or `judged` with `reason`). CEFR is not a numeric difficulty ladder, so there is no item-vs-archetype level rule.
- `languagePoint`, `pattern`, `decisionSteps` (2–4 steps), and `errorPatterns[]` (`trapTag`, `description`, `wrongForm`, `feedback`).
- `formats[]`: bound `formatId`s with `role` (`recognise`, `produce`, or `use`). Roles describe response demands, not a fixed difficulty order.
- `contexts[]`, `usedContexts[]` (generic editorial categories only, never learner history), `vocabSlots[]` (public linguistic constraints only), `acceptance`, `sourceCards[]`, and `source`.

The [validator module](../english_engine/archetype_vault.py) checks:

1. Structural schema, unique `archetypeKey`, unique `trapTag` per archetype, and `scope`/`unitCode` consistency.
2. Format existence against the committed [known format IDs](../english_engine/known_format_ids.json) (45 format IDs from the v1 snapshot). Because CI has no gitignored `sources/_cores/` catalogue, CI validates against this committed list; local runs can also pass `ENG-formats-v1.jsonl` to cross-check contracts.
3. Reviewed example items: choice items carry an `options` list; the `answerKey` appears in it exactly once, options are unique, and every non-key option has one `distractors` entry whose `trapTag` maps to an `errorPatterns` entry with feedback. Trap tiles map the same way. Typed items define accepted alternatives and a neutral fallback.
4. Privacy: tracked files must hold no private vocabulary-bank data. CI has no bank, so the scan is local-only: `python -m english_engine.archetype_vault --privacy-scan` compares tracked vault, fixture and doc files against `progress/_english/vocab.json`, prints counts only (never words), fails on a verbatim bank sentence or Thai meaning of 8+ characters, reports bank-word overlap as information because public words may legitimately appear, and prints SKIPPED when the bank is absent.
5. Lifecycle: `select_active_archetypes` excludes `retired` archetypes so they are never silently selected.

**Deferred:** English archetype quarantine and version migration are not defined yet and are not claimed to exist.

## Seed vault and reviewed examples

The seed vault [ENG-T01-C01.json](../english_engine/language_vault/ENG-T01-C01.json) defines four reviewed archetypes using public words only:

- `c01-a-an-job` (`ENG-T01-C01-U04`): *a*/*an* before singular countable jobs based on the next spoken word's sound.
- `c01-from-vs-nationality` (`ENG-T01-C01-U01`): `from` + country/city vs nationality adjective, keeping residence distinct from origin.
- `c01-whats-its` (`ENG-T01-C01-U02`): `What's your ...?` / `It's ...` with explicit field labels.
- `vocab-word-pack` (`cross-unit`, `composite-pack`): four-part vocabulary template (`vocab-meaning-in-context-mc`, `grammar-form-choice`, `vocab-cue-word-entry`, `vocab-context-bank-gap`), where part 4 is `conditional` and enters `not-applicable` when no fitting context sentence exists.

Reviewed synthetic example items live in [english_archetype_examples.json](../tests/fixtures/english_archetype_examples.json). They are test fixtures, not Studio items.

## Gap report

Run `python -m scripts.english_archetype_gap [--json]` to report:

- active archetypes with no usable format;
- nonexistent `formatId` references;
- formats in `known_format_ids.json` not yet used by any active archetype (informational only; not every format requires an archetype).
