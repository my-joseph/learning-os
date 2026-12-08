# English unified practice (steps 0, 1a, 2 and 3 built)

Status: **steps 0, 1a, 2 and 3 are built (this document and its rules; the format-card channel split; the word-match record; the matcher and reviewer). Everything else is planned, not built.** Design draft v0.2, learner decisions of 2026-12-08. Today My words ([English word fluency](english_word_fluency.md)), Sentence Builder ([Sentence Builder](english_sentence_builder.md)) and the archetype layer ([English archetypes](english_archetypes.md)) stay separate and keep running unchanged.

## The frame (steps 0, 1a, 2 and 3 built)
One blueprint builds every English item: **archetype → format → item**. There are two ways in:
- **Lesson-led:** start from the archetypes of the current unit; vocabulary slots are filled mostly from words the learner already knows. New words never exceed the existing daily cap.
- **Word-led:** start from one target word and find the archetypes it fits across units. A word with no accepted `strong` match gets no word-led drill. It is counted, never given a made-up pairing.

## Content and skill channel
- **Content** (what is tested): grammar or vocabulary.
- **Skill channel** (how it is tested): listening, speaking, reading or writing. The field is named `skillChannel`; bare `skill` already means the item type in Studio.
- A drill is **one channel by default**. A combined drill runs each channel as its own session, scored separately. Reports show content and channel as two axes.

