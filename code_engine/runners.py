# -*- coding: utf-8 -*-
"""Shared sandboxed PRG subprocess runners for Node JUnit, Vitest React/TSX, ESLint, and `tsc`."""

from __future__ import annotations

import json
import os
import re
import secrets
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from code_engine.lint_check import (
    TOOLS_LINT_DIR,
    UNTRUSTED_TOOL_CONFIG_NAMES,
    LintToolsMissingError,
    build_trusted_eslint_config,
    build_trusted_tsconfig,
    get_lint_binaries,
)
from code_engine.sandbox import (
    DEFAULT_REACT_TIMEOUT_SEC,
    DEFAULT_TIMEOUT_SEC,
    DEFAULT_TOOL_TIMEOUT_SEC,
    SandboxResult,
    create_sandbox_dir,
    run_isolated,
    run_node_isolated,
    run_vitest_isolated,
    stage_lab_copy,
    stage_workspace_copy,
)

TS_PRESETS = ("typescript-strict", "backend-sqlite", "react-dom")
_TSC_DIAG_RE = re.compile(r"^(.+?)\((\d+),(\d+)\):\s+(?:error|warning)\s+(TS\d+:\s*.*)$")
_LAB_TS_INCLUDE = ("src/**/*.ts", "src/**/*.tsx", "tests/**/*.test-d.ts")
_LAB_ESLINT_TS_INCLUDE = ("src/**/*.ts", "src/**/*.tsx")


def active_tools_lint_dir(*, respect_env_root: bool = False) -> Path:
    """Resolve `tools/lint` under `LEARNINGOS_ROOT` when requested and present, else `TOOLS_LINT_DIR`."""
    if respect_env_root:
        env_root = os.environ.get("LEARNINGOS_ROOT")
        if env_root:
            candidate = Path(env_root).resolve() / "tools" / "lint"
            if candidate.exists() or candidate.is_symlink():
                return candidate
    return TOOLS_LINT_DIR


def _symlink_shared_modules(dst_dir: Path, lint_dir: Path) -> None:
    shared_modules = (lint_dir / "node_modules").resolve()
    target = dst_dir / "node_modules"
    if shared_modules.is_dir() and not target.exists() and not target.is_symlink():
        target.symlink_to(shared_modules, target_is_directory=True)


def resolve_eslint_tools(*, respect_env_root: bool = False, missing_ok: bool = False) -> tuple[Path, Path] | None:
    """Return `(base_js, eslint_bin)` for the active lint toolkit."""
    lint_dir = active_tools_lint_dir(respect_env_root=respect_env_root)
    try:
        same_as_default = lint_dir.resolve() == TOOLS_LINT_DIR.resolve()
    except OSError:
        same_as_default = False
    if not same_as_default:
        base_js = lint_dir / "base.js"
        eslint_bin = lint_dir / "node_modules" / ".bin" / "eslint"
        if base_js.exists() and eslint_bin.exists():
            return base_js, eslint_bin
        if missing_ok:
            return None
        raise LintToolsMissingError(
            f"Lint toolkit not installed. Expected {base_js} and {eslint_bin}. Run `npm ci` in tools/lint."
        )
    try:
        return get_lint_binaries()
    except LintToolsMissingError:
        if missing_ok:
            return None
        raise


def resolve_tsc_bin(*, respect_env_root: bool = False, missing_ok: bool = False) -> Path | None:
    """Return the active TypeScript compiler (`tsc`) binary path."""
    lint_dir = active_tools_lint_dir(respect_env_root=respect_env_root)
    tsc_bin = (lint_dir if respect_env_root else lint_dir.resolve()) / "node_modules" / ".bin" / "tsc"
    if tsc_bin.exists():
        return tsc_bin
    if missing_ok:
        return None
    raise FileNotFoundError(f"TypeScript compiler not installed at {tsc_bin}. Run `npm ci` in tools/lint.")


