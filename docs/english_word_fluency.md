# English word fluency loop: local word-stage engine

Status: build steps 1-3 of the learner-approved design (v0.2, 2026-12-04): sync of the scene fields, the word-stage engine and Option A item templates with a checker. No Studio session, AI generation or spontaneous-use detection exist yet. Everything here is local: records live under `progress/_english/` (gitignored learner data, never committed) and hold no text.

## Notion fields (step 1)
`english_engine.vocab_bank` `normalize_page` reads three text fields of the learner's Vocabulary database into the local snapshot as `metIn` ("Where I met it"), `originalLine` ("Original line") and `useFor` ("What I'd use it for"). Empty values are `""`, and `load_bank` fills the keys for snapshots written before they existed. The original line and "Where I met it" are third-party and personal and never leave the machine: `vocab_bank list`, `--json`, `--sample` and `select()` omit `originalLine` and `metIn` (`PRIVATE_FIELDS`; only local code may pass `include_private=True`), and they must never be copied to the repo, reports, logs or teammate messages, or sent to a model. `useFor` may be shown.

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

Until both speed and spontaneous-use evidence exist, stage 4 words show `not yet measured` for "fluent". Free sentences are "self-checked" and never advance a word.

## One lapse rule
- A first miss keeps the stage, shows the answer, retests in the same session and shortens the interval.
- Misses in **two separate sessions** drop the word one stage. A correct fresh answer clears earlier misses only when it comes in a **later** session than the miss; a correct answer in the same session does not. After a drop the next stage must be earned again with fresh items, and speed trials restart.
- A spelling slip, a valid alternative, help or slowness never drops a stage. Speed trials never lapse.

## Schedule and load (provisional vocab values, separate from math's)
- Stages 1-2: same day, +1 day, +3 days. Stage 3 and above: 2 / 5 / 17 / 45 days (`EARLY_GAPS`, `LONG_GAPS`; not validated for vocab).
- At most 2 new words a day and 12 due **items** a session (`MAX_DUE_ITEMS_PER_SESSION`). A due word yields one item unless the item builder says it needs more (`items_per_word`); extra due items wait, oldest then weakest (lowest stage), ties by word id (`plan_session`).

## Speed (optional, stage 5 only)
Latency to the first keystroke on correct first attempts only. Each device has a baseline: the median of at least 3 dated copy-type calibration trials. Each speed trial is divided by the baseline of **its own device**, and the word's speed is the median of those ratios; a trial from a device with no baseline is not counted. A word needs at least 3 counted trials over at least 2 sessions, made while the word is at stage 4 or higher (the trials restart after a drop); trials over 30 s, flagged idle or tab switch, not first try, or on a repeated prompt are discarded. Stage-5 speed passes when the median ratio is **within 3× own copy-type baseline (provisional `SPEED_RATIO_MAX`; needs real data)**. The per-trial `{date, ratio}` list is kept in the status (`speed.trend`) so a later view can show retrieval getting faster over weeks. Speed never lowers a stage and makes no claim about translating in the head. Status and planning take no device argument, so a stage never depends on which device is passed.

## Item templates and checker (`english_engine/word_items.py`, step 3)
Option A, the always-available base path: deterministic templates built from the word's own local fields (`word`, `pos`, `sentence`, `useFor`; `meaningTh` only as a hint) and the learner's other words as distractors. No model is called and no text leaves the machine. Items are rebuilt on demand, not stored. Each item has an opaque `itemId` (word + template + variant) and `promptId` (changes when the prompt text changes), its stage, type, word-stage `kind` and an accepted set. Items are `template-unproven`: an independent solve (Option B, later) is what makes an item proven.

