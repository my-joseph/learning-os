# English word fluency loop: local word-stage engine

Status: build steps 1 and 2 of the learner-approved design (v0.2, 2026-12-04). No Studio session, item templates, AI generation or spontaneous-use detection exist yet. Everything here is local: records live under `progress/_english/` (gitignored learner data, never committed) and hold no text.

## Notion fields (step 1)
`english_engine.vocab_bank` `normalize_page` reads three text fields of the learner's Vocabulary database into the local snapshot as `metIn` ("Where I met it"), `originalLine` ("Original line") and `useFor` ("What I'd use it for"). Empty values are `""`, and `load_bank` fills the keys for snapshots written before they existed. The original line and "Where I met it" are third-party and personal: never copy them to the repo, reports, logs or teammate messages, and never send them to a model.

## Stages (`english_engine/word_stages.py`)
Stages are the detail inside the measurement draft's word states. Evidence counts only **fresh** items (a prompt id the word has not seen before); a repeat of the same prompt counts for nothing.

| Stage | Exit evidence (per word) | State | Label |
|---|---|---|---|
| 0 | never seen | new | |
| 1 Meet | first session done (time-based, not mastery) | learning | |
| 2 Grasp | correct, no help, on 3 different items over 2 days (2 sessions) | learning | |
| 3 Recall | 2 different typed intent items on 2 separate days, no help, no option visible | known | |
| 4 Use | 3 closed usage checks right on different items | known | usable |
| 5 Fluent | stage 4, plus speed measured and ok, spontaneous use seen, and a fresh usage check passed after it | known | usable, fluent |

Until both speed and spontaneous-use evidence exist, stage 4 words show `not yet measured` for "fluent". Free sentences are "self-checked" and never advance a word.

## One lapse rule
- A first miss keeps the stage, shows the answer, retests in the same session and shortens the interval.
- Misses in **two separate sessions** (with no correct fresh answer between) drop the word one stage; evidence for the next stage must then be earned again with fresh items.
- A spelling slip, a valid alternative, help or slowness never drops a stage. Speed trials never lapse.

## Schedule and load (provisional vocab values, separate from math's)
- Stages 1-2: same day, +1 day, +3 days. Stage 3 and above: 2 / 5 / 17 / 45 days (`EARLY_GAPS`, `LONG_GAPS`; not validated for vocab).
- At most 2 new words a day and 12 due words a session; extra due words wait, oldest then weakest (lowest stage), ties by id (`plan_session`).

## Speed (optional, stage 5 only)
Latency to the first keystroke on correct first attempts only. The per-device baseline is the median of at least 3 copy-type calibration trials. A word needs at least 3 valid trials over at least 2 sessions; trials over 30 s, flagged idle or tab switch, not first try, or on a repeated prompt are discarded. The pass threshold `SPEED_RATIO_MAX` (median latency at most 3x the device baseline) is **provisional** and needs real data. Speed never lowers a stage and no claim about translating in the head is made.

## Records and privacy
A record holds only opaque ids (`attemptId`, `wordId` from `opaque_word_id`, `itemId`, `promptId`, `session`, `device`), `kind`, `stage`, `result`, `latencyMs`, flags (`help`, `firstTry`, `idle`, `tabSwitch`) and a date. Validation rejects any other key and any id that is not `[A-Za-z0-9_-]`. `save_store` writes atomically and refuses any path outside `progress/_english/`. Attempts dated before the word's latest record are rejected (`clock_backwards`), duplicate attempt ids are ignored, and unknown word ids are refused. `record_spontaneous` keeps the evidence field (date and activity type id, once a day per word); detection is a later build step.