def parse_junit_xml(raw: str, force_hidden: bool = False, *, require_complete: bool = False) -> list[dict[str, Any]]:
    """Parse Node or Vitest JUnit XML into normalized testcase dicts."""
    xml_start = raw.find("<?xml")
    if xml_start == -1:
        xml_start = raw.find("<testsuites")
    if xml_start == -1:
        return []

    xml_text = raw[xml_start:].strip()
    end_tag = "</testsuites>"
    end_idx = xml_text.rfind(end_tag)
    if end_idx != -1:
        xml_text = xml_text[: end_idx + len(end_tag)]

    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return []

    if require_complete:
        if root.tag not in {"testsuites", "testsuite"} or root.find(".//skipped") is not None:
            return []
        for suite in (root, *root.iterfind(".//testsuite")):
            declared = suite.get("tests")
            # Node counts immediate child suites as tests; Vitest reports the total number of cases.
            if declared is not None and declared not in {
                str(len(suite.findall("testcase")) + len(suite.findall("testsuite"))),
                str(len(suite.findall(".//testcase"))),
            }:
                return []

    cases: list[dict[str, Any]] = []
    for tc in root.findall(".//testcase"):
        name = tc.attrib.get("name", "")
        f_elem = tc.find("failure")
        if f_elem is None:
            f_elem = tc.find("error")
        fail_msg = f_elem.attrib.get("message", f_elem.text or "Assertion failed") if f_elem is not None else ""
        cases.append(
            {
                "name": name,
                "file": tc.attrib.get("file", ""),
                "classname": tc.attrib.get("classname", ""),
                "passed": f_elem is None,
                "failure_msg": fail_msg,
                "is_hidden": force_hidden or "HIDDEN" in name.upper(),
            }
        )
    return cases


def parse_completed_junit_run(raw: str, returncode: int, *, force_hidden: bool) -> list[dict[str, Any]]:
    """Reject incomplete reports and runner failures that are absent from the test cases."""
    cases = parse_junit_xml(raw, force_hidden=force_hidden, require_complete=True)
    return [] if (returncode != 0 and all(case["passed"] for case in cases)) else cases


INCOMPLETE_SUITE_NAME = "Test suite did not produce a complete report"


def incomplete_suite_case(qid: str, *, force_hidden: bool = False) -> dict[str, Any]:
    """The failed case that stands in for a scheduled suite with no complete report (same wording as Lab review).

    It carries no file name or message, so a hidden suite leaks nothing into learner-visible output."""
    return {
        "name": f"[{qid}] {INCOMPLETE_SUITE_NAME}",
        "file": "",
        "classname": "",
        "passed": False,
        "failure_msg": "",
        "is_hidden": force_hidden,
        "synthetic": True,
    }


def _error_case(name: str, msg: str, *, force_hidden: bool = False, file_hint: str = "") -> dict[str, Any]:
    return {
        "name": name,
        "file": file_hint,
        "classname": "",
        "passed": False,
        "failure_msg": msg,
        "is_hidden": force_hidden,
        "synthetic": True,  # a runner-level failure (timeout, limit, no report), not a test assertion
    }


def _check_proc_bounds(
    proc: SandboxResult,
    *,
    timeout_sec: float,
    timeout_name: str,
    truncated_name: str,
    force_hidden: bool = False,
    file_hint: str = "",
) -> list[dict[str, Any]] | None:
    if proc.timed_out:
        return [
            _error_case(
                timeout_name, f"Execution exceeded {timeout_sec}s limit", force_hidden=force_hidden, file_hint=file_hint
            )
        ]
    if proc.output_truncated:
        return [
            _error_case(
                truncated_name, "Execution exceeded output size limit", force_hidden=force_hidden, file_hint=file_hint
            )
        ]
    return None


