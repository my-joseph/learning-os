# English unified practice (planned)

Status: **steps 0, 1a and 2 are built (this document and its rules; the format-card channel split; the word-match record). Everything else is planned, not built.** Design draft v0.2, learner decisions of 2026-12-08. Today My words ([English word fluency](english_word_fluency.md)), Sentence Builder ([Sentence Builder](english_sentence_builder.md)) and the archetype layer ([English archetypes](english_archetypes.md)) stay separate and keep running unchanged.

## The frame (planned)
One blueprint builds every English item: **archetype → format → item**. There are two ways in:
- **Lesson-led:** start from the archetypes of the current unit; vocabulary slots are filled mostly from words the learner already knows. New words never exceed the existing daily cap.
- **Word-led:** start from one target word and find the archetypes it fits across units. A word with no accepted `strong` match gets no word-led drill. It is counted, never given a made-up pairing.

## Content and skill channel
- **Content** (what is tested): grammar or vocabulary.
- **Skill channel** (how it is tested): listening, speaking, reading or writing. The field is named `skillChannel`; bare `skill` already means the item type in Studio.
- A drill is **one channel by default**. A combined drill runs each channel as its own session, scored separately. Reports show content and channel as two axes.

## Model-input rule (decided 2026-12-08)
This governs the planned word↔archetype matcher (a cloud model) and its cross-model reviewer. It does not apply to Option A item building, which stays local.
- The matcher and its reviewer may receive **only `word`, `pos` and `meaning`**, and only for words that are not Draft. Here `meaning` = snapshot `meaningTh` (Notion "Meaning" column).
- **Never sent:** `sentence`, `useFor`, `metIn`, `originalLine`, and Draft words. Every other snapshot field (including `note`/Description, `rawTitle`, `source`, `id`, `status`, `created`) is not sent either.
- No word id is sent either; the local side keeps the mapping from the request to the opaque word id. Only the 3 fields leave the machine.
- Draft means status `Draft`, case-insensitive after trim, exactly as `vocab_bank.is_draft` (#493). A Draft word must be dropped before the input list is built.
- Sending `sentence` or `useFor` later needs a new learner decision and a new Rule change.
- Any other model step (for example the stage-4 usage-check AI step or the Option B independent solve in [English word fluency](english_word_fluency.md)) needs its own learner decision and Rule change; this rule does not extend to it.
- Both the matcher and the reviewer count as text leaving the machine.

## Word-match record (step 2, built)
`english_engine/word_matches.py` stores which bank words fit which archetype slots in `progress/_english/word_matches.json` (gitignored, local). No model is called and no network is used; the matcher is step 3.
- **Keyed by the opaque word id.** No word text, sentence or free text is stored. Every field is an id, a keyed hash, a closed enum, a model name or a date. Error messages never carry values.
- **Pair fields:** `archetypeKey`, `slot`, `reasonCode`, `fit` (`strong` or `partial`), `model`, `promptVersion`, `matchedAt`, `inputHash`, `archetypeHash`, `review` (`verdict` `accept`, `reject` or `pending`, `reviewerModel`, `reviewedAt`). The validator rejects a reviewer model in the same family as the matcher model (provider prefix such as `anthropic:` and a `-YYYYMMDD` date suffix are ignored).
- **`reasonCode` (closed):** `pos-fits-slot`, `meaning-class-fits`, `collocation`, `contrast-pair`. Adding a code is a code change with its own PR.
- **Invalidation:** `inputHash` is an HMAC-SHA256, keyed with a local salt (`progress/_english/word_match_salt`, created on first use, gitignored), over exactly the normalised model inputs `word`, `pos`, `meaning`. Editing any other field changes nothing. `archetypeHash` is a content hash of one archetype, so a change re-matches only that archetype. `delta` lists the word × archetype pairs that need a (re)match. A new record never removes the old one from service until a verdict lands for that archetype at the current hashes (a decided pair on any slot, or a "looked, no pair" mark); after that only current records serve and older ones are pruned. A rejected pair is remembered per (input hash, archetype hash, slot) and refused if proposed again; rejecting one slot does not block another slot.
- **Serving:** `servable` returns only `accept` + `strong` pairs, at most `MAX_SERVED_MATCHES_PER_WORD` (5) per word. `partial` is never served. A Draft word, or a word missing from the snapshot, serves nothing.
- **Model inputs:** `matcher_inputs(snapshot)` builds the only payload that may leave the machine: `{r0: {word, pos, meaning}, ...}` for non-Draft words. The ordinal keys are positions, not word ids; the ordinal-to-id map stays local. Tests prove that no other field, no word id and no Draft word appears.
- **Commands (counts only, no words printed):** `python -m english_engine.word_matches coverage` and `python -m english_engine.word_matches delta --dry-run`. Both exit 2 with a clean message when there is no vocabulary snapshot (run `vocab_bank sync` first) or the store is corrupt.

## Results record (decided 2026-12-08)
Unified drill results go to a separate per-archetype × skillChannel record with opaque ids and no text. In v1 they do **not** feed `word_stages`; counting them toward stages would be its own decision and PR.

## Build order (all planned, each step its own PR)
0. This decision and rule text (docs only).
1. Schema split: add `skillChannel` and keep `skill` as an alias (1a, built: format cards v2, `formats[].content`, channel table; see [format extraction](english_format_extraction.md)), then remove `skill` (1b, planned after the local catalogues are migrated).
2. Word-match record: schema, validator, store and count-only coverage report (no model call). **Built.** See [Word-match record](#word-match-record-step-2-built).
3. Matcher and reviewer step (needs step 0).
4. Lesson-led builder for reading and writing (no matcher needed).
- **Coverage gate:** continue only if the coverage report shows enough accepted `strong` matches; otherwise author archetypes first.
5. Word-led builder, behind a flag until reviewer verdicts exist.
6. Listening channel (local voices only).
7. Speaking channel (self-check, no audio stored).
