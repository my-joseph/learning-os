from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools/agents/run-worker.sh"
BRANCH = "fix/worker-test"


def run(cmd: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, check=True)


@pytest.fixture
def worker_env(tmp_path: Path) -> dict[str, Path | str]:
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
        'if [ "$1 $2" = \'pr list\' ] && [ -f "$PR_OPEN" ]; then\n'
        '  query=; while [ $# -gt 0 ]; do if [ "$1" = -q ]; then query=$2; shift 2; else shift; fi; done\n'
        '  oid=$(git --git-dir="$BARE_REPO" rev-parse "refs/heads/$BRANCH" 2>/dev/null || true)\n'
        '  if [ -n "$oid" ]; then\n'
        "    case $query in *headRefOid*) printf '%s\\n' \"$oid\";;\n"
        "      *number*) printf '1\\n';;\n"
        '      *) printf \'[{"number":1,"headRefOid":"%s"}]\\n\' "$oid";; esac\n'
        "  else printf '[]\\n'; fi\n"
        "else printf '[]\\n'; fi\n"
    )
    gh.chmod(0o755)

    agy = bin_dir / "agy"
    agy.write_text(
        "#!/bin/sh\n"
        "model=\n"
        'while [ $# -gt 0 ]; do if [ "$1" = --model ]; then model=$2; shift 2; else shift; fi; done\n'
        'if [ "$model" = model2 ]; then\n'
        "  case $MODEL2_ACTION in\n"
        "    auth_fail) printf 'Error: Authentication required\\n' >&2; exit 1;;\n"
        "    quota_text) printf 'quota exceeded\\n' >&2; exit 7;;\n"
        "  esac\n"
        "  printf 'model two commit\\n' >> tracked.txt\n"
        "  git add -A && git commit -m 'worker model two' && git push origin HEAD:$BRANCH\n"
        "  exit $?\n"
        "fi\n"
        "case $MODEL1_ACTION in\n"
        "  uncommitted_rc3) printf 'left uncommitted\\n' > uncommitted.txt; exit 3;;\n"
        "  quota_text) printf 'quota exceeded\\n' >&2; exit 7;;\n"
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
        "  readonly) exit 0;;\n"
        "esac\n"
        "exit 0\n"
    )
    agy.chmod(0o755)
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("worker prompt")
    return {
        "repo": repo,
        "bare": bare,
        "bin": bin_dir,
        "pr_open": pr_open,
        "prompt": prompt,
        "tmp": tmp_path,
    }


def invoke(
    env_info: dict[str, Path | str],
    action: str,
    *,
    models: str = "model1 model2",
    done_file: Path | None = None,
    action2: str = "",
    popen: bool = False,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    tmp_path = Path(env_info["tmp"])
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{env_info['bin']}:{env['PATH']}",
            "BRANCH": BRANCH,
            "BARE_REPO": str(env_info["bare"]),
            "PR_OPEN": str(env_info["pr_open"]),
            "MODEL1_ACTION": action,
            "MODEL2_ACTION": action2,
            "MODELS": models,
            "POLL": "1",
            "IDLE_AFTER_PR": "1",
            "MAX_SECS": "20",
            "USAGE_LOG": str(tmp_path / "usage.jsonl"),
        }
    )
    env.update(extra_env or {})
    env.pop("LEARNINGOS_PILOT", None)
    env.pop("NOTION_DRY_RUN", None)
    env.pop("LEARNINGOS_ROLE", None)
    env.pop("AGY_BIN", None)
    env.pop("CODEX_BIN", None)
    if done_file:
        env["DONE_FILE"] = str(done_file)
    else:
        env.pop("DONE_FILE", None)
    cmd = ["bash", str(RUNNER), str(env_info["repo"]), BRANCH, str(env_info["prompt"]), str(tmp_path / "worker.log")]
    if popen:
        return subprocess.Popen(cmd, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # type: ignore[return-value]
    return subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=30)