def run_node_junit_cmd(
    node_args: Sequence[str],
    *,
    cwd: Path,
    sandbox_root: Path,
    force_hidden: bool = False,
    timeout_sec: float | None = None,
    file_hint: str = "",
    qid_hint: str = "Q01",
    require_complete: bool = False,
    run_node_fn: Callable[..., SandboxResult] = run_node_isolated,
) -> list[dict[str, Any]]:
    """Run one Node `--test --test-reporter=junit` command inside the sandbox and parse results.

    With `require_complete=True` (terminal submit), this enforces a one-file-per-invocation contract and runs
    the file through an authenticated runner-controlled harness/reporter pipe separate from learner stdout and
    stderr. A run that fails to load, registers no real tests, or emits missing/malformed/inconsistent report
    metadata is returned as one synthetic failed case instead of an empty list or raw process output."""
    eff_timeout = timeout_sec if timeout_sec is not None else DEFAULT_TIMEOUT_SEC
    args = list(node_args)
    if not require_complete:
        proc = run_node_fn(args, cwd=cwd, sandbox_root=sandbox_root, timeout_sec=eff_timeout)
        bounded = _check_proc_bounds(
            proc,
            timeout_sec=eff_timeout,
            timeout_name=f"[{qid_hint}] Timeout",
            truncated_name=f"[{qid_hint}] Output limit exceeded",
            force_hidden=force_hidden,
            file_hint=file_hint,
        )
        if bounded is not None:
            return bounded
        raw = proc.stdout + "\n" + proc.stderr
        parsed = parse_junit_xml(raw, force_hidden=force_hidden)
        if not parsed and proc.returncode != 0:
            return [_execution_failure(proc, qid_hint, force_hidden, file_hint)]
        return parsed

    node_flags, scheduled_file = _extract_single_scheduled_file(args)
    sbx_real = Path(os.path.realpath(sandbox_root))
    harness_args, nonce = _with_strict_node_harness(node_flags, scheduled_file, sbx_real)
    proc = run_node_fn(
        harness_args,
        cwd=cwd,
        sandbox_root=sbx_real,
        timeout_sec=eff_timeout,
        env_extra={_REPORT_NONCE_ENV: nonce},
        report_channel_env=_REPORT_FD_ENV,
    )
    bounded = _check_proc_bounds(
        proc,
        timeout_sec=eff_timeout,
        timeout_name=f"[{qid_hint}] Timeout",
        truncated_name=f"[{qid_hint}] Output limit exceeded",
        force_hidden=force_hidden,
        file_hint=file_hint,
    )
    if bounded is not None:
        return bounded
    verified = _parse_authenticated_node_report(
        proc.report_output,
        expected_nonce=nonce,
        expected_target=scheduled_file,
        returncode=proc.returncode,
        force_hidden=force_hidden,
    )
    if verified:
        return verified
    # Strict mode: any run without a verified complete report (load failure, zero tests, missing/invalid/forged
    # metadata, or rejected JUnit) gets the generic synthetic case; raw process output is never shown for it.
    return [incomplete_suite_case(qid_hint, force_hidden=force_hidden)]


def _execution_failure(proc: SandboxResult, qid_hint: str, force_hidden: bool, file_hint: str) -> dict[str, Any]:
    err_msg = (proc.stderr or proc.stdout or f"Exited with code {proc.returncode}").strip()
    return _error_case(f"[{qid_hint}] Execution failure", err_msg, force_hidden=force_hidden, file_hint=file_hint)


_REPORT_FD_ENV = "_PRG_REPORT_FD"
_REPORT_NONCE_ENV = "_PRG_REPORT_NONCE"
_MAX_REPORT_RECORDS = 10_000
_MAX_JSON_DEPTH = 16

