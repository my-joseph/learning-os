# English word fluency loop: local word-stage engine

Status: build steps 1-4 of the learner-approved design (v0.2, 2026-12-04): sync of the scene fields, the word-stage engine, Option A item templates with a checker, and the Studio "My words" session. No AI generation or spontaneous-use detection exist yet. Unified practice implementation and roadmap: [English unified practice](english_unified_practice.md). Local records live under `progress/_english/` (gitignored learner data, never committed). Word-stage records hold no text.

## Notion fields (step 1)
`english_engine.vocab_bank` `normalize_page` reads three text fields of the learner's Vocabulary database into the local snapshot as `metIn` ("Where I met it"), `originalLine` ("Original line") and `useFor` ("What I'd use it for"). Empty values are `""`, and `load_bank` fills the keys for snapshots written before they existed. `PRIVATE_FIELDS` (`metIn`, `originalLine`) are excluded from `vocab_bank list` (including `--json` and `--sample`), default `select()`, and `add` results, errors and logs. Local code can explicitly read them via `select(include_private=True)`. Keep them out of repo files, reports, teammate messages and model inputs. `useFor` may be shown.

## Add a word from the CLI

Run `python -m english_engine.vocab_bank add --stdin-json [--dry-run]` from the repository root and provide one JSON object on stdin. `word` is required. Optional keys are `pos` (an array), `meaningTh`, `sentence`, `useFor`, `metIn`, `originalLine`, `note`, `source`, `status`, and `allowDuplicate`. The default status is `New word`. The allowed add statuses are `New word`, `Learning`, `Pending review` and `Draft`. A `Draft` is a quick capture that needs only `word`; My words, Sentence Builder and the gap report skip it (and it is never `playableInMyWords`) until the learner finishes it in Notion (fill the meaning, set Process to `New word`) and syncs the snapshot. Same-spelling entries with overlapping or unspecified parts of speech require `allowDuplicate: true`.

Add writes all entered columns, including "Where I met it" and "Original line", to a new page in the learner's Notion Vocabulary database (planned, not built: Ph7 also writes a word drill's build brief, opaque ids and settings only, to that word's page; see [English unified practice](english_unified_practice.md#english-word-drills-on-request-planned-decided-2026-12-09)) and updates the local snapshot at `progress/_english/vocab.json` under the My words lock. A later `sync` refreshes those fields from Notion, including blank values. `--dry-run` and `NOTION_DRY_RUN=1` take precedence over pilot mode and check the request against the current snapshot without updating either copy. `LEARNINGOS_PILOT=1` adds the word to the isolated pilot snapshot without contacting Notion.

The CLI returns one JSON response with sync status and, on a successful write, the word's opaque ID. If it reports `local_save_failed` with `notionSynced: true`, pull the local snapshot with `python -m english_engine.vocab_bank sync` after resolving the disk error to pick up the page already created in Notion.

## Add a word from Practice Studio

Choose **New word** on `/english` or `/english/words`. The word is required. Choose any applicable parts of speech and optionally add a meaning, an example, or a use for recall. **More details** opens the scene fields, notes, source, and status. The default status is **New word**. **Save as draft** next to **Save word** saves only what was typed, with status **Draft**, so a word can be jotted now and finished later in Notion (Drafts view); the success message says it will not appear in practice until finished (only when Notion was written; pilot and dry-run saves keep their own wording), an unknown outcome says to check Notion (Drafts view), and **Add anyway** after a duplicate keeps the draft status. Draft is not one of the Status buttons. The form joins lines in text areas with spaces for the vocabulary engine.

The Studio sends the form to `POST /api/english/vocab`, which uses the same CLI, duplicate check, and sync modes described above. A successful live save updates Notion and `progress/_english/vocab.json`. My words reloads its session plan and applies its existing spelling, duplicate, item eligibility, and daily limits. The dialog specifies whether the entry has enough detail for a recall prompt. Choose **Add anyway** only when you intend to keep a duplicate. If the dialog reports a partial save to Notion, run `python -m english_engine.vocab_bank sync` after resolving the local write error.

