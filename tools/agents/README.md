# Agent worker runner

`run-worker.sh` starts one Codex job in a Git worktree.

```bash
tools/agents/run-worker.sh <worktree> <branch> <prompt-file> <log-file>
```

- Stops the worker once its PR exists and the log has been quiet for `IDLE_AFTER_PR` seconds (default 300), or after `MAX_SECS` (default 7200).
- Tries the next Codex model on quota or rate-limit failure (including the existing rc 3 signal), or when a CLI diagnostic in the current attempt begins with `Authentication required` (optionally prefixed by `Error:`) and the run ends within `AUTH_FAST_SECS` (default 60). The runner checks plain diagnostics and Codex JSON error events. It logs `BLOCKED_AUTH <model>` for an auth failure. Keep `POLL` below `AUTH_FAST_SECS`. Both must be positive integers.
- A kill, a timeout, an ordinary failure or a completed artifact ends the chain. With an existing PR, completion means the run advanced its head. Exit 77 means every model failed on auth. Report the sign-in blocker and stop. A CLI's own rc 77 is reported as 1.
- On exit, INT, TERM or HUP (SIGKILL cannot be caught) it stops the worker's process group and saves uncommitted work to the local-only ref `refs/wip/<branch>/<timestamp>` (a throwaway commit from a temporary index: never a branch commit, never pushed, index and working tree untouched; untracked symlinks such as `.venv` are skipped, so a clean run leaves no ref; a second signal is ignored meanwhile). Prune old refs after the branch merges: `git for-each-ref refs/wip`, then `git update-ref -d <ref>`.
- Kills the worker's whole process group and any server started from the worktree when the job ends.
- The default list is `MODELS="gpt-6.2-sol gpt-6-luna"`. An explicit list is whitespace-separated and may use either or both IDs in the desired order. An empty list or any unsupported model makes the runner exit 2 before launching any worker. Every attempt uses `codex exec --json` with the built-in OpenAI provider. `CODEX_BIN` selects the Codex executable and `CODEX_EFFORT` sets its reasoning effort (default high).
- `LEARNINGOS_WORKER_MODEL` is the requested model ID passed to Codex with `-m` for the current attempt, including fallback. Each completed or watchdog-stopped attempt prints a `[usage]` line with `requested_model` and `actual_model=unverified`, and appends usage, branch and outcome to `USAGE_LOG` (default `<main checkout>/pilot/agent-usage.jsonl`, gitignored). Its JSON record has `requested_model`, `actual_model: null` and the legacy `model` key with the same requested ID. `usage_summary.py --requested-model` also accepts the legacy `--model` spelling and reads historical agy log segments. Existing rows and model groupings remain compatible with `scripts.self_review`.
- The public Codex exec event schemas checked for the runner's bundled default ([0.176.0-alpha.10](https://github.com/openai/codex/blob/rust-v0.176.0-alpha.10/codex-rs/exec/src/exec_events.rs#L37-L50)) and the local PATH executable available via `CODEX_BIN=codex` ([0.177.1](https://github.com/openai/codex/blob/rust-v0.177.1/codex-rs/exec/src/exec_events.rs#L37-L50)) expose the thread ID and token usage without a provider-returned served model ID. These versions describe the verified local setup. Configuration, aliases, agent text, and command output cannot establish model identity.
- Dispatch at most <!-- rule-fact:max_concurrent_jobs_per_quota_pool -->3 simultaneous jobs per Codex quota pool. For an independent review, verify both actual models using documented provider-returned identity for the relevant attempts and exclude the builder's verified model from every reviewer candidate. An unverified model leaves the independent review gate blocked. See [current routing](../../docs/agent_handoff.md#current-model-routing).
- Read-only jobs: set `DONE_FILE=<report path>`; the job counts as done once that file is non-empty (same idle stop as a PR).
- Appends a rule to the prompt: stop every server you start; the final message ends the job.

Use the runner's fallback chain. A shell `||` chain also retries on a kill.