# Trusted reporter + one-shot target loader for strict Node runs.
# Pre-binds module functions and intrinsics BEFORE any test/learner module loads, reads and immediately deletes
# the inherited pipe FD and per-run nonce from `process.env`, and writes flat authenticated JSON frames from
# primitive fields only directly to the runner pipe — completely isolated from learner stdout/stderr and without
# post-import `junit(replay())` or mutable prototype/export lookups.
_STRICT_NODE_REPORTER_JS = """import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const _writeSync = fs.writeSync.bind(fs);
const _resolve = path.resolve.bind(path);
const _toFileURL = pathToFileURL;
const _str = JSON.stringify;
const _String = String;
const _Number = Number;
const _Boolean = Boolean;
const _isInt = Number.isInteger;
const _slice = String.prototype.slice;

const _fd = _Number(process.env._PRG_REPORT_FD);
const _nonce = _String(process.env._PRG_REPORT_NONCE || "");
delete process.env._PRG_REPORT_FD;
delete process.env._PRG_REPORT_NONCE;

const _send = (line) => {
  _writeSync(_fd, line + "\\n");
};
const _s = (v) => _str(_String(v ?? ""));
const _b = (v) => (_Boolean(v) ? "true" : "false");
const _n = (v) => (_isInt(v) ? _String(v) : "null");

let _started = false;
export async function runTarget(targetArg) {
  if (_started) throw new Error("runner target already started");
  _started = true;
  const target = _resolve(targetArg);
  try {
    await import(_toFileURL(target).href);
    _send(`{"nonce":${_s(_nonce)},"kind":"loaded","ok":true,"target":${_s(targetArg)}}`);
  } catch {
    _send(`{"nonce":${_s(_nonce)},"kind":"loaded","ok":false,"target":${_s(targetArg)}}`);
    process.exitCode = 1;
  }
}

export default async function* reporter(source) {
  for await (const ev of source) {
    if (ev.type === "test:pass" || ev.type === "test:fail") {
      const d = ev.data || {};
      const det = d.details || {};
      let failureMsg = "";
      if (ev.type === "test:fail") {
        try {
          const err = det.error;
          const rawMsg =
            (err && err.cause && typeof err.cause.message === "string" && err.cause.message) ||
            (err && typeof err.message === "string" && err.message) ||
            "Assertion failed";
          failureMsg = _slice.call(_String(rawMsg), 0, 4096);
        } catch {
          failureMsg = "Assertion failed";
        }
      }
      const detailsType = typeof det.type === "string" ? _s(det.type) : "null";
      const classname =
        typeof d.classname === "string" ? d.classname : typeof det.classname === "string" ? det.classname : "";
      _send(
        `{"nonce":${_s(_nonce)},"kind":"event","eventType":${_s(ev.type)},"name":${_s(d.name ?? "")},"file":${_s(d.file ?? "")},"classname":${_s(classname)},"passed":${_b(ev.type === "test:pass")},"failureMsg":${_s(failureMsg)},"detailsType":${detailsType},"nesting":${_n(d.nesting)},"testId":${_n(d.testId)},"parentId":${_n(d.parentId)},"skip":${_b(d.skip)},"todo":${_b(d.todo)}}`
      );
    } else if (ev.type === "test:summary") {
      const c = (ev.data && ev.data.counts) || {};
      _send(
        `{"nonce":${_s(_nonce)},"kind":"summary","success":${_b(ev.data && ev.data.success)},"tests":${_n(c.tests ?? 0)},"passed":${_n(c.passed ?? 0)},"failed":${_n(c.failed ?? 0)},"skipped":${_n(c.skipped ?? 0)},"todo":${_n(c.todo ?? 0)},"cancelled":${_n(c.cancelled ?? 0)},"suites":${_n(c.suites ?? 0)}}`
      );
    }
  }
}
"""


def _extract_single_scheduled_file(args: Sequence[str]) -> tuple[list[str], str]:
    """Extract preserved node flags and enforce exactly one scheduled test file for strict runs."""
    node_flags: list[str] = []
    scheduled: list[str] = []
    skip_next = False
    for raw in args:
        arg = str(raw)
        if skip_next:
            skip_next = False
            continue
        if arg in ("--test-reporter", "--test-reporter-destination", "--test-isolation"):
            skip_next = True
            continue
        if arg == "--test" or arg.startswith(("--test-reporter=", "--test-reporter-destination=", "--test-isolation=")):
            continue
        if arg.startswith("-"):
            node_flags.append(arg)
        else:
            scheduled.append(arg)
    if len(scheduled) != 1:
        raise ValueError(
            f"Strict Node JUnit runner requires exactly one scheduled test file per invocation, got {len(scheduled)}"
        )
    return node_flags, scheduled[0]


def _with_strict_node_harness(
    node_flags: Sequence[str], scheduled_file: str, sandbox_root: Path
) -> tuple[list[str], str]:
    """Write the per-run trusted reporter + harness entry script inside resolved `sandbox_root`."""
    sbx_real = Path(os.path.realpath(sandbox_root))
    sbx_real.mkdir(parents=True, exist_ok=True)
    run_id = secrets.token_hex(8)
    nonce = secrets.token_hex(16)
    reporter_path = sbx_real / f"strict_reporter_{run_id}.mjs"
    harness_path = sbx_real / f"strict_harness_{run_id}.mjs"
    reporter_path.write_text(_STRICT_NODE_REPORTER_JS, encoding="utf-8")
    harness_path.write_text(
        f"import {{ runTarget }} from {json.dumps(str(reporter_path))};\nawait runTarget(process.argv[2]);\n",
        encoding="utf-8",
    )
    flags = list(node_flags)
    if "--frozen-intrinsics" not in flags:
        flags.insert(0, "--frozen-intrinsics")
    cmd_args = [
        *flags,
        f"--test-reporter={reporter_path}",
        "--test-reporter-destination=stderr",
        str(harness_path),
        scheduled_file,
    ]
    return cmd_args, nonce


def _is_strict_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _json_depth_within(text: str, max_depth: int = _MAX_JSON_DEPTH) -> bool:
    """Iterative nesting-depth guard run before `json.loads` to prevent `RecursionError`."""
    depth = 0
    in_str = False
    escaped = False
    for ch in text:
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
            if depth > max_depth:
                return False
        elif ch in "}]":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and not in_str


