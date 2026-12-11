from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools/agents/run-worker.sh"
BRANCH = "fix/worker-test"
SOL = "gpt-6.2-sol"
LUNA = "gpt-6-luna"


def run(cmd: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, check=True)


@pytest.fixture
def worker_env(tmp_path: Path) -> Iterator[dict[str, Path | str]]:
    bare = tmp_path / "remote.git"
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    run(["git", "init", "--bare", str(bare)])
    run(["git", "init", "-b", BRANCH, str(repo)])
    run(["git", "config", "user.name", "Worker Test"], cwd=repo)
    run(["git", "config", "user.email", "worker@example.test"], cwd=repo)
    (repo / "tracked.txt").write_text("base\n")
    run(["git", "add", "tracked.txt"], cwd=repo)
    run(["git", "commit", "-m", "test base"], cwd=repo)
    run(["git", "remote", "add", "origin", str(bare)], cwd=repo)
    run(["git", "push", "-u", "origin", BRANCH], cwd=repo)

    pr_open = tmp_path / "pr-open"
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        'touch "$GH_CALLED"\n'
        '[ "$1 $2" = "pr list" ] || exit 2\n'
        'query=; while [ $# -gt 0 ]; do if [ "$1" = -q ]; then query=$2; shift 2; else shift; fi; done\n'
        'if [ -f "$PR_OPEN" ]; then\n'
        '  oid=$(git --git-dir="$BARE_REPO" rev-parse "refs/heads/$BRANCH" 2>/dev/null || true)\n'
        '  if [ -n "$oid" ]; then\n'
        "    case $query in *headRefOid*) printf '%s\\n' \"$oid\";;\n"
        "      *number*) printf '1\\n';;\n"
        '      *) printf \'[{"number":1,"headRefOid":"%s"}]\\n\' "$oid";; esac\n'
        "    exit 0\n"
        "  fi\n"
        "fi\n"
        '[ -n "$query" ] || printf "[]\\n"\n'
    )
    gh.chmod(0o755)

    unexpected_cli = '#!/bin/sh\nprintf "%s\\n" "$0" >> "$UNEXPECTED_CLI"\nexit 99\n'
    for name in ("agy", "claude"):
        cli = bin_dir / name
        cli.write_text(unexpected_cli)
        cli.chmod(0o755)

    codex = bin_dir / "codex"
    codex.write_text(
        "#!/bin/sh\n"
        '[ "$1 $2 $3" = "exec --json -m" ] || exit 90\n'
        "model=$4\n"
        '[ "$5 $6" = "-c model_provider=openai" ] || exit 91\n'
        '[ "$model" = "$LEARNINGOS_WORKER_MODEL" ] && [ "$LEARNINGOS_ROLE" = worker ] || exit 92\n'
        'printf "%s\\n" "$model" >> "$CLI_CALLS"\n'
        'case "$model" in\n'
        f"  {SOL}) action=$SOL_ACTION ;;\n"
        f"  {LUNA}) action=$LUNA_ACTION ;;\n"
        "  *) exit 93 ;;\n"
        "esac\n"
        'case "$action" in\n'
        "  push_commit)\n"
        '    printf "fallback commit\\n" >> tracked.txt\n'
        "    git add -A && git commit -m 'worker fallback' && git push origin HEAD:$BRANCH\n"
        "    exit $?;;\n"
        "  uncommitted_rc3) printf 'left uncommitted\\n' > uncommitted.txt; exit 3;;\n"
        "  quota_text) printf 'quota exceeded\\n' >&2; exit 7;;\n"
        '  json_quota) printf \'%s\\n\' \'{"type":"error","message":"Usage limit reached"}\'; exit 7;;\n'
        '  json_auth) printf \'%s\\n\' \'{"type":"turn.failed","error":{"message":"Authentication required"}}\'; exit 1;;\n'
        '  tool_quota) printf \'%s\\n\' \'{"type":"item.completed","item":{"text":"quota exceeded"}}\'; exit 1;;\n'
        "  killed_with_quota) printf 'quota exceeded\\n' >&2; kill -TERM $$;;\n"
        "  nonquota) printf 'ordinary failure\\n' >&2; exit 1;;\n"
        "  auth_fail) printf 'Error: Authentication required\\n' >&2; exit 1;;\n"
        "  dirty_fail) printf 'left uncommitted\\n' > uncommitted.txt; printf 'ordinary failure\\n' >&2; exit 1;;\n"
        '  tool_auth) printf \'%s\\n\' \'{"type":"tool_result","content":"Authentication required"}\'; exit 1;;\n'
        "  slow_auth) sleep 3; printf 'Authentication required. Please visit the URL\\n' >&2; exit 1;;\n"
        "  rc77) printf 'odd failure\\n' >&2; exit 77;;\n"
        "  symlink_fail) ln -s /tmp .venv; ln -s /tmp node_modules; printf 'ordinary failure\\n' >&2; exit 1;;\n"
        "  literal_star) touch '*'; ln -s /tmp .venv; printf 'ordinary failure\\n' >&2; exit 1;;\n"
        "  hang_dirty) printf 'left uncommitted\\n' > uncommitted.txt; exec sleep 60;;\n"
        '  create_pr) touch "$PR_OPEN"; exit 0;;\n'
        "  model_lookalikes)\n"
        "    cat <<'EOF'\n"
        '{"type":"thread.started","thread_id":"t1","model":"configured-model"}\n'
        '{"type":"session_configured","model":"configured-model"}\n'
        '{"type":"item.completed","item":{"id":"i1","type":"agent_message","text":"actual_model=claimed-model"}}\n'
        '{"type":"item.completed","item":{"id":"i2","type":"command_execution","command":"fixture",'
        '"status":"completed","exit_code":0,"aggregated_output":'
        '"{\\"type\\":\\"response.completed\\",\\"response\\":{\\"model\\":\\"claimed-model\\"}}"}}\n'
        '{"type":"response.completed","response":{"model":"unsupported-event-model"}}\n'
        '{"type":"turn.completed","usage":{"input_tokens":2,"output_tokens":3}}\n'
        "EOF\n"
        '    touch "$PR_OPEN"; exit 0;;\n'
        "  nested)\n"
        '    for name in codex claude agy; do "$name"; [ "$?" -eq 64 ] || exit 94; done\n'
        '    bash "$RUNNER" . "$BRANCH" missing-prompt missing-log; [ "$?" -eq 64 ] || exit 95\n'
        '    touch "$PR_OPEN"; exit 0;;\n'
        "  readonly) exit 0;;\n"
        "esac\n"
        "exit 0\n"
    )
    codex.chmod(0o755)
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("worker prompt")
    yield {
        "repo": repo,
        "bare": bare,
        "bin": bin_dir,
        "pr_open": pr_open,
        "prompt": prompt,
        "tmp": tmp_path,
    }
    assert not (tmp_path / "unexpected-cli").exists(), "a real-provider stand-in bypassed the runner"


