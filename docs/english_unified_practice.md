# English unified practice (planned)

Status: **step 0 only (this document and its rules). Everything after step 0 is planned, not built.** Design draft v0.2, learner decisions of 2026-12-08. Today My words ([English word fluency](english_word_fluency.md)), Sentence Builder ([Sentence Builder](english_sentence_builder.md)) and the archetype layer ([English archetypes](english_archetypes.md)) stay separate and keep running unchanged.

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

## Results record (decided 2026-12-08)
Unified drill results go to a separate per-archetype × skillChannel record with opaque ids and no text. In v1 they do **not** feed `word_stages`; counting them toward stages would be its own decision and PR.

## Build order (all planned, each step its own PR)
0. This decision and rule text (docs only).
1. Schema split: add `skillChannel` and keep `skill` as an alias (1a, built: format cards v2, `formats[].content`, channel table; see [format extraction](english_format_extraction.md)), then remove `skill` (1b, planned after the local catalogues are migrated).
2. Word-match record: schema, validator, store and count-only coverage report (no model call).
3. Matcher and reviewer step (needs step 0).
4. Lesson-led builder for reading and writing (no matcher needed).
- **Coverage gate:** continue only if the coverage report shows enough accepted `strong` matches; otherwise author archetypes first.
5. Word-led builder, behind a flag until reviewer verdicts exist.
6. Listening channel (local voices only).
7. Speaking channel (self-check, no audio stored).