def _parse_authenticated_node_report(
    report_output: str,
    *,
    expected_nonce: str,
    expected_target: str,
    returncode: int,
    force_hidden: bool,
) -> list[dict[str, Any]] | None:
    """Validate authenticated JSON-line frames from the runner pipe and build testcase dicts directly from leaf events."""
    if not report_output or not expected_nonce:
        return None
    lines = [ln for ln in report_output.splitlines() if ln.strip()]
    if not lines or len(lines) > _MAX_REPORT_RECORDS:
        return None

    loaded: dict[str, Any] | None = None
    summary: dict[str, Any] | None = None
    events: list[dict[str, Any]] = []
    seen_test_ids: set[int] = set()

    for line in lines:
        if not _json_depth_within(line, _MAX_JSON_DEPTH):
            return None
        try:
            rec = json.loads(line)
        except (ValueError, RecursionError, TypeError):
            return None
        if not isinstance(rec, dict):
            return None
        nonce = rec.get("nonce")
        if not isinstance(nonce, str) or not secrets.compare_digest(nonce, expected_nonce):
            return None
        kind = rec.get("kind")
        if kind == "loaded":
            if loaded is not None:
                return None
            if not isinstance(rec.get("ok"), bool) or rec.get("target") != expected_target:
                return None
            loaded = rec
        elif kind == "summary":
            if summary is not None:
                return None
            if not isinstance(rec.get("success"), bool):
                return None
            int_keys = ("tests", "passed", "failed", "skipped", "todo", "cancelled", "suites")
            if not all(_is_strict_int(rec.get(k)) and rec[k] >= 0 for k in int_keys):
                return None
            summary = rec
        elif kind == "event":
            ev_type = rec.get("eventType")
            name = rec.get("name")
            file_val = rec.get("file")
            classname = rec.get("classname")
            passed = rec.get("passed")
            failure_msg = rec.get("failureMsg")
            details_type = rec.get("detailsType")
            nesting = rec.get("nesting")
            test_id = rec.get("testId")
            parent_id = rec.get("parentId")
            skip = rec.get("skip")
            todo = rec.get("todo")
            if (
                ev_type not in ("test:pass", "test:fail")
                or not isinstance(name, str)
                or not isinstance(file_val, str)
                or not isinstance(classname, str)
                or not isinstance(passed, bool)
                or passed != (ev_type == "test:pass")
                or not isinstance(failure_msg, str)
                or (details_type is not None and not isinstance(details_type, str))
                or not (_is_strict_int(nesting) and nesting >= 0)
                or not _is_strict_int(test_id)
                or not _is_strict_int(parent_id)
                or not isinstance(skip, bool)
                or not isinstance(todo, bool)
                or skip
                or todo
                or test_id in seen_test_ids
            ):
                return None
            seen_test_ids.add(test_id)
            events.append(rec)
        else:
            return None

    if loaded is None or loaded["ok"] is not True:
        return None
    if summary is None or not events:
        return None
    if summary["skipped"] != 0 or summary["todo"] != 0 or summary["cancelled"] != 0:
        return None
    if summary["tests"] <= 0 or summary["passed"] + summary["failed"] != summary["tests"]:
        return None
    if (returncode != 0 and summary["failed"] == 0) or (returncode == 0 and summary["failed"] > 0):
        return None

    parent_ids = {e["parentId"] for e in events}
    leaf_events = [e for e in events if e["detailsType"] != "suite" and e["testId"] not in parent_ids]
    if not leaf_events or summary["tests"] < len(leaf_events):
        return None
    leaf_failed = sum(1 for e in leaf_events if not e["passed"])
    if (summary["failed"] == 0 and leaf_failed != 0) or (summary["failed"] > 0 and leaf_failed == 0):
        return None

    return [
        {
            "name": e["name"],
            "file": e["file"],
            "classname": e["classname"],
            "passed": e["passed"],
            "failure_msg": "" if e["passed"] else (e["failureMsg"] or "Assertion failed"),
            "is_hidden": force_hidden or "HIDDEN" in e["name"].upper(),
        }
        for e in leaf_events
    ]


