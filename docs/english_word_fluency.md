# English word fluency loop: local word-stage engine

Status: build steps 1 and 2 of the learner-approved design (v0.2, 2026-12-04). No Studio session, item templates, AI generation or spontaneous-use detection exist yet. Everything here is local: records live under `progress/_english/` (gitignored learner data, never committed) and hold no text.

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

## Records and privacy
A record holds only typed opaque ids (`w_`, `i_`, `p_`, `a_`, `s_`, `d_` + 16 hex, made by `opaque_id`; `wordId` comes from `opaque_word_id` of the Notion page id, never from the word, so a raw word is rejected), `kind`, `stage`, `result`, `latencyMs`, flags (`help`, `firstTry`, `idle`, `tabSwitch`) and a date. Validation rejects any other key and any id that does not match its form. Calibration trials hold only a date and a latency per device id. `save_store` writes atomically and refuses any path outside `progress/_english/`. Attempts dated before the word's latest record are rejected (`clock_backwards`), duplicate attempt ids are ignored, and unknown word ids are refused. `record_spontaneous` keeps the evidence field (date and activity type id, once a day per word); detection is a later build step.