def invoke(
    env_info: dict[str, Path | str],
    action: str,
    *,
    models: str | None = None,
    done_file: Path | None = None,
    action2: str = "push_commit",
    popen: bool = False,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    tmp_path = Path(env_info["tmp"])
    env = os.environ.copy()
    env.pop("LEARNINGOS_ROLE", None)
    env.pop("MODELS", None)
    env.update(
        {
            "PATH": f"{env_info['bin']}:{env['PATH']}",
            "BRANCH": BRANCH,
            "BARE_REPO": str(env_info["bare"]),
            "PR_OPEN": str(env_info["pr_open"]),
            "GH_CALLED": str(tmp_path / "gh-called"),
            "SOL_ACTION": action,
            "LUNA_ACTION": action2,
            "CLI_CALLS": str(tmp_path / "cli-calls"),
            "UNEXPECTED_CLI": str(tmp_path / "unexpected-cli"),
            "RUNNER": str(RUNNER),
            "AGY_BIN": str(Path(env_info["bin"]) / "agy"),
            "CODEX_BIN": str(Path(env_info["bin"]) / "codex"),
            "POLL": "1",
            "IDLE_AFTER_PR": "20",
            "MAX_SECS": "20",
            "USAGE_LOG": str(tmp_path / "usage.jsonl"),
        }
    )
    if models is not None:
        env["MODELS"] = models
    env.update(extra_env or {})
    env.pop("LEARNINGOS_PILOT", None)
    env.pop("NOTION_DRY_RUN", None)
    if done_file:
        env["DONE_FILE"] = str(done_file)
    else:
        env.pop("DONE_FILE", None)
    cmd = ["bash", str(RUNNER), str(env_info["repo"]), BRANCH, str(env_info["prompt"]), str(tmp_path / "worker.log")]
    if popen:
        return subprocess.Popen(cmd, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # type: ignore[return-value]
    return subprocess.run(cmd, cwd=tmp_path, env=env, text=True, capture_output=True, timeout=30)


def test_default_uses_sol_then_luna_and_records_each_attempt(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "json_quota", action2="create_pr", extra_env={"LEARNINGOS_WORKER_MODEL": "stale"})
    tmp = Path(worker_env["tmp"])
    assert result.returncode == 0, result.stderr
    assert (tmp / "cli-calls").read_text().splitlines() == [SOL, LUNA]
    records = [json.loads(line) for line in (tmp / "usage.jsonl").read_text().splitlines()]
    assert [(record["requested_model"], record["outcome"]) for record in records] == [(SOL, "rc=7"), (LUNA, "rc=0")]
    assert [record["model"] for record in records] == [SOL, LUNA]
    assert all(record["actual_model"] is None for record in records)
    for model in (SOL, LUNA):
        assert f"[usage] requested_model={model} actual_model=unverified" in _log(worker_env)
    assert "done: PR exists" in _log(worker_env)


def test_model_lookalikes_cannot_verify_identity(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "model_lookalikes", models=SOL)
    assert result.returncode == 0, result.stderr
    record = json.loads((Path(worker_env["tmp"]) / "usage.jsonl").read_text())
    assert record["requested_model"] == SOL
    assert record["actual_model"] is None
    assert record["conversation_id"] == "t1" and record["total_tokens"] == 5
    assert f"[usage] requested_model={SOL} actual_model=unverified total=5" in _log(worker_env)


def test_explicit_codex_order_and_json_auth_fallback(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "create_pr", models=f" {LUNA}\t\n{SOL} ", action2="json_auth")
    assert result.returncode == 0, result.stderr
    assert (Path(worker_env["tmp"]) / "cli-calls").read_text().splitlines() == [LUNA, SOL]
    assert f"BLOCKED_AUTH {LUNA}" in _log(worker_env)


@pytest.mark.parametrize(
    "models",
    [f"{SOL} gemini-4-neon-high", f"claude-sonnet {LUNA}", f"{SOL}\nagy", "gpt-*", "gpt-unknown", "", " \t\n"],
)
def test_invalid_list_refuses_every_launch_before_side_effects(worker_env: dict[str, Path | str], models: str) -> None:
    tmp = Path(worker_env["tmp"])
    (tmp / SOL).touch()  # A wildcard matching an allowed name still fails validation.
    result = invoke(worker_env, "create_pr", models=models, extra_env={"TMPDIR": str(tmp)})
    assert result.returncode == 2 and "MODELS" in result.stderr
    for artifact in ("cli-calls", "gh-called", "worker.log", "usage.jsonl"):
        assert not (tmp / artifact).exists()
    assert not list(tmp.glob("lo-worker-shims.*"))


def test_nested_worker_and_provider_launches_are_blocked(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "nested", models=SOL, extra_env={"CODEX_BIN": "codex"})
    assert result.returncode == 0, result.stderr
    assert (Path(worker_env["tmp"]) / "cli-calls").read_text().splitlines() == [SOL]
    for cli in ("codex", "agy", "claude"):
        assert f"{cli} is blocked inside a LearningOS worker" in _log(worker_env)
    assert "refusing to start a worker from inside a worker" in _log(worker_env)


def test_quota_mentions_in_agent_output_do_not_fall_back(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "tool_quota")
    assert result.returncode == 1
    assert (Path(worker_env["tmp"]) / "cli-calls").read_text().splitlines() == [SOL]


def test_exhausted_codex_chain_stops(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "quota_text", action2="json_quota")
    assert result.returncode == 1
    assert (Path(worker_env["tmp"]) / "cli-calls").read_text().splitlines() == [SOL, LUNA]
    assert "all models exhausted" in _log(worker_env)


def test_missing_codex_stops_without_trying_another_provider(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "create_pr", extra_env={"CODEX_BIN": str(Path(worker_env["bin"]) / "missing")})
    assert result.returncode == 127 and "Codex CLI not found" in result.stderr
    assert not (Path(worker_env["tmp"]) / "cli-calls").exists()


def test_killed_worker_with_quota_diagnostic_does_not_fall_back(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "killed_with_quota")
    assert result.returncode == 143
    assert (Path(worker_env["tmp"]) / "cli-calls").read_text().splitlines() == [SOL]


def test_existing_pr_rc3_falls_back_and_finishes_on_new_push(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    initial_head = run(
        ["git", "--git-dir", str(worker_env["bare"]), "rev-parse", f"refs/heads/{BRANCH}"]
    ).stdout.strip()
    result = invoke(worker_env, "uncommitted_rc3")
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 0, result.stderr
    assert "done: PR exists" in log
    assert f"model {SOL} hit a limit (rc=3)" in log
    assert f"start requested_model={LUNA}" in log
    updated_head = run(
        ["git", "--git-dir", str(worker_env["bare"]), "rev-parse", f"refs/heads/{BRANCH}"]
    ).stdout.strip()
    assert updated_head != initial_head


def test_existing_pr_quota_text_falls_back(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "quota_text")
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 0, result.stderr
    assert f"model {SOL} hit a limit (rc=7)" in log
    assert f"start requested_model={LUNA}" in log


def test_existing_pr_nonquota_failure_does_not_fall_back(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "nonquota")
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 1
    assert "failed rc=1 (not a quota error)" in log
    assert f"start requested_model={LUNA}" not in log
    assert "done: PR exists" not in log


def test_existing_pr_rc0_without_push_is_not_done_or_retried(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "readonly")
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 1
    assert "finished rc=0 without advancing the existing PR" in log
    assert f"start requested_model={LUNA}" not in log
    assert "done: PR exists" not in log


def test_fresh_branch_completes_when_model_creates_pr(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "create_pr", models=SOL)
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 0, result.stderr
    assert "done: PR exists" in log
    assert "done: report written" not in log


def test_read_only_done_file_completion_logs_report_written(worker_env: dict[str, Path | str]) -> None:
    done_file = Path(worker_env["tmp"]) / "done.txt"
    done_file.write_text("report complete\n")
    result = invoke(worker_env, "readonly", models=SOL, done_file=done_file)
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 0, result.stderr
    assert "done: report written" in log
    assert "done: PR exists" not in log


def test_read_only_missing_done_file_does_not_log_report_written(worker_env: dict[str, Path | str]) -> None:
    done_file = Path(worker_env["tmp"]) / "missing-done.txt"
    done_file.write_text("")
    result = invoke(worker_env, "readonly", models=SOL, done_file=done_file)
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 0, result.stderr
    assert "finished rc=0 without a report" in log
    assert "done: report written" not in log
    assert "done: PR exists" not in log


def _log(worker_env: dict[str, Path | str]) -> str:
    return (Path(worker_env["tmp"]) / "worker.log").read_text()


def _bare_head(worker_env: dict[str, Path | str]) -> str:
    return run(["git", "--git-dir", str(worker_env["bare"]), "rev-parse", f"refs/heads/{BRANCH}"]).stdout.strip()


def test_auth_failure_logs_blocked_auth_and_falls_back(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "auth_fail")
    log = _log(worker_env)
    assert result.returncode == 0, result.stderr
    assert f"BLOCKED_AUTH {SOL}" in log
    assert f"start requested_model={LUNA}" in log and "done: PR exists" in log


def test_all_models_auth_failed_exits_77_with_blocked_auth_lines(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "auth_fail", action2="auth_fail")
    log = _log(worker_env)
    assert result.returncode == 77
    assert f"BLOCKED_AUTH {SOL}" in log and f"BLOCKED_AUTH {LUNA}" in log
    assert "do not relaunch" in log and "all models exhausted" not in log


def test_mixed_quota_and_auth_failures_keep_the_exhausted_exit_code(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "quota_text", action2="auth_fail")
    log = _log(worker_env)
    assert result.returncode == 1
    assert "hit a limit" in log and f"BLOCKED_AUTH {LUNA}" in log and "all models exhausted" in log


def test_auth_text_from_an_earlier_run_segment_does_not_trigger(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    (Path(worker_env["tmp"]) / "worker.log").write_text("[old run] Error: Authentication required\n")
    result = invoke(worker_env, "nonquota")
    log = _log(worker_env)
    assert result.returncode == 1
    assert "BLOCKED_AUTH" not in log and f"start requested_model={LUNA}" not in log
    assert "failed rc=1 (not a quota error)" in log


def test_clean_exit_creates_no_wip_ref(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "create_pr", models=SOL)
    assert result.returncode == 0, result.stderr
    assert run(["git", "for-each-ref", "refs/wip"], cwd=Path(worker_env["repo"])).stdout.strip() == ""


def test_failure_with_uncommitted_work_snapshots_to_a_local_wip_ref_only(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    repo = Path(worker_env["repo"])
    head_before = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
    remote_before = _bare_head(worker_env)
    result = invoke(worker_env, "dirty_fail", models=SOL)
    assert result.returncode == 1
    refs = run(["git", "for-each-ref", "--format=%(refname)", "refs/wip"], cwd=repo).stdout.split()
    assert len(refs) == 1 and refs[0].startswith(f"refs/wip/{BRANCH}/")
    assert run(["git", "show", f"{refs[0]}:uncommitted.txt"], cwd=repo).stdout == "left uncommitted\n"
    assert run(["git", "rev-parse", f"{refs[0]}^"], cwd=repo).stdout.strip() == head_before
    # no branch commit, no push, index and working tree untouched
    assert run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip() == head_before
    assert _bare_head(worker_env) == remote_before
    assert run(["git", "--git-dir", str(worker_env["bare"]), "for-each-ref", "refs/wip"]).stdout.strip() == ""
    assert (repo / "uncommitted.txt").exists()
    assert run(["git", "diff", "--cached", "--name-only"], cwd=repo).stdout.strip() == ""
    assert "WIP snapshot saved to local ref" in _log(worker_env)


def test_kill_stops_the_worker_and_snapshots_wip(worker_env: dict[str, Path | str]) -> None:
    repo = Path(worker_env["repo"])
    head_before = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
    remote_before = _bare_head(worker_env)
    Path(worker_env["pr_open"]).touch()
    proc = invoke(worker_env, "hang_dirty", models=SOL, popen=True)
    try:
        deadline = time.time() + 15
        while not (repo / "uncommitted.txt").exists() and time.time() < deadline:
            time.sleep(0.2)
        assert (repo / "uncommitted.txt").exists()
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 143
    refs = run(["git", "for-each-ref", "--format=%(refname)", "refs/wip"], cwd=repo).stdout.split()
    assert len(refs) == 1
    assert run(["git", "show", f"{refs[0]}:uncommitted.txt"], cwd=repo).stdout == "left uncommitted\n"
    assert run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip() == head_before
    assert _bare_head(worker_env) == remote_before
    assert "stopping the worker" in _log(worker_env)


def test_tool_output_quoting_the_auth_phrase_does_not_fall_back(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "tool_auth")
    log = _log(worker_env)
    assert result.returncode == 1
    assert "BLOCKED_AUTH" not in log and f"start requested_model={LUNA}" not in log


def test_slow_failure_with_the_auth_phrase_is_not_a_missing_sign_in(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "slow_auth", extra_env={"AUTH_FAST_SECS": "1"})
    assert result.returncode == 1
    assert "BLOCKED_AUTH" not in _log(worker_env)


def test_cli_own_rc_77_is_reported_as_1(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    assert invoke(worker_env, "rc77").returncode == 1


def test_untracked_symlinks_alone_leave_no_wip_ref(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "symlink_fail", models=SOL)
    repo = Path(worker_env["repo"])
    assert result.returncode == 1 and (repo / ".venv").is_symlink()
    assert run(["git", "for-each-ref", "refs/wip"], cwd=repo).stdout.strip() == ""


def _kill_twice(worker_env: dict[str, Path | str], first: int, second: int) -> tuple[int, list[str]]:
    Path(worker_env["pr_open"]).touch()
    repo = Path(worker_env["repo"])
    proc = invoke(worker_env, "hang_dirty", models=SOL, popen=True)
    try:
        deadline = time.time() + 15
        while not (repo / "uncommitted.txt").exists() and time.time() < deadline:
            time.sleep(0.2)
        proc.send_signal(first)
        time.sleep(1.5)  # the runner is now inside stop_tree's grace period
        proc.send_signal(second)
        proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
    refs = run(["git", "for-each-ref", "--format=%(refname)", "refs/wip"], cwd=repo).stdout.split()
    return proc.returncode, refs


@pytest.mark.parametrize(("first", "second"), [(signal.SIGTERM, signal.SIGTERM), (signal.SIGTERM, signal.SIGINT)])
def test_second_signal_does_not_lose_the_wip_snapshot(
    worker_env: dict[str, Path | str], first: int, second: int
) -> None:
    code, refs = _kill_twice(worker_env, first, second)
    assert code == 143 and len(refs) == 1


def test_untracked_file_named_star_is_literal_and_does_not_pull_in_skipped_symlinks(
    worker_env: dict[str, Path | str],
) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "literal_star", models=SOL)
    repo = Path(worker_env["repo"])
    assert result.returncode == 1
    refs = run(["git", "for-each-ref", "--format=%(refname)", "refs/wip"], cwd=repo).stdout.split()
    assert len(refs) == 1
    files = run(["git", "ls-tree", "-r", "--name-only", refs[0]], cwd=repo).stdout.split("\n")
    assert "*" in files and ".venv" not in files


def test_poll_not_below_auth_fast_window_logs_a_warning(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    invoke(worker_env, "nonquota", models=SOL, extra_env={"AUTH_FAST_SECS": "1"})  # POLL is 1 in the harness
    assert "WARNING: POLL=1 >= AUTH_FAST_SECS=1" in _log(worker_env)


def test_default_poll_logs_no_auth_window_warning(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    invoke(worker_env, "nonquota", models=SOL)
    assert "WARNING: POLL" not in _log(worker_env)


@pytest.mark.parametrize("name", ["POLL", "AUTH_FAST_SECS"])
@pytest.mark.parametrize("bad", ["abc", "0", "-5", "1.5", "007", "5 6"])
def test_non_positive_integer_timing_value_exits_2_with_one_message(
    worker_env: dict[str, Path | str], name: str, bad: str
) -> None:
    result = invoke(worker_env, "nonquota", models=SOL, extra_env={name: bad})
    assert result.returncode == 2
    assert result.stderr.strip().splitlines() == [f"run-worker: {name} must be a positive integer (got '{bad}')"]
    assert not (Path(worker_env["tmp"]) / "worker.log").exists() or "BLOCKED" not in _log(worker_env)


def test_valid_integer_timing_values_are_accepted(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "nonquota", models=SOL, extra_env={"POLL": "1", "AUTH_FAST_SECS": "90"})
    assert result.returncode == 1
    log = _log(worker_env)
    assert f"start requested_model={SOL}" in log and "failed rc=1 (not a quota error)" in log
    assert "WARNING: POLL" not in log  # POLL 1 < AUTH_FAST_SECS 90


def test_bad_timing_value_creates_no_shim_dir_and_a_run_removes_its_own(
    worker_env: dict[str, Path | str], tmp_path: Path
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    other = scratch / "lo-worker-shims.other-run"
    other.mkdir()
    bad = invoke(worker_env, "nonquota", models=SOL, extra_env={"POLL": "x", "TMPDIR": str(scratch)})
    assert bad.returncode == 2 and sorted(p.name for p in scratch.iterdir()) == [other.name]
    Path(worker_env["pr_open"]).touch()
    invoke(worker_env, "nonquota", models=SOL, extra_env={"TMPDIR": str(scratch)})
    assert sorted(p.name for p in scratch.iterdir() if p.name.startswith("lo-worker-shims.")) == [other.name]