def run_vitest_junit(
    test_files: Sequence[Path],
    cwd: Path,
    *,
    timeout_sec: float | None = None,
    force_hidden: bool = False,
    env: Mapping[str, str] | None = None,
    require_complete: bool = False,
    sandbox_root: Path | None = None,
    tools_lint_dir: Path | None = None,
    extra_allowed_dirs: Sequence[Path] = (),
    unavailable_name: str = "React runner unavailable",
    run_vitest_fn: Callable[..., SandboxResult] = run_vitest_isolated,
) -> list[dict[str, Any]]:
    """Run React/TSX tests with shared Vitest inside the sandbox (never mutating `cwd`) and return JUnit cases."""
    tools_dir = (tools_lint_dir or TOOLS_LINT_DIR).resolve()
    shared_modules = (tools_dir / "node_modules").resolve()
    vitest = shared_modules / ".bin" / "vitest"
    if not vitest.is_file():
        return [
            _error_case(
                unavailable_name,
                f"Vitest is missing at {vitest}; run npm ci in tools/lint.",
                force_hidden=force_hidden,
            )
        ]

    eff_timeout = timeout_sec if timeout_sec is not None else DEFAULT_REACT_TIMEOUT_SEC
    cwd_real = Path(os.path.realpath(cwd))
    test_files_real = [Path(os.path.realpath(f)) for f in test_files]
    test_root = Path(os.path.commonpath([str(f.parent) for f in test_files_real])) if test_files_real else cwd_real

    own_sbx = create_sandbox_dir(prefix="prg_vitest_") if sandbox_root is None else None
    try:
        sbx_root = Path(os.path.realpath(own_sbx.name if own_sbx is not None else sandbox_root))
        _symlink_shared_modules(sbx_root, tools_dir)
        extra_real = tuple(Path(os.path.realpath(d)) for d in extra_allowed_dirs)
        allowed_dirs = list(
            dict.fromkeys(str(d) for d in (sbx_root, cwd_real, *extra_real, test_root, shared_modules, tools_dir))
        )
        config_path = sbx_root / f"vitest.config.{os.getpid()}.{id(test_files)}.ts"
        report_path = sbx_root / f"vitest-junit-{os.getpid()}-{id(test_files)}.xml"
        allow_js = ", ".join(json.dumps(d) for d in allowed_dirs)
        config_path.write_text(
            "import { defineConfig } from 'vitest/config';\n"
            f"export default defineConfig({{ root: {json.dumps(str(test_root))}, esbuild: {{ jsx: 'automatic' }}, test: {{ environment: 'jsdom', cache: false }}, server: {{ fs: {{ allow: [{allow_js}] }} }} }});\n",
            encoding="utf-8",
        )
        env_extra = {k: v for k, v in (env or {}).items() if k in ("LAB_SRC_DIR",)}
        proc = run_vitest_fn(
            test_files_real,
            cwd=cwd_real,
            sandbox_root=sbx_root,
            config_path=config_path,
            report_path=report_path,
            reporter="junit",
            timeout_sec=eff_timeout,
            env_extra=env_extra,
            tools_lint_dir=tools_dir,
        )
        bounded = _check_proc_bounds(
            proc,
            timeout_sec=eff_timeout,
            timeout_name="React test timeout",
            truncated_name="React test output limit exceeded",
            force_hidden=force_hidden,
        )
        if bounded is not None:
            return bounded
        try:
            raw = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        except (OSError, UnicodeError):
            raw = ""  # an unreadable report is an incomplete one, like malformed XML
        if require_complete:
            return parse_completed_junit_run(raw, proc.returncode, force_hidden=force_hidden)
        cases = parse_junit_xml(raw, force_hidden=force_hidden)
        if cases:
            return cases
        message = (proc.stderr or proc.stdout or f"Vitest exited with code {proc.returncode}").strip()
        return [_error_case("React test execution failure", message, force_hidden=force_hidden)]
    finally:
        if own_sbx is not None:
            own_sbx.cleanup()