def test_existing_pr_rc3_falls_back_and_finishes_on_new_push(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    initial_head = run(
        ["git", "--git-dir", str(worker_env["bare"]), "rev-parse", f"refs/heads/{BRANCH}"]
    ).stdout.strip()
    result = invoke(worker_env, "uncommitted_rc3")
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 0, result.stderr
    assert "done: PR exists" in log
    assert "model model1 hit a limit (rc=3)" in log
    assert "start model=model2" in log
    updated_head = run(
        ["git", "--git-dir", str(worker_env["bare"]), "rev-parse", f"refs/heads/{BRANCH}"]
    ).stdout.strip()
    assert updated_head != initial_head


def test_existing_pr_quota_text_falls_back(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "quota_text")
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 0, result.stderr
    assert "model model1 hit a limit (rc=7)" in log
    assert "start model=model2" in log


def test_existing_pr_nonquota_failure_does_not_fall_back(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "nonquota")
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 1
    assert "failed rc=1 (not a quota error)" in log
    assert "start model=model2" not in log
    assert "done: PR exists" not in log


def test_existing_pr_rc0_without_push_is_not_done_or_retried(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "readonly")
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 1
    assert "finished rc=0 without advancing the existing PR" in log
    assert "start model=model2" not in log
    assert "done: PR exists" not in log


def test_fresh_branch_completes_when_model_creates_pr(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "create_pr", models="model1")
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 0, result.stderr
    assert "done: PR exists" in log
    assert "done: report written" not in log


def test_read_only_done_file_completion_logs_report_written(worker_env: dict[str, Path | str]) -> None:
    done_file = Path(worker_env["tmp"]) / "done.txt"
    done_file.write_text("report complete\n")
    result = invoke(worker_env, "readonly", models="model1", done_file=done_file)
    log = (Path(worker_env["tmp"]) / "worker.log").read_text()
    assert result.returncode == 0, result.stderr
    assert "done: report written" in log
    assert "done: PR exists" not in log


def test_read_only_missing_done_file_does_not_log_report_written(worker_env: dict[str, Path | str]) -> None:
    done_file = Path(worker_env["tmp"]) / "missing-done.txt"
    done_file.write_text("")
    result = invoke(worker_env, "readonly", models="model1", done_file=done_file)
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
    assert "BLOCKED_AUTH model1" in log
    assert "start model=model2" in log and "done: PR exists" in log


def test_all_models_auth_failed_exits_77_with_blocked_auth_lines(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "auth_fail", action2="auth_fail")
    log = _log(worker_env)
    assert result.returncode == 77
    assert "BLOCKED_AUTH model1" in log and "BLOCKED_AUTH model2" in log
    assert "do not relaunch" in log and "all models exhausted" not in log


def test_mixed_quota_and_auth_failures_keep_the_exhausted_exit_code(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "quota_text", action2="auth_fail")
    log = _log(worker_env)
    assert result.returncode == 1
    assert "hit a limit" in log and "BLOCKED_AUTH model2" in log and "all models exhausted" in log


def test_auth_text_from_an_earlier_run_segment_does_not_trigger(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    (Path(worker_env["tmp"]) / "worker.log").write_text("[old run] Error: Authentication required\n")
    result = invoke(worker_env, "nonquota")
    log = _log(worker_env)
    assert result.returncode == 1
    assert "BLOCKED_AUTH" not in log and "start model=model2" not in log
    assert "failed rc=1 (not a quota error)" in log


def test_clean_exit_creates_no_wip_ref(worker_env: dict[str, Path | str]) -> None:
    result = invoke(worker_env, "create_pr", models="model1")
    assert result.returncode == 0, result.stderr
    assert run(["git", "for-each-ref", "refs/wip"], cwd=Path(worker_env["repo"])).stdout.strip() == ""


def test_failure_with_uncommitted_work_snapshots_to_a_local_wip_ref_only(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    repo = Path(worker_env["repo"])
    head_before = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
    remote_before = _bare_head(worker_env)
    result = invoke(worker_env, "dirty_fail", models="model1")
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
    proc = invoke(worker_env, "hang_dirty", models="model1", popen=True)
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
    assert "BLOCKED_AUTH" not in log and "start model=model2" not in log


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
    result = invoke(worker_env, "symlink_fail", models="model1")
    repo = Path(worker_env["repo"])
    assert result.returncode == 1 and (repo / ".venv").is_symlink()
    assert run(["git", "for-each-ref", "refs/wip"], cwd=repo).stdout.strip() == ""


def _kill_twice(worker_env: dict[str, Path | str], first: int, second: int) -> tuple[int, list[str]]:
    Path(worker_env["pr_open"]).touch()
    repo = Path(worker_env["repo"])
    proc = invoke(worker_env, "hang_dirty", models="model1", popen=True)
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
    result = invoke(worker_env, "literal_star", models="model1")
    repo = Path(worker_env["repo"])
    assert result.returncode == 1
    refs = run(["git", "for-each-ref", "--format=%(refname)", "refs/wip"], cwd=repo).stdout.split()
    assert len(refs) == 1
    files = run(["git", "ls-tree", "-r", "--name-only", refs[0]], cwd=repo).stdout.split("\n")
    assert "*" in files and ".venv" not in files


def test_poll_not_below_auth_fast_window_logs_a_warning(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    invoke(worker_env, "nonquota", models="model1", extra_env={"AUTH_FAST_SECS": "1"})  # POLL is 1 in the harness
    assert "WARNING: POLL=1 >= AUTH_FAST_SECS=1" in _log(worker_env)


def test_default_poll_logs_no_auth_window_warning(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    invoke(worker_env, "nonquota", models="model1")
    assert "WARNING: POLL" not in _log(worker_env)


@pytest.mark.parametrize("name", ["POLL", "AUTH_FAST_SECS"])
@pytest.mark.parametrize("bad", ["abc", "0", "-5", "1.5", "007", "5 6"])
def test_non_positive_integer_timing_value_exits_2_with_one_message(
    worker_env: dict[str, Path | str], name: str, bad: str
) -> None:
    result = invoke(worker_env, "nonquota", models="model1", extra_env={name: bad})
    assert result.returncode == 2
    assert result.stderr.strip().splitlines() == [f"run-worker: {name} must be a positive integer (got '{bad}')"]
    assert not (Path(worker_env["tmp"]) / "worker.log").exists() or "BLOCKED" not in _log(worker_env)


def test_valid_integer_timing_values_are_accepted(worker_env: dict[str, Path | str]) -> None:
    Path(worker_env["pr_open"]).touch()
    result = invoke(worker_env, "nonquota", models="model1", extra_env={"POLL": "1", "AUTH_FAST_SECS": "90"})
    assert result.returncode == 1
    log = _log(worker_env)
    assert "start model=model1" in log and "failed rc=1 (not a quota error)" in log
    assert "WARNING: POLL" not in log  # POLL 1 < AUTH_FAST_SECS 90


def test_bad_timing_value_creates_no_shim_dir_and_a_run_removes_its_own(
    worker_env: dict[str, Path | str], tmp_path: Path
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    other = scratch / "lo-worker-shims.other-run"
    other.mkdir()
    bad = invoke(worker_env, "nonquota", models="model1", extra_env={"POLL": "x", "TMPDIR": str(scratch)})
    assert bad.returncode == 2 and sorted(p.name for p in scratch.iterdir()) == [other.name]
    Path(worker_env["pr_open"]).touch()
    invoke(worker_env, "nonquota", models="model1", extra_env={"TMPDIR": str(scratch)})
    assert sorted(p.name for p in scratch.iterdir() if p.name.startswith("lo-worker-shims.")) == [other.name]
