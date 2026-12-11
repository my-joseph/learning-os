#!/usr/bin/env bash
# Run one Codex worker job in a git worktree, safely.
#
# Usage: tools/agents/run-worker.sh <worktree> <branch> <prompt-file> <log-file>
#
# Fixes two failure modes seen 2026-11-18:
#  1. A worker opens its PR and then sits idle forever ("waiting for 1 background task",
#     usually a `next start` it launched). The watchdog stops it once the PR exists and
#     the log has been quiet for IDLE_AFTER_PR seconds, plus a hard MAX_SECS limit.
#  2. `agy ... || agy --model <fallback>` started a second worker whenever the first was
#     killed. Here the fallback model runs ONLY when the first run failed for quota /
#     rate-limit reasons or because the CLI was not signed in (`Authentication required`
#     in THIS run's log segment), never after a kill, a timeout, or once a PR exists.
#  3. (auth detail: the line must start with `Authentication required` and the run must end within AUTH_FAST_SECS=60.)
#     On 2026-12-05, 46 launches ended in 0 s with `Authentication required` and were
#     relaunched by hand. An auth failure now logs `BLOCKED_AUTH <model>` and tries the
#     next model. When every model failed on auth the runner exits 77 (EX_AUTH): do not
#     relaunch, ask the learner to sign in.
#
# Exit codes: 0 done / finished; 1 stopped, exhausted or finished without an artifact;
#             2 usage; 64 nested worker refused; 77 every model failed on auth (BLOCKED_AUTH);
#             otherwise the worker CLI's own rc for a non-quota, non-auth failure (a CLI's own rc 77 is
#             reported as 1, so 77 always means auth).
#
# WIP safety: whenever the runner exits or receives INT, TERM or HUP (SIGKILL cannot be caught) it stops the
# worker's process group and, if the worktree has uncommitted work, snapshots it to the
# local-only ref refs/wip/<branch>/<timestamp> (a throwaway commit built from a temporary
# index). It never commits to the branch, never touches the index or working tree, and
# never pushes; untracked symlinks (.venv, node_modules links) are skipped; a second signal is ignored while it runs.
# Prune old refs after the branch merges: `git for-each-ref refs/wip` then `git update-ref -d <ref>`. Recover with `git branch <name> refs/wip/<branch>/<timestamp>`.
#
# Env (optional): MODELS="gpt-6.2-sol gpt-6-luna",
#                 MAX_SECS=7200, IDLE_AFTER_PR=300, POLL=20,
#                 DONE_FILE=<report path for read-only jobs>,
#                 USAGE_LOG=<jsonl path; default <main checkout>/pilot/agent-usage.jsonl>
#
# After each attempt, append the requested model and reported token usage to USAGE_LOG,
# including watchdog stops. The public Codex JSONL stream leaves the actual model unverified.
set -u