def run_lab_tests(
    test_files: Sequence[Path],
    cwd: Path,
    src_dir: Path,
    *,
    force_hidden: bool = False,
    require_complete: bool = False,
    allowed_test_roots: Sequence[Path] | None = None,
    sandbox_prefix: str = "prg_lab_ingest_",
    tools_lint_dir: Path | None = None,
    unavailable_name: str = "React test runner unavailable",
    force_vitest: bool = False,
    run_node_fn: Callable[..., SandboxResult] = run_node_isolated,
    run_vitest_fn: Callable[..., SandboxResult] = run_vitest_isolated,
) -> list[dict[str, Any]]:
    """Run lab Node/TS or React TSX acceptance tests inside a per-run isolated sandbox."""
    if not test_files:
        return []
    tools_dir = (tools_lint_dir or TOOLS_LINT_DIR).resolve()
    with create_sandbox_dir(prefix=sandbox_prefix) as sbx_str:
        sbx_root = Path(os.path.realpath(sbx_str))
        work_dir, staged_src, staged_tests = stage_lab_copy(
            cwd, src_dir, test_files, sbx_root / "work", allowed_test_roots=allowed_test_roots
        )
        env_extra = {"LAB_SRC_DIR": str(staged_src.resolve())}
        if force_vitest or any(f.suffix == ".tsx" for f in staged_tests):
            _symlink_shared_modules(work_dir, tools_dir)
            return run_vitest_junit(
                staged_tests,
                work_dir,
                force_hidden=force_hidden,
                env=env_extra,
                require_complete=require_complete,
                sandbox_root=sbx_root,
                tools_lint_dir=tools_dir,
                extra_allowed_dirs=(staged_src,),
                unavailable_name=unavailable_name,
                run_vitest_fn=run_vitest_fn,
            )
        all_cases: list[dict[str, Any]] = []
        for tf in staged_tests:
            node_args = ["--experimental-strip-types"] if tf.suffix in (".ts", ".tsx") else []
            node_args.extend(["--test", "--test-reporter=junit", str(tf.relative_to(work_dir))])
            proc = run_node_fn(
                node_args, cwd=work_dir, sandbox_root=sbx_root, timeout_sec=DEFAULT_TIMEOUT_SEC, env_extra=env_extra
            )
            bounded = _check_proc_bounds(
                proc,
                timeout_sec=DEFAULT_TIMEOUT_SEC,
                timeout_name="Lab test timeout",
                truncated_name="Lab test output limit exceeded",
                force_hidden=force_hidden,
            )
            if bounded is not None:
                return bounded
            combined = proc.stdout + "\n" + proc.stderr
            if require_complete:
                file_cases = parse_completed_junit_run(combined, proc.returncode, force_hidden=force_hidden)
                if not file_cases:
                    return []
            else:
                file_cases = parse_junit_xml(combined, force_hidden=force_hidden)
            all_cases.extend(file_cases)
        return all_cases


def run_eslint_sandbox(
    target_dir: Path,
    *,
    target_arg: str = "src",
    stage_subdir: str | None = "src",
    tsconfig_include: Sequence[str] | None = _LAB_ESLINT_TS_INCLUDE,
    jsx: bool | None = None,
    symlink_node_modules: bool = True,
    file_label_override: str | None = None,
    lint_overrides: Sequence[dict[str, Any]] | None = None,
    respect_env_root: bool = False,
    missing_ok: bool = False,
    sandbox_prefix: str = "prg_eslint_",
) -> list[dict[str, Any]]:
    """Run ESLint on a staged copy of `target_dir` with a freshly generated trusted config."""
    tools = resolve_eslint_tools(respect_env_root=respect_env_root, missing_ok=missing_ok)
    if tools is None:
        return []
    base_js, eslint_bin = tools
    lint_dir = active_tools_lint_dir(respect_env_root=respect_env_root)

    with create_sandbox_dir(prefix=sandbox_prefix) as sbx_str:
        sbx_root = Path(os.path.realpath(sbx_str))
        work_dir = sbx_root / "work"
        dst = (work_dir / stage_subdir) if stage_subdir else work_dir
        staged_target = stage_workspace_copy(target_dir, dst, ignore_names=UNTRUSTED_TOOL_CONFIG_NAMES)
        cfg_path = work_dir / "eslint.config.mjs"
        cfg_path.write_text(build_trusted_eslint_config(base_js, lint_overrides), encoding="utf-8")
        if tsconfig_include is not None:
            has_tsx = jsx if jsx is not None else any(staged_target.rglob("*.tsx"))
            (work_dir / "tsconfig.json").write_text(
                json.dumps(build_trusted_tsconfig(include=tsconfig_include, jsx=has_tsx), indent=2) + "\n",
                encoding="utf-8",
            )
        if symlink_node_modules:
            _symlink_shared_modules(work_dir, lint_dir)
        proc = run_isolated(
            [str(eslint_bin), "--config", str(cfg_path), "--no-config-lookup", "--format", "json", target_arg],
            cwd=work_dir,
            sandbox_root=sbx_root,
            timeout_sec=DEFAULT_TOOL_TIMEOUT_SEC,
            use_node_permission=False,
        )
    if proc.timed_out:
        raise RuntimeError(f"ESLint timed out after {DEFAULT_TOOL_TIMEOUT_SEC}s")
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"ESLint failed (exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")
    try:
        results = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Failed to parse ESLint JSON output: {exc}\n{proc.stdout}") from exc

    findings: list[dict[str, Any]] = []
    for res in results:
        file_name = file_label_override if file_label_override is not None else Path(res.get("filePath", "")).name
        for msg in res.get("messages", []):
            findings.append(
                {
                    "file": file_name,
                    "line": int(msg.get("line", 0) or 0),
                    "rule": msg.get("ruleId") or "syntax",
                    "message": msg.get("message", ""),
                }
            )
    return findings