| Stage | Items | Notes |
|---|---|---|
| 1 Meet | `meet_display`: the word with its sentence and `useFor` | Display only, not evidence. A Thai gloss is allowed here. The item holds field names only; `meet_card(entry)` renders the local card, the only place `metIn` and `originalLine` may appear. |
| 2 Grasp | `pick_situation` (word shown, pick the `useFor` that fits), `pick_word_for_situation` (`useFor` shown, pick the word), `pick_word_for_sentence` (sentence with a blank) | English cues only; the Thai gloss is a last hint that counts as help. Needs at least 2 distractors from the learner's other words; otherwise no item. |
| 3 Recall | `cloze_sentence` (own sentence with the target blanked), `cloze_intent` (`useFor` plus the sentence frame and part of speech) | Typed, no options. Two different prompts per word when `sentence` and `useFor` both allow it. |
| 4 Use | `usage_choice` only from an authored closed usage check `{prompt, options (3+), answer}` | The Notion fields cannot yield collocation or wrong-use checks on their own, so stage 4 has no item until checks exist; the gap report shows it. |

- **Distractors:** on the first day no look-alike word (edit distance <= 2 or 3 shared leading letters) and no word with the same Thai meaning is used; look-alikes (near words) come first only after a gap of `NEAR_AFTER_DAYS` day(s). Near-synonyms cannot be detected without sense data; the blind solve of a later step covers that.
- **Leak check** (`leaks_target`): an item is dropped when its prompt or frame contains the target, a regular form of it, or a word sharing a long leading stem (`LEAK_PREFIX_MIN` letters and `LEAK_PREFIX_RATIO` of the target, e.g. `reluct` for `reluctant`). For a multi-word target any content word counts (`up`, `out` and other particles do not). Conservative on purpose.
- **Fallbacks:** an empty, Thai or target-leaking `useFor` and a sentence without the target (or with it in two different forms) give no item for that template; the other template, or "no item", is used instead.
- **`check(item, answer)`** returns `correct`, `spelling_slip`, `valid_alternative` or `wrong`; `check_detail` adds a note (`exact`, `empty`, `slip`, `alternative`, `wrong_form`, `different_word`, `wrong`). Case, outer punctuation and spacing are normalised. Another inflection of the target is `wrong` (`wrong_form`) unless the item allows inflections (an open intent with no sentence frame). A spelling slip is edit distance 1 (swap counts 1) on an answer of at least `SLIP_MIN_LEN` letters and, when a word list is passed, not a different real word. A valid alternative comes only from the item's `alternatives` list (a solver or the learner supplies it). Choice items grade exact option text only.
- **Plugging in:** `to_attempt_result` maps `wrong` to `miss`; `attempt_for(item, result, session=, day=, attempt_key=)` builds a `word_stages.record_attempt` record with hashed ids and no text.
- **Privacy:** item prompts hold learner text (local data); `public_item` strips the answer key, accepted alternatives and lemma and is the only form a client may receive. `originalLine` and `metIn` are never used in a prompt.
- **Gap report:** `python -m english_engine.word_items gap` prints, per opaque word id, item counts per stage, the stages with none and reason codes (`no_clean_use_for`, `no_sentence`, `sentence_lacks_target`, `ambiguous_sentence`, `too_few_distractors`, `no_usage_checks`, `leak`): counts and codes only, never a word.

## Records and privacy
A record holds only typed opaque ids (`w_`, `i_`, `p_`, `a_`, `s_`, `d_` + 16 hex, made by `opaque_id`; `wordId` comes from `opaque_word_id` of the Notion page id, never from the word, so a raw word is rejected), `kind`, `stage`, `result`, `latencyMs`, flags (`help`, `firstTry`, `idle`, `tabSwitch`) and a date. Validation rejects any other key and any id that does not match its form. Calibration trials hold only a date and a latency per device id. `save_store` writes atomically and refuses any path outside `progress/_english/`. Attempts dated before the word's latest record are rejected (`clock_backwards`), duplicate attempt ids are ignored, and unknown word ids are refused. `record_spontaneous` keeps the evidence field (date and activity type id, once a day per word); detection is a later build step.
