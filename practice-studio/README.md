# Practice Studio

Local web UI for LearningOS drills (math + programming).

## Run

```bash
npm install
npm run dev   # http://127.0.0.1:3000 (bound to localhost only)
```

## How it fits together

- Drill JSON lives in `../drills/data/<UNIT>/<DRILL_ID>.json` (`drills/data` here is a symlink to `../../drills/data`).
- API routes in `src/app/api/*` spawn the Python engines from the repo root
  (`math_engine/`, `code_engine/`, `notion_sync/drill_sync.py`) using `../.venv` if present.
- Studio resolves regular files within their configured drill, workspace, lab, or progress root (`src/lib/paths.ts`). Browser workspace requests use relative paths listed in the server-side drill manifest.
- Practice state is saved to `../progress/<DRILL_ID>.json` (gitignored). `src/lib/progress.ts` overlays it when a drill is loaded. Studio and Python use the same per-drill lock for read, merge, and atomic replacement.
- `DELETE /api/drill?id=<DRILL_ID>` removes exactly one canonical local `DRL-(MTH|PHY|PRG)-…` JSON file. It returns `200` with `{ "ok": true, "deleted": true, "drillId": "…" }`, `400` for a missing/invalid ID, `404` when the drill is absent or ambiguous, and `500` for filesystem errors. It retains progress, workspaces, Labs, variants, Notion records, and all other drills. Autosaves for drills whose content has been deleted return `404`.
- `npm run test:telemetry` runs each line of `tests/telemetry-tests.txt` in order through `scripts/run-telemetry-tests.mjs` and stops at the first failure. Add a test by appending a line there (the test path for plain `tsx`, or `--test` followed by the path for the `node:test` runner; a leading `ENV=VALUE` sets an environment variable).
- Drill deletion is covered by `npm run test:telemetry` (`tests/drillDeletion.test.ts`) using temporary drill and progress directories.