def run_tsc_sandbox(
    root_dir: Path,
    *,
    include: Sequence[str] = _LAB_TS_INCLUDE,
    jsx: bool | None = None,
    respect_env_root: bool = False,
    missing_ok: bool = False,
    sandbox_prefix: str = "prg_tsc_",
) -> SandboxResult | None:
    """Run `tsc --noEmit` on a staged copy of `root_dir` with a trusted `tsconfig.json`."""
    tsc_bin = resolve_tsc_bin(respect_env_root=respect_env_root, missing_ok=missing_ok)
    if tsc_bin is None:
        return None
    lint_dir = active_tools_lint_dir(respect_env_root=respect_env_root)

    with create_sandbox_dir(prefix=sandbox_prefix) as sbx_str:
        sbx_root = Path(os.path.realpath(sbx_str))
        work_dir = stage_workspace_copy(root_dir, sbx_root / "work", ignore_names=UNTRUSTED_TOOL_CONFIG_NAMES)
        is_jsx = (
            jsx
            if jsx is not None
            else (any((work_dir / "src").rglob("*.tsx")) if (work_dir / "src").is_dir() else False)
        )
        staged_tsconfig = work_dir / "tsconfig.json"
        staged_tsconfig.write_text(
            json.dumps(build_trusted_tsconfig(include=include, jsx=is_jsx), indent=2) + "\n", encoding="utf-8"
        )
        _symlink_shared_modules(work_dir, lint_dir)
        return run_isolated(
            [str(tsc_bin), "--noEmit", "--pretty", "false", "-p", str(staged_tsconfig)],
            cwd=work_dir,
            sandbox_root=sbx_root,
            timeout_sec=DEFAULT_TOOL_TIMEOUT_SEC,
            use_node_permission=False,
        )


def parse_tsc_diagnostics(
    proc: SandboxResult,
    *,
    filter_filename: str | None = None,
    include_file: bool = True,
) -> list[dict[str, Any]]:
    """Parse `tsc --noEmit --pretty false` output into structured diagnostic dicts."""
    if proc.timed_out:
        return [{"line": 0, "message": f"Typecheck timed out after {DEFAULT_TOOL_TIMEOUT_SEC}s"}]
    if proc.returncode == 0:
        return []
    diagnostics: list[dict[str, Any]] = []
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    for line in combined.splitlines():
        stripped = line.strip()
        m = _TSC_DIAG_RE.match(stripped)
        if m:
            file_part, line_no, _col, msg = m.groups()
            fname = Path(file_part).name
            if filter_filename is not None and fname != filter_filename:
                continue
            item: dict[str, Any] = {"line": int(line_no), "message": msg.strip()}
            if include_file:
                item["file"] = fname
            diagnostics.append(item)
        elif filter_filename is None and "error TS" in line:
            diagnostics.append({"line": 0, "message": stripped})
    if filter_filename is not None and not diagnostics:
        # Surface non-file-specific tsconfig/compiler errors if any occurred.
        for ln in combined.splitlines():
            stripped = ln.strip()
            if "error TS" in ln and not _TSC_DIAG_RE.match(stripped):
                diagnostics.append({"line": 0, "message": stripped})
    return diagnostics


def format_tsc_raw_lines(proc: SandboxResult) -> list[str]:
    """Format `tsc --noEmit` failure output as raw non-empty diagnostic lines."""
    if proc.timed_out:
        return [f"tsc timed out after {DEFAULT_TOOL_TIMEOUT_SEC}s"]
    if proc.returncode == 0:
        return []
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    lines = [ln.strip() for ln in combined.splitlines() if ln.strip()]
    return lines or [f"tsc failed with exit code {proc.returncode}"]
