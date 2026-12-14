# English Sentence Builder

Open **Sentence Builder** from the pinned Sentence Builder row in the sidebar or choose **Practise sentences** at the end of a My words round. The two activities use vocabulary from the local snapshot on this computer.

## Order the chunks

Local drafts stay in the browser. Words with status `Draft` (legacy drafts stored in Notion) are never offered for chunk ordering or writing until the learner finishes them in Notion and syncs the snapshot. Previously confirmed bank sentences of words that have no My words stage record can be offered for chunk ordering. A sentence must contain the target exactly once, use 4–12 words, and yield 4–6 chunks within the word item text limit. A multiword target stays together and leaves at least four other chunks. The chunker retains contractions and hyphenated words. It removes sentence-initial capitalisation when it is the only cue, preserving “I”, its contractions and identifiable proper names. Final sentence punctuation is hidden until the check.

Confirmations happen as a batch at the end of a round under **Check these sentences for next time** (up to `MAX_CONFIRM_PER_ROUND`, 5 per round): choose **This sentence is correct** or **Skip** for each sentence. A sentence confirmed in a round is never served for ordering in the same round, and not earlier than the next local calendar day. The choice applies to that sentence across vocabulary entries. A skipped sentence is never offered again, is hidden from the My words stage-1 meet card and writing scene/overlap checks, and stops My words from building `pick_word_for_sentence` (`pick_word_sentence`) and `cloze_sentence` from that sentence.

Tap or use Enter to place chunks in order. Select a placed chunk to remove it, or move it with the left and right arrow keys. The server starts from a deterministic shuffle that differs from every accepted order, including when chunks repeat. It accepts the original order and a closed set of moves for simple time or place adjuncts at the beginning or end of the sentence. The movable adjunct has no comma cue in the exercise. A leading adjunct takes a separating comma and a trailing adjunct has no separating comma in the supported move. Other punctuation stays attached to its chunk.

**Check order** reveals the original and finishes the item. A different order gets “The original is different from your sentence.” The per-sentence review queue can offer it again after one day and then after three more days if it still differs and the word is still unstarted. This review carries no My words penalty.

A sentence is marked seen when its shuffled chunks are served. My words stops building `pick_word_for_sentence` (`pick_word_sentence`) and `cloze_sentence` from both seen and skipped sentences, including when the same sentence appears on another vocabulary entry. The counts-only gap report uses `sentence_seen` for seen sentences and `sentence_skipped` for skipped sentences. An edited sentence with a new identity can still supply fresh items. The original bank entry and existing word-stage records are preserved.

## Write your own

Use the word in a 4–20 word English sentence. The activity can show the word’s short English use scene. Checks look for a whole target or inflected form, a word count that excludes common fillers and adjacent repeated words, English practice characters, and text sufficiently different from the bank sentence. The character check rejects Thai and other unsupported characters. It does not infer the language of text written with shared Latin characters.

The near-copy check measures the number of shared adjacent word pairs, including repeat counts, divided by the number of pairs in the shorter sentence. A score of at least `NEAR_COPY_THRESHOLD` (0.75) is flagged. Appending filler to a copied sentence cannot lower the overlap below the threshold. The feedback reports **Checked: contains the word** when that check passes and lists the other check results. There is no grammar judgment.

## Session limits and records

Sentence Builder and My words share one 10-minute time box and 12 due-item allowance per local calendar day in `progress/_english/sentences.json`. The My words speed round uses the shared clock and zero due slots. Chunk ordering (5 per local day) and writing (2 per local day) caps are also per local day. Reopening Sentence Builder on the same day continues the same remaining budget and round state. Session deadlines use the server clock. Review dates use the local calendar day.

`GET /api/english/sentences` returns caps (`maxOrder`, `maxWriting`, `maxConfirm`, `maxDue`, `minutes`, `minWords`, `maxWords`, `maxWritingChars`). Same-origin JSON actions on `POST /api/english/sentences` call `english_engine.sentence_session` over stdin in an allowlisted environment. Responses use `Cache-Control: no-store`. Before an order check the exercise response contains only an opaque ID and the shuffled chunks. The accepted order set stays on the server. API errors and logs contain no learner text.

`progress/_english/sentences.json` is gitignored and stores opaque IDs, dated confirmation choices, shared daily time-box and budget/round state, review dates and text-free writing check flags (pruned by local day so `writing` stays bounded). The writing stays in page memory while you work and is cleared on check. The bridge reads only the snapshot’s ID, word, sentence and optional use scene for this activity. It does not access `originalLine` or `metIn`. Sentence Builder is local-only and records no word-stage, spontaneous-use, grammar-archetype or level evidence.