## Model-input rule (decided 2026-12-08)
This governs the word↔archetype matcher (a cloud model) and its cross-model reviewer. It does not apply to Option A item building, which stays local.
- The matcher and its reviewer may receive **only `word`, `pos` and `meaning`**, and only for words that are not Draft. Here `meaning` = snapshot `meaningTh` (Notion "Meaning" column).
- **Never sent:** `sentence`, `useFor`, `metIn`, `originalLine`, and Draft words. Every other snapshot field (including `note`/Description, `rawTitle`, `source`, `id`, `status`, `created`) is not sent either.
- No word id is sent either; the local side keeps the mapping from the request to the opaque word id. Only the 3 fields leave the machine.
- Draft means status `Draft`, case-insensitive after trim, exactly as `vocab_bank.is_draft` (#493). A Draft word must be dropped before the input list is built.
- Sending `sentence` or `useFor` later needs a new learner decision and a new Rule change.
- Any other model step (for example the stage-4 usage-check AI step or the Option B independent solve in [English word fluency](english_word_fluency.md)) needs its own learner decision and Rule change; this rule does not extend to it.
- Both the matcher and the reviewer count as text leaving the machine.

## Word-match record (step 2, built)
`english_engine/word_matches.py` stores which bank words fit which archetype slots in `progress/_english/word_matches.json` (gitignored, local). `word_matches.py` itself calls no model and uses no network; the matcher and reviewer (step 3) live in `word_match_run.py`.
- **Keyed by the opaque word id.** No word text, sentence or free text is stored. Every field is an id, a keyed hash, a closed enum, a model name or a date. Error messages never carry values.
- **Pair fields:** `archetypeKey`, `slot`, `reasonCode`, `fit` (`strong` or `partial`), `model`, `promptVersion`, `matchedAt`, `inputHash`, `archetypeHash`, `review` (`verdict` `accept`, `reject` or `pending`, `reviewerModel`, `reviewedAt`). The validator rejects a reviewer that is the same model as the matcher; a different model, not a different vendor, is enough. Provider prefixes (`anthropic:`, `openrouter:anthropic/`), vendor prefixes (`anthropic.`), `-YYYYMMDD` and `@date` suffixes, `-latest` and `-v1:0` suffixes are ignored.
- **`reasonCode` (closed):** `pos-fits-slot`, `meaning-class-fits`, `collocation`, `contrast-pair`. Adding a code is a code change with its own PR.
- **Invalidation:** `inputHash` is an HMAC-SHA256, keyed with a local salt (`progress/_english/word_match_salt`, created on first use, gitignored), over exactly the normalised model inputs `word`, `pos`, `meaning`. Editing any other field changes nothing. `archetypeHash` is a content hash of one archetype, so a change re-matches only that archetype. `delta` lists the word × archetype pairs that need a (re)match. A new record never removes the old one from service until a verdict lands for that archetype at the current hashes (a decided pair on any slot, or a "looked, no pair" mark); after that only current records serve and older ones are pruned. A rejected pair is remembered per (input hash, archetype hash, slot) and refused if proposed again; rejecting one slot does not block another slot.
- **Serving:** `servable` returns only `accept` + `strong` pairs, at most `MAX_SERVED_MATCHES_PER_WORD` (5) per word. `partial` is never served. A Draft word, or a word missing from the snapshot, serves nothing.
- **Model inputs:** `matcher_inputs(snapshot)` builds the only payload that may leave the machine: `{r0: {word, pos, meaning}, ...}` for non-Draft words. The ordinal keys are positions, not word ids; the ordinal-to-id map stays local. Tests prove that no other field, no word id and no Draft word appears.
- **Commands (counts only, no words printed):** `python -m english_engine.word_matches coverage` and `python -m english_engine.word_matches delta --dry-run`. Both exit 2 with a clean message when there is no vocabulary snapshot (run `vocab_bank sync` first) or the store is corrupt.

## Matcher and reviewer (step 3, built)
`english_engine/word_match_run.py` is the first English model call, under the #495 rule above. Run: `python -m english_engine.word_match_run match [--limit N] [--dry-run] [--matcher-model M] [--reviewer-model M]`. It reads the snapshot, takes the `delta` pairs, asks the matcher, stores answers with `propose`, then asks a reviewer from a different model and stores verdicts with `review`.
- **What is sent:** only `matcher_inputs` (`word`, `pos`, `meaning` of non-Draft words, as ordinals `r0`, `r1`, ...) plus public archetype data (`archetypeKey`, `name`, `languagePoint`, `pattern`, slot `slot`/`pos`/`level`/`meaningClass`). Never a word id, `sentence`, `useFor`, `metIn`, `originalLine`, `note`, `source` or a Draft word. The reviewer gets the same words plus the pairs (`archetypeKey`, `slot`, `reasonCode`, `fit`). Learner data goes through stdin only, never argv. The fixed prompt says word fields are untrusted data (`PROMPT_VERSION` `wm-1`, stored on each pair).
- **Models:** matcher `claude-sonnet-5-5`, reviewer `claude-opus-5-5` (named constants). A flag may override them, but a pair with the same model name is refused before any call (exit 2).
- **Adapter:** one function runs the `claude` CLI headless (`-p --model M --system-prompt ... --tools "" --safe-mode --restricted --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format json --max-budget-usd 2`) from an empty temp directory, with an allowlisted environment and a 180 s timeout. No tools, no MCP, no CLAUDE.md or hooks, no saved session.
- **Strict replies:** exact JSON keys only; unknown archetypeKey, slot or reasonCode, free text, extra keys, duplicates and unknown request ids are rejected and counted, and nothing is stored for that word. A bad call is retried once; a second failure counts the word as failed and does **not** mark it checked, so the next run asks again. A word looked at with no pair is marked checked.
- **Batching and size:** 25 words per call. For about 590 words and 4 archetypes that is 24 matcher calls plus at most 24 reviewer calls. `--limit N` bounds every word that leaves the machine in one run, matcher and reviewer together: this run's words are reviewed first, then older pending words fill the rest of N. A word whose `meaning` or `word` is over the size limit is skipped and counted (`skippedTooLong`) so the rest still runs. A pending pair whose matcher is the reviewer's own model is skipped and counted (`skippedSameModel`) instead of being re-sent. `--dry-run` sends nothing and prints counts only, with the same caps (`words`, `pairsToAsk`, `matcherCalls`, `reviewerCallsMax`, `callsMax`, `payloadBytes`, `pendingToReview`); like #497 it creates the salt on first run.
- **Output:** counts only. No word text, payload or model reply is printed or logged. Exit 2 for a bad model pair, no snapshot or a corrupt store.
- **Tests:** a fake runner replaces the model; no network and no real model in tests or CI.

## Results record (decided 2026-12-08)
Unified drill results go to a separate per-archetype × skillChannel record with opaque ids and no text. In v1 they do **not** feed `word_stages`; counting them toward stages would be its own decision and PR.

## Build order (steps 0, 1a, 2 and 3 built, the rest planned; each step its own PR)
0. This decision and rule text (docs only).
1. Schema split: add `skillChannel` and keep `skill` as an alias (1a, built: format cards v2, `formats[].content`, channel table; see [format extraction](english_format_extraction.md)), then remove `skill` (1b, planned after the local catalogues are migrated).
2. Word-match record: schema, validator, store and count-only coverage report (no model call). **Built.** See [Word-match record](#word-match-record-step-2-built).
3. Matcher and reviewer step (needs step 0). **Built.** See [Matcher and reviewer](#matcher-and-reviewer-step-3-built).
4. Lesson-led builder for reading and writing (no matcher needed).
- **Coverage gate:** continue only if the coverage report shows enough accepted `strong` matches; otherwise author archetypes first.
5. Word-led builder, behind a flag until reviewer verdicts exist.
6. Listening channel (local voices only).
7. Speaking channel (self-check, no audio stored).