if [ $# -ne 4 ]; then
  echo "usage: $0 <worktree> <branch> <prompt-file> <log-file>" >&2
  exit 2
fi
WT=$1
BRANCH=$2
PROMPT_FILE=$3
LOG=$4
# Resolve caller-relative paths before the runner changes into the worktree.
case "$PROMPT_FILE" in /*) ;; *) PROMPT_FILE="$(cd "$(dirname "$PROMPT_FILE")" && pwd)/$(basename "$PROMPT_FILE")" ;; esac
case "$LOG" in /*) ;; *) LOG="$(cd "$(dirname "$LOG")" && pwd)/$(basename "$LOG")" ;; esac
# Validate the timing settings before anything is created, so a bad value leaves nothing behind.
POLL=${POLL:-20}
AUTH_FAST_SECS=${AUTH_FAST_SECS:-60} # an auth failure ends right away; a longer run is not a missing sign-in
for _name in POLL AUTH_FAST_SECS; do
  eval "_val=\$$_name"
  case $_val in
    '' | *[!0-9]* | 0 | 0[0-9]*)
      echo "run-worker: $_name must be a positive integer (got '$_val')" >&2
      exit 2
      ;;
  esac
done
# A worker must never start another worker (nested dispatch burns quota and escapes review).
if [ "${LEARNINGOS_ROLE:-}" = "worker" ]; then
  echo "run-worker.sh: refusing to start a worker from inside a worker (LEARNINGOS_ROLE=worker)" >&2
  exit 64
fi
# Parse a whitespace-separated list without filename expansion. Reject the whole list before
# opening a log, creating shims, looking up a PR or launching even its first model.
MODELS=${MODELS-"gpt-6.2-sol gpt-6-luna"}
IFS=$' \t\n' read -r -d '' -a MODEL_LIST <<<"$MODELS"
if [ "${#MODEL_LIST[@]}" -eq 0 ]; then
  echo 'run-worker: MODELS must contain at least one supported Codex model' >&2
  exit 2
fi
for MODEL in "${MODEL_LIST[@]}"; do
  case "$MODEL" in
    gpt-6.2-sol | gpt-6-luna) ;;
    *) printf 'run-worker: unsupported model %q in MODELS; choose gpt-6.2-sol or gpt-6-luna\n' "$MODEL" >&2; exit 2 ;;
  esac
done
CODEX_BIN=${CODEX_BIN:-/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex}
CODEX_BIN=$(command -v "$CODEX_BIN") || { echo 'run-worker: Codex CLI not found (check CODEX_BIN)' >&2; exit 127; }
export LEARNINGOS_ROLE=worker
# Block nested launches through PATH, including other providers' CLIs.
SHIM_DIR=$(mktemp -d "${TMPDIR:-/tmp}/lo-worker-shims.XXXXXX")
trap 'rm -rf "$SHIM_DIR"' EXIT # only this run's own directory; replaced below once the WIP snapshot trap exists
for _cli in agy codex claude; do
  printf '#!/bin/sh\necho "%s is blocked inside a LearningOS worker (LEARNINGOS_ROLE=worker): workers never dispatch other agents" >&2\nexit 64\n' "$_cli" >"$SHIM_DIR/$_cli"
  chmod +x "$SHIM_DIR/$_cli"
done
CODEX_EFFORT=${CODEX_EFFORT:-high}
MAX_SECS=${MAX_SECS:-7200}
IDLE_AFTER_PR=${IDLE_AFTER_PR:-300}
DONE_FILE=${DONE_FILE:-}
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)

CLEANUP_NOTE='

RUNNER RULES: Stop every server or background process you started before you finish (for example `pkill -f "next start -p <port>"`); never leave background tasks running. Your final message ends the job — do not wait for anything after opening the PR.'

log() { echo "[run-worker $(date +%H:%M:%S)] $*" >>"$LOG"; }

pr_exists() {
  gh pr list --head "$BRANCH" --state all --json number -q '.[0].number' 2>/dev/null | grep -q .
}

pr_head_oid() {
  gh pr list --head "$BRANCH" --state all --json number,headRefOid -q '.[0].headRefOid' 2>/dev/null
}

job_done() {
  if [ -n "$DONE_FILE" ]; then
    [ -s "$DONE_FILE" ]
    return
  fi
  if [ "$INITIAL_PR_EXISTS" -eq 0 ]; then
    pr_exists
    return
  fi
  pr_exists || return 1

  CURRENT_PR_HEAD=$(pr_head_oid)
  if [ -n "$INITIAL_PR_HEAD" ] && [ -n "$CURRENT_PR_HEAD" ]; then
    [ "$CURRENT_PR_HEAD" != "$INITIAL_PR_HEAD" ]
    return
  fi

  CURRENT_HEAD=$(git rev-parse HEAD 2>/dev/null) || return 1
  [ "$CURRENT_HEAD" != "$INITIAL_HEAD" ] || return 1
  [ "$(git rev-parse "origin/$BRANCH" 2>/dev/null)" = "$CURRENT_HEAD" ] || return 1
  git diff --quiet && git diff --cached --quiet
}

# Kill the worker and everything it spawned (it runs in its own process group).
stop_tree() {
  local pgid=$1
  kill -TERM -- "-$pgid" 2>/dev/null
  sleep 5
  kill -KILL -- "-$pgid" 2>/dev/null
}

# Servers started from this worktree (next start/dev, node test runners) die with the job.
stop_worktree_servers() {
  pkill -f "$WT/practice-studio/node_modules" 2>/dev/null
  pkill -f "$WT/node_modules" 2>/dev/null
}

file_size() { wc -c <"$LOG" 2>/dev/null | tr -d ' '; }

cd "$WT" || { echo "no worktree $WT" >&2; exit 2; }

# Snapshot uncommitted work (tracked changes and untracked, non-ignored files) to a local-only ref.
WIP_DONE=0
# Untracked, non-ignored files except symlinks: the read-only links a dispatch sets up (.venv, node_modules) are not
# work, and `.gitignore` entries like `.venv/` do not match a symlink, so they would make every run leave a ref.
wip_add_untracked() { # <index-file>
  local f
  git ls-files -o --exclude-standard -z 2>/dev/null | while IFS= read -r -d '' f; do
    [ -L "$f" ] || printf '%s\0' "$f"
  done | GIT_LITERAL_PATHSPECS=1 GIT_INDEX_FILE="$1" git add --pathspec-from-file=- --pathspec-file-nul 2>/dev/null
  return 0
}
wip_snapshot() {
  [ "$WIP_DONE" -eq 0 ] || return 0
  WIP_DONE=1
  local tmp_index tree head_tree commit ref
  tmp_index=$(mktemp "${TMPDIR:-/tmp}/lo-wip-index.XXXXXX") || return 0
  head_tree=$(git rev-parse 'HEAD^{tree}' 2>/dev/null) || { rm -f "$tmp_index"; return 0; }
  if GIT_INDEX_FILE="$tmp_index" git read-tree HEAD 2>/dev/null &&
    GIT_INDEX_FILE="$tmp_index" git add -u 2>/dev/null &&
    wip_add_untracked "$tmp_index" &&
    tree=$(GIT_INDEX_FILE="$tmp_index" git write-tree 2>/dev/null) && [ "$tree" != "$head_tree" ]; then
    commit=$(GIT_AUTHOR_NAME=run-worker GIT_AUTHOR_EMAIL=run-worker@localhost GIT_COMMITTER_NAME=run-worker \
      GIT_COMMITTER_EMAIL=run-worker@localhost git commit-tree "$tree" -p HEAD -m "WIP snapshot of $BRANCH (run-worker)" 2>/dev/null)
    ref="refs/wip/$BRANCH/$(date +%Y%m%dT%H%M%S)-$$"
    if [ -n "$commit" ] && git update-ref "$ref" "$commit" 2>/dev/null; then
      log "WIP snapshot saved to local ref $ref (not a branch commit, never pushed)"
    fi
  fi
  rm -f "$tmp_index"
}
on_signal() { # <exit-code>
  trap '' INT TERM HUP # a second signal must not interrupt the stop and the WIP snapshot
  log "runner received a signal; stopping the worker"
  if [ -n "${PID:-}" ] && kill -0 "$PID" 2>/dev/null; then stop_tree "$PID"; fi
  stop_worktree_servers
  exit "$1"
}
trap 'wip_snapshot; rm -rf "$SHIM_DIR"' EXIT
trap 'on_signal 130' INT
trap 'on_signal 143' TERM
trap 'on_signal 129' HUP
if [ -z "${USAGE_LOG:-}" ]; then
  COMMON=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
  USAGE_LOG="${COMMON:+$(dirname "$COMMON")/}pilot/agent-usage.jsonl"
fi

# Sum token usage of this run's log segment and record it (works for killed runs too).
record_usage() { # <requested-model> <start-offset> <outcome>
  tail -c +"$(($2 + 1))" "$LOG" | python3 "$SCRIPT_DIR/usage_summary.py" \
    --requested-model "$1" --branch "$BRANCH" --outcome "$3" --append "$USAGE_LOG" >>"$LOG" 2>&1
}
: >>"$LOG"
PROMPT="$(cat "$PROMPT_FILE")$CLEANUP_NOTE"

INITIAL_HEAD=$(git rev-parse HEAD)
INITIAL_PR_EXISTS=0
INITIAL_PR_HEAD=""
if [ -z "$DONE_FILE" ]; then
  INITIAL_PR=$(gh pr list --head "$BRANCH" --state all --json number,headRefOid 2>/dev/null || echo '[]')
  INITIAL_PR_EXISTS=$(printf '%s' "$INITIAL_PR" | python3 -c 'import json,sys; data=json.loads(sys.stdin.read() or "[]"); print(1 if data else 0)')
  if [ "$INITIAL_PR_EXISTS" -eq 1 ]; then
    INITIAL_PR_HEAD=$(printf '%s' "$INITIAL_PR" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0].get("headRefOid") or "")')
  fi
fi

if [ "$POLL" -ge "$AUTH_FAST_SECS" ] 2>/dev/null; then
  log "WARNING: POLL=$POLL >= AUTH_FAST_SECS=$AUTH_FAST_SECS; the poll sleep alone exceeds the fast window, so the auth fallback is disabled (lower POLL or raise AUTH_FAST_SECS)"
fi
AUTH_BLOCKED=0   # models that failed on auth in this runner invocation
LIMIT_BLOCKED=0  # models that failed on quota / rate limit
set -m # background jobs get their own process group, so stop_tree reaches children
for MODEL in "${MODEL_LIST[@]}"; do
  log "start requested_model=$MODEL branch=$BRANCH"
  # LEARNINGOS_WORKER_MODEL exposes the requested ID to the worker for its handoff.
  START_OFFSET=$(file_size)
  LEARNINGOS_WORKER_MODEL="$MODEL" PATH="$SHIM_DIR:$PATH" "$CODEX_BIN" exec --json -m "$MODEL" \
    -c model_provider=openai -c model_reasoning_effort="$CODEX_EFFORT" \
    --dangerously-bypass-approvals-and-sandbox -C "$WT" "$PROMPT" </dev/null >>"$LOG" 2>&1 &
  PID=$!
  STARTED=$(date +%s)
  LAST_SIZE=$(file_size)
  LAST_CHANGE=$STARTED
  REASON=""

  while kill -0 "$PID" 2>/dev/null; do
    sleep "$POLL"
    NOW=$(date +%s)
    SIZE=$(file_size)
    if [ "$SIZE" != "$LAST_SIZE" ]; then
      LAST_SIZE=$SIZE
      LAST_CHANGE=$NOW
    fi
    if [ $((NOW - STARTED)) -ge "$MAX_SECS" ]; then
      REASON="timeout"
    elif job_done && [ $((NOW - LAST_CHANGE)) -ge "$IDLE_AFTER_PR" ]; then
      REASON="idle-after-pr"
    fi
    if [ -n "$REASON" ]; then
      log "stopping worker ($REASON)"
      stop_tree "$PID"
      break
    fi
  done
  wait "$PID" 2>/dev/null
  RC=$?
  stop_worktree_servers
  record_usage "$MODEL" "$START_OFFSET" "rc=$RC${REASON:+ $REASON}"

  if job_done; then
    if [ -n "$DONE_FILE" ]; then
      log "done: report written (rc=$RC${REASON:+, $REASON})"
    else
      log "done: PR exists (rc=$RC${REASON:+, $REASON})"
    fi
    exit 0
  fi
  artifact_label="PR"
  [ -n "$DONE_FILE" ] && artifact_label="report"
  if [ -n "$REASON" ]; then
    log "stopped ($REASON) without a $artifact_label; not starting a fallback model"
    exit 1
  fi
  if [ "$RC" -gt 128 ]; then
    log "worker terminated (rc=$RC) without a $artifact_label; not starting a fallback model"
    exit "$RC"
  fi
  if [ "$RC" -eq 0 ]; then
    if [ -z "$DONE_FILE" ] && [ "$INITIAL_PR_EXISTS" -eq 1 ]; then
      log "finished rc=0 without advancing the existing PR"
      exit 1
    fi
    log "finished rc=0 without a $artifact_label"
    exit 0
  fi
  # Fall back to the next model only for quota / rate-limit (or auth) failures of THIS run.
  ERRORS=$(tail -c +"$((START_OFFSET + 1))" "$LOG" | python3 "$SCRIPT_DIR/usage_summary.py" --failure-messages)
  if [ "$RC" -eq 3 ] || grep -qiE 'quota|rate.?limit|resource.?exhausted|too many requests|\b429\b|usage limit|limit (reached|exceeded)' <<<"$ERRORS"; then
    log "model $MODEL hit a limit (rc=$RC); trying the next model"
    LIMIT_BLOCKED=$((LIMIT_BLOCKED + 1))
    continue
  fi
  # A CLI that is not signed in fails fast with `Authentication required`; treat it like a limit, but remember
  # it so that "every model needs a sign-in" gets its own exit code. Only this run's log segment counts.
  # Require a CLI diagnostic (plain text or JSON error event) and a fast exit.
  if [ $(($(date +%s) - STARTED)) -lt "$AUTH_FAST_SECS" ] &&
    grep -qiE '^(error: )?authentication required' <<<"$ERRORS"; then
    log "BLOCKED_AUTH $MODEL (rc=$RC); trying the next model"
    AUTH_BLOCKED=$((AUTH_BLOCKED + 1))
    continue
  fi
  log "failed rc=$RC (not a quota error); not starting a fallback model"
  # 77 is reserved for "every model failed on auth", so a CLI's own rc 77 is reported as 1.
  [ "$RC" -eq 77 ] && exit 1
  exit "$RC"
done
if [ "$AUTH_BLOCKED" -gt 0 ] && [ "$LIMIT_BLOCKED" -eq 0 ]; then
  log "BLOCKED_AUTH all models ($AUTH_BLOCKED) need a sign-in; do not relaunch, ask the learner to sign in (exit 77)"
  exit 77
fi
log "all models exhausted"
exit 1