## Stages (`english_engine/word_stages.py`)
Stages are the detail inside the measurement draft's word states. Evidence counts only **fresh** items: neither the prompt id nor the item id has been shown for that word before (a miss shows the answer, so a retested item is not fresh). A repeat of the same prompt or item counts for nothing, so the recall gate needs a different item on each of its two days.

| Stage | Exit evidence (per word) | State | Label |
|---|---|---|---|
| 0 | never seen | new | |
| 1 Meet | first session done (time-based, not mastery) | learning | |
| 2 Grasp | correct, no help, on 3 different items over 2 days (2 sessions); due again +1 day | learning | |
| 3 Recall | 2 different typed intent items on 2 separate days, no help, no option visible | known | |
| 4 Use | 3 closed usage checks right on different items | known | usable |
| 5 Fluent | stage 4, plus speed measured and ok, spontaneous use seen, and a fresh usage check passed after it | known | usable, fluent |

Until both speed and spontaneous-use evidence exist, stage 4 words show `not yet measured` for "fluent". Free sentences are "self-checked" and never advance a word or count as spontaneous-use evidence. Practise them in [Sentence Builder](english_sentence_builder.md).

## One lapse rule
- A first miss keeps the stage, shows the answer, retests in the same session and shortens the interval. (Changed from "two separate sessions" in the #435 wording: Studio starts a new session token on every page load, so sessions cannot be the unit.)
- Misses on **two separate local days** (`LAPSE_DAYS`) drop the word one stage. A page reload or a new session token on the same day is not a new day, so a miss, a reload and a miss on a fresh item the same day do not drop the word. A correct fresh answer clears earlier misses only when it comes on a **later day** than the miss; a correct answer on the same day does not. After a drop the next stage must be earned again with fresh items, and speed trials restart.
- A spelling slip, a valid alternative, help or slowness never drops a stage. Speed trials never lapse.

## Schedule and load (provisional vocab values, separate from math's)
- Stages 1-2: same day, +1 day, +3 days. Stage 3 and above: 2 / 5 / 17 / 45 days (`EARLY_GAPS`, `LONG_GAPS`; not validated for vocab).
- At most 2 new words a day and 12 due **items** a session (`MAX_DUE_ITEMS_PER_SESSION`). A due word yields one item unless the item builder says it needs more (`items_per_word`); extra due items wait, oldest then weakest (lowest stage), ties by word id (`plan_session`).

## Speed (optional, stage 5 only)
Latency to the first keystroke on correct first attempts only. Each device has a baseline: the median of at least 3 dated copy-type calibration trials. Each speed trial is divided by the baseline of **its own device**, and the word's speed is the median of those ratios; a trial from a device with no baseline is not counted. A word needs at least 3 counted trials over at least 2 sessions, made while the word is at stage 4 or higher (the trials restart after a drop); trials over 30 s, flagged idle or tab switch, not first try, or on a repeated prompt are discarded. Stage-5 speed passes when the median ratio is **within 3× own copy-type baseline (provisional `SPEED_RATIO_MAX`; needs real data)**. The per-trial `{date, ratio}` list is kept in the status (`speed.trend`) so a later view can show retrieval getting faster over weeks. Speed never lowers a stage and makes no claim about translating in the head. Status and planning take no device argument, so a stage never depends on which device is passed.

## Item templates and checker (`english_engine/word_items.py`, step 3)
Option A is the always-available base path and the **complete path for stages 1-3**; stage 4 needs authored closed usage checks (the learner's, or the AI step's later). Option A items are deterministic templates built from the word's own local fields (`word`, `pos`, `sentence`, `useFor`; `meaningTh` only as a hint) and the learner's other words as distractors. No model is called and no text leaves the machine; this covers Option A item building only, and the planned word↔archetype matcher is governed by [English unified practice](english_unified_practice.md). Items are rebuilt on demand, not stored. Each item has an opaque `itemId` (word + template + variant) and `promptId` (changes when the prompt text changes), its stage, type, word-stage `kind` and an accepted set. Items are `template-unproven`: an independent solve (Option B, later) is what makes an item proven.

| Stage | Items | Notes |
|---|---|---|
| 1 Meet | `meet_display`: the word with its sentence and `useFor` | Display only, not evidence. A Thai gloss is allowed here. The item holds field names only; `meet_card(entry)` renders the local card, the only place `metIn` and `originalLine` may appear. |
| 2 Grasp | `pick_situation` (word shown, pick the `useFor` that fits), `pick_word_for_situation` (`useFor` shown, pick the word), `pick_word_for_sentence` (sentence with a blank) | English cues only; the Thai gloss is a last hint that counts as help. Needs at least 2 distractors from the learner's other words; otherwise no item. `pick_word` and `pick_word_for_sentence` use different distractor sets when enough words exist. |
| 3 Recall | `cloze_sentence` (own sentence with the target blanked), `cloze_intent` (`useFor` plus a part-of-speech-only frame such as `(adjective) _____`) | Typed, no options. The intent item never reuses the blanked sentence, so the two are independent prompts; two per word when `sentence` and `useFor` both allow it. |
| 4 Use | `usage_choice` only from an authored closed usage check `{prompt, options (3+), answer}` passed in as `usage_checks` | The non-AI source is learner-authored checks; the AI step adds more later. The Notion fields cannot yield collocation or wrong-use checks on their own, so stage 4 has no item until checks exist and the gap report keeps showing `no_usage_checks`. Studio reads the learner's own checks from `progress/_english/usage_checks.json` (see below). |

- **Distractors:** on the first day no look-alike word (edit distance <= 2 or 3 shared leading letters) and no word with the same Thai meaning is used; look-alikes (near words) come first only after a gap of `NEAR_AFTER_DAYS` day(s). Near-synonyms cannot be detected without sense data; the blind solve of a later step covers that.
- **Leak check** (`leaks_target`): an item is dropped when its prompt or frame contains the target, a regular form of it, an irregular form from a small table of common verbs and nouns (`give/gave/given`, `run/ran`, `go/went`), any word that contains a target of 4+ letters (`unhappy` leaks `happy`), or a word sharing a long leading stem (`LEAK_PREFIX_MIN` letters and `LEAK_PREFIX_RATIO` of the target, e.g. `reluct` for `reluctant`). For a multi-word target any content word counts (`up`, `out` and other particles do not). Conservative on purpose.
- **Seen and skipped sentences:** When [Sentence Builder](english_sentence_builder.md) serves a sentence as shuffled chunks, or when the learner skips a sentence during confirmation, My words stops building `pick_word_for_sentence` (`pick_word_sentence`) and `cloze_sentence` from that sentence (and a skipped sentence is omitted from the stage-1 meet card). The gap report applies both exclusions (`sentence_seen`, `sentence_skipped`).
- **Fallbacks:** an empty, Thai or target-leaking `useFor` and a sentence without the target (or with it in two different forms) give no item for that template; the other template, or "no item", is used instead.
- **`check(item, answer)`** returns `correct`, `spelling_slip`, `valid_alternative` or `wrong`; `check_detail` adds a note (`exact`, `empty`, `slip`, `alternative`, `wrong_form`, `different_word`, `wrong`). Case, outer punctuation and spacing are normalised. Another inflection of the target is `wrong` (`wrong_form`) unless the item allows inflections (the open intent item); even then a generated form counts only when it is a known word. A spelling slip is edit distance 1 (swap counts 1) on an answer of at least `SLIP_MIN_LEN` letters **and only when the answer is not a known word**: known words are the small public list `english_engine/common_words.txt` (with regular and irregular forms), the learner's own words (kept on the item, stripped by `public_item`) and an optional word set. So `than` and `them` are wrong for `then`, while `reluctnat` is a slip for `reluctant`. A valid alternative comes only from the item's `alternatives` list (a solver or the learner supplies it). Choice items grade exact option text only.
- **Plugging in:** `to_attempt_result` maps `wrong` to `miss`; `attempt_for(item, result, session=, day=, attempt_key=)` builds a `word_stages.record_attempt` record with hashed ids and no text.
- **Privacy:** item prompts hold learner text (local data); `public_item` strips the answer key, accepted alternatives and lemma and is the only form a client may receive. `originalLine` and `metIn` are never used in a prompt.
- **Gap report:** `python -m english_engine.word_items gap` prints, per opaque word id, items built and fresh items **remaining** per stage (against the word-stage records, via `remaining_items` / `fresh_remaining`), the stages with none built, the stages used up and reason codes (`no_clean_use_for`, `no_sentence`, `sentence_lacks_target`, `ambiguous_sentence`, `too_few_distractors`, `no_usage_checks`, `leak`, `exhausted_option_a`, `sentence_seen`, `sentence_skipped`): counts and codes only, never a word.
- **Limit:** a word has only a few template items per stage. Freshness counts an item as used once it has been shown (a miss shows the answer), so without AI items a word can run out of fresh items after misses and then cannot earn more evidence at that stage (`exhausted_option_a`). More fresh items need the later AI step or more authored fields.

### Learner-authored usage checks (`progress/_english/usage_checks.json`)
Optional, local, gitignored and never committed. If the file is missing, stage 4 simply has no items. The bridge refuses a path outside `progress/_english/` (a symlink out is `invalid`), a file over 256 KB and any wrong shape; one bad entry makes the whole file `invalid` (the plan and the summary report the status, and the summary shows a warning) rather than silently skipping text the learner wrote. A single check that fails an item rule (its prompt leaks the target word, or has Thai text) is skipped.

```json
{
  "version": 1,
  "checks": {
    "zorbant": [
      {
        "prompt": "Which sentence uses the new word in a natural way?",
        "options": ["She felt zorbant about the party.", "The zorbant ran under the table.", "We zorbant to school today."],
        "answer": 0
      }
    ]
  }
}
```
This example is synthetic. Keys are a word (case is ignored) or an opaque word id (`w_` + 16 hex). Each word has 1-20 checks; a check has exactly `prompt` (1-300 characters, no target word, no Thai), `options` (3-6 distinct strings, each up to 120 characters) and `answer` (the index of the one right option). Three different right checks move a word from stage 3 to stage 4.

**Speed rounds and calibration:** these appear only once a word is at stage 4, so only once it has authored stage-4 checks and passes them, and then only if it still has a fresh typed item (a word uses its two recall items to reach stage 3). Until step 5 (AI items) exists they are mostly unreachable.

## Studio session: My words (`/english/words`, step 4)
A time-boxed session of about 10 minutes in Practice Studio (`practice-studio/src/components/english/WordSessionClient.tsx`, page `/english/words`, API `/api/english/words`). It is a separate English namespace: it does not use the MTH/PRG drills API, route helpers or review pipeline, and it calls no model. The sidebar's pinned My words row opens it. The header "+" (New word) refreshes its plan after a save.

**Server side.** Each request spawns `python -m english_engine.word_session` (one JSON object on stdin, one on stdout; an allowlisted environment, no Notion token) which reads the local snapshot and the store, plans with `plan_session`, builds items, grades with `check_detail`, records with `attempt_for` and `record_attempt`, and saves through `save_store`. Mutations hold a lock file inside `progress/_english/`. Commands: `plan`, `start`, `item`, `hint`, `meet`, `answer`, `calibrate`, `summary`, `words`. Errors are short codes (`bad_request`, `unknown_word`, `stale_item`, `cap`, `time_box`, ...); no learner text is ever put in an error, a log or a URL.

The vocabulary snapshot, confirmed spellings, word-stage store, hints, usage checks and shared lock must be regular files inside the active progress root, including when `PROGRESS_DIR` is set. Symlinks under that root are rejected. JSON writes use unique temporary files and atomic replacement.

**What the browser receives.**
- The plan and the summary hold opaque ids and counts only. The browser asks for ONE item at a time (`item`), as `public_item`: no answer key, accepted set, alternatives or other learner words. A word's text appears only in the item being asked, in the answer reveal after an answer, and in the summary lists the learner opens by hand (`words`).
- `originalLine` and `metIn` appear only on the stage-1 meet card (`item` for a new word). They are shown on this computer and never logged.
- The route forwards only known fields, validates every id and size, rejects a cross-origin or non-JSON POST, and sends `Cache-Control: no-store`.

**Flow, in fixed priority (caps from `word_stages`: 12 due items, 2 new words a day).**
1. Due recall. A due word is asked with a fresh item of the stage it is working toward (stage + 1, at most 4). A word with no fresh item is not asked and counts as out of fresh items.
2. New words (at most the room left today; words flagged `duplicate` or `check-spelling` are skipped, words with status `Draft` are never loaded into the session (not offered, not counted in the bank totals, not used as distractors; when every word is a draft the plan and summary carry `onlyDrafts: true` and My words says the words are drafts to finish in Notion instead of suggesting a sync), and a word is offered only if stage 2 or 3 items can be built for it). The meet card shows the word's sentence, "what you'd use it for", the Thai gloss and the scene fields; "I have seen it" starts the word (`meet`).
3. An optional speed round, only for words at stage 4 or higher that still have a fresh typed item (at most `SPEED_ROUND_MAX` = 6, provisional). If this device has fewer than 3 calibration trials, three copy-type words come first. The round is never shown as failure: a miss is neutral and only the word is shown.
The client and server share one 10-minute time box and 12 due-item allowance per local day with [Sentence Builder](english_sentence_builder.md) in `progress/_english/sentences.json`. Unreached words stay due. Speed cards load with `mode: "speed"` and can be answered while time remains even after all 12 due slots are reserved. Loading or answering a speed card uses zero due slots. At the end of the round, **Practise sentences** continues within the same day's remaining budget.

**Answer rules (server side).** The bridge accepts an answer or a hint only for the item the plan would ask now: the word's target stage (stage + 1, at most 4), or a typed stage-3 item for a word at stage 4 or higher in a speed round (`not_target` otherwise). A retry is accepted only when the latest recorded attempt on that item in that session is a spelling slip (`retry_not_allowed` otherwise), so it cannot be used to read answers. "Help" is never taken from the client: the server keeps `progress/_english/hints.json` (opaque session and item ids only, newest 300) and marks the later answer as helped.

The route and bridge reject answers that normalize to empty with `empty_answer`. This response includes only the error code and saves no attempt or due reservation.

**Feedback.** `correct`; `spelling_slip` ("Almost: check the spelling", the word stays hidden, the learner retypes and the retry is graded but never recorded, so it cannot become a miss); `valid_alternative` ("That works too. The word to practise is X", neutral); `wrong` (the answer is shown; the same item comes back once, a few steps later, as a retest; a second miss in the same session does not add a lapse). Every result has an icon and a text, never colour alone. The Thai gloss is a last hint that counts as help.

**Speed capture.** For typed items the client sends the first-keystroke latency, plus flags for a tab or window switch and a pause longer than 30 s (`IDLE_MS`); the engine discards flagged trials. Total time stays on the page (the record has no field for it). The device id is a random local id kept in this browser's storage (`d_` + 16 hex), not a fingerprint. Calibration is three copy-type trials stored per device.

**Summary view.** Words per stage, fluent count (and stage-4 words whose fluent status is `not yet measured`), slipping words (a recent miss or a dropped stage) and words out of fresh items (`exhausted_option_a`, or no item built yet), with the note that such words need AI items or the learner's own usage checks. Empty states: no snapshot (add a word or sync existing vocabulary), an empty list and nothing due.

## Records and privacy
A record holds only typed opaque ids (`w_`, `i_`, `p_`, `a_`, `s_`, `d_` + 16 hex, made by `opaque_id`; `wordId` comes from `opaque_word_id` of the Notion page id, never from the word, so a raw word is rejected), `kind`, `stage`, `result`, `latencyMs`, flags (`help`, `firstTry`, `idle`, `tabSwitch`) and a date. Validation rejects any other key and any id that does not match its form. Calibration trials hold only a date and a latency per device id. `save_store` writes atomically and refuses any path outside `progress/_english/`. Attempts dated before the word's latest record are rejected (`clock_backwards`), duplicate attempt ids are ignored, and unknown word ids are refused. `record_spontaneous` keeps the evidence field (date and activity type id, once a day per word); detection is a later build step.
