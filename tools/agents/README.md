# Agent worker runner

`run-worker.sh` starts one Gemini (`agy`) job in a git worktree:

```bash
tools/agents/run-worker.sh <worktree> <branch> <prompt-file> <log-file>
```

- Stops the worker once its PR exists and the log has been quiet for `IDLE_AFTER_PR` seconds (default 300), or after `MAX_SECS` (default 7200).
- Tries the next model in `MODELS` only when the run failed for a quota / rate-limit reason or with a CLI-level `Authentication required` in this run's log segment (a line starting with it, run ended within `AUTH_FAST_SECS`, default 60; logged as `BLOCKED_AUTH <model>`) — never after a kill, a timeout, or once a PR exists. Exit 77 means every model failed on auth (a CLI's own rc 77 is reported as 1): do not relaunch, ask the learner to sign in. Any other failure stops the chain.
- On exit, INT, TERM or HUP (SIGKILL cannot be caught) it stops the worker's process group and saves uncommitted work to the local-only ref `refs/wip/<branch>/<timestamp>` (a throwaway commit from a temporary index: never a branch commit, never pushed, index and working tree untouched; untracked symlinks such as `.venv` are skipped, so a clean run leaves no ref; a second signal is ignored meanwhile). Prune old refs after the branch merges: `git for-each-ref refs/wip`, then `git update-ref -d <ref>`.
- Kills the worker's whole process group and any server started from the worktree when the job ends.
- Temporary override: while the Claude-only routing decision in `docs/agent_handoff.md` (learner 2026-12-07) is active, use its routes instead of the pool/model names here; `run-worker.sh` agy/codex routes are unavailable until the pools return.
- Default `MODELS="gemini-4-neon-high gpt-6.2-sol gpt-6-luna"` (matches `run-worker.sh`): Neon is primary (learner decision 2026-11-19); GPT Sol and GPT Luna are quota fallbacks; Argon is retired. Hydrogen shares Neon's quota, so it is not a fallback. `gpt-*` models run through the Codex CLI (`CODEX_BIN`, effort `CODEX_EFFORT`, default high), others through `agy`.
- Runs `agy --output-format stream-json` / `codex exec --json`; after each model run it prints a `[usage] ...` line to the log and appends a JSON record (model, branch, outcome, input/output/thinking/cache/total tokens) to `USAGE_LOG` (default `<main checkout>/pilot/agent-usage.jsonl`, gitignored). Killed runs are counted from per-step usage (`tools/agents/usage_summary.py`).
- Read-only jobs: set `DONE_FILE=<report path>`; the job counts as done once that file is non-empty (same idle stop as a PR).
- Appends a rule to the prompt: stop every server you start; the final message ends the job.

Never chain workers with `agy ... || agy ...`: a killed first run starts a second worker on the same branch.
