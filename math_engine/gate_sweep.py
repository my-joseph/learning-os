"""Report-only gate sweep: run every baseline-backed step/period gate WITHOUT its baseline exemptions.

Baseline exemptions are whole-item fingerprints, so a new or changed gate's hits on grandfathered items stay
invisible to the normal gates. This sweep counts them, and with `--base <ref>` prints what changed between the
base ref's gate code and HEAD's gate code on the same corpus (new / cleared hits per gate), so a gate-authoring PR
can show "what this change does" instead of "items to add to a baseline".

    python -m math_engine.gate_sweep                  # counts per gate on the current corpus (HEAD gate code)
    python -m math_engine.gate_sweep --base origin/main   # plus new / cleared hits against the base gate code
    python -m math_engine.gate_sweep --json

`--base` runs that ref's repository code in a subprocess: use trusted refs (e.g. origin/main), never an untrusted PR
head. Exit codes: 0 ok, 2 usage or unusable base ref, 3 a gate result or its delta is unavailable (a gate's code
missing or raised on HEAD, or on the base ref with `--base`).

Read-only and zero-leak: it prints gate names, counts and item IDs only (never prompt, answer or step text), has no
write mode (nothing under the repository, a baseline or a drill is ever opened for writing; the base export lives in
a temp directory that is removed), and it is not a CI step. Do not use it to refresh a baseline.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

GATES = ("step-detail", "math-period", "l2-step-floor")
# Anything that looks like a write mode is refused before parsing, with a clear message.
_WRITE_FLAGS = frozenset(
    {"--write", "--update", "--update-baseline", "--refresh", "--refresh-baseline", "--fix", "--apply", "--save"}
    | {"--output", "--out", "-o", "--baseline-out", "--accept"}
)
Hit = tuple[str, str, str]
# Exit codes: 0 ok; 2 usage / unknown or unusable base ref / write-like flag; 3 a gate result or its delta is
# unavailable for at least one gate (the HEAD or base gate code is missing or raised). Silent partial results were
# the bug this prevents.
EXIT_DELTA_UNAVAILABLE = 3


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def collect(root: Path) -> dict[str, dict[str, Any]]:
    """Run each gate's detector over the active corpus at `root`, ignoring baselines. IDs only.

    Returns {gate: {"items": int|None, "hits": [[section, container, item], ...], "exempt": int|None,
    "error": str|None}}; a gate whose code is missing or unreadable reports `error` (an exception class name).
    """
    from math_engine import ai_drill_ingest as ai

    report: dict[str, dict[str, Any]] = {}

    def fingerprint_gate(name: str, errors_fn: str, fp_fn: str, load_fn: str) -> None:
        try:
            errors, fingerprint, loader = getattr(ai, errors_fn), getattr(ai, fp_fn), getattr(ai, load_fn)
            baseline = loader(root)
            hits: list[Hit] = []
            exempt = items = 0
            for section, container, item, prob in ai._step_detail_items(root):
                items += 1
                if errors(prob):
                    hits.append((section, container, item))
                    if baseline[section].get(container, {}).get(item) == fingerprint(prob):
                        exempt += 1
            report[name] = {"items": items, "hits": [list(h) for h in sorted(hits)], "exempt": exempt, "error": None}
        except Exception as exc:  # noqa: BLE001 - report the class only, never exception text
            report[name] = {"items": None, "hits": [], "exempt": None, "error": type(exc).__name__}

    fingerprint_gate("step-detail", "step_detail_errors", "problem_step_fingerprint", "load_step_detail_baseline")
    fingerprint_gate(
        "math-period",
        "sentence_final_math_period_errors",
        "problem_math_period_fingerprint",
        "load_math_period_baseline",
    )
    try:
        short_drills, total_drills = ai.collect_short_l2_problems(root)
        short_vars, total_vars = ai.collect_short_l2_variants(root)
        l2_hits: list[Hit] = [("drills", c, q) for c, es in short_drills.items() for q, _ in es]
        l2_hits += [("variants", c, v) for c, es in short_vars.items() for v, _ in es]
        base = ai.load_l2_step_floor_baseline(root)
        exempt_ids = {("drills", c, q) for c, qs in base["drills"].items() for q in qs}
        exempt_ids |= {("variants", c, v) for c, vs in base["variants"].items() for v in vs}
        report["l2-step-floor"] = {
            "items": total_drills + total_vars,
            "hits": [list(h) for h in sorted(l2_hits)],
            "exempt": sum(h in exempt_ids for h in l2_hits),
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001
        report["l2-step-floor"] = {"items": None, "hits": [], "exempt": None, "error": type(exc).__name__}
    return {gate: report[gate] for gate in GATES}


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)


def collect_at_ref(root: Path, ref: str) -> tuple[str, dict[str, dict[str, Any]]]:
    """(short sha, report): the base ref's gate code run over the corpus at `root`. Raises ValueError for a bad ref."""
    resolved = _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if resolved.returncode or not resolved.stdout.strip():
        raise ValueError(f"base ref {ref!r} not found; fetch it or pass an existing ref.")
    sha = resolved.stdout.decode().strip()
    tmp = Path(tempfile.mkdtemp(prefix="gate-sweep-base-"))
    try:
        export = tmp / "base"
        driver = tmp / "driver"
        export.mkdir()
        driver.mkdir()
        archive = subprocess.Popen(["git", "-C", str(root), "archive", sha], stdout=subprocess.PIPE)
        untar = subprocess.run(["tar", "-x", "-C", str(export)], stdin=archive.stdout, capture_output=True)
        archive.wait()
        if archive.returncode or untar.returncode:
            raise ValueError(f"could not export base ref {ref!r}.")
        # HEAD's sweep driver, imported against the base ref's math_engine / quality_rules code.
        shutil.copy(Path(__file__), driver / "gate_sweep_driver.py")
        env = {"PYTHONPATH": str(export), "PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        proc = subprocess.run(
            [sys.executable, str(driver / "gate_sweep_driver.py"), "--collect-json", "--root", str(root)],
            cwd=export,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode:
            raise ValueError(f"base ref {ref!r} gate code could not be run (exit {proc.returncode}).")
        return sha[:7], json.loads(proc.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def delta(head: dict[str, dict[str, Any]], base: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per gate {"new", "cleared"} hit lists, or {"new": None, "cleared": None, "error": "base: X"} when either
    side's gate code could not run (an empty hit list from a broken gate must never read as "all hits are new")."""
    out: dict[str, dict[str, Any]] = {}
    for gate in GATES:
        errors = [
            f"{side}: {rep[gate]['error']}" for side, rep in (("base", base), ("head", head)) if rep[gate]["error"]
        ]
        if errors:
            out[gate] = {"new": None, "cleared": None, "error": ", ".join(errors)}
            continue
        h = {tuple(x) for x in head[gate]["hits"]}
        b = {tuple(x) for x in base[gate]["hits"]}
        out[gate] = {
            "new": [list(x) for x in sorted(h - b)],
            "cleared": [list(x) for x in sorted(b - h)],
            "error": None,
        }
    return out


def _fmt_gate(gate: str, entry: dict[str, Any]) -> str:
    if entry["error"]:
        return f"{gate}: unavailable ({entry['error']})"
    hits, exempt = len(entry["hits"]), entry["exempt"]
    return f"{gate}: {hits} hit(s) over {entry['items']} item(s); {exempt} baseline-exempt, {hits - exempt} unbaselined"


def format_report(head: dict[str, Any], base_sha: str | None, base_ref: str | None, diff: dict[str, Any] | None) -> str:
    lines = ["Gate sweep (report-only; baselines are NOT applied, nothing is written)"]
    lines += [_fmt_gate(gate, head[gate]) for gate in GATES]
    if diff is not None:
        lines.append(f"Delta: {base_ref} ({base_sha}) gate code -> HEAD gate code, same corpus")
        for gate in GATES:
            if diff[gate].get("error"):
                lines.append(f"{gate}: delta unavailable ({diff[gate]['error']})")
                continue
            new, cleared = diff[gate]["new"], diff[gate]["cleared"]
            lines.append(f"{gate}: +{len(new)} new hit(s), -{len(cleared)} cleared hit(s)")
            lines += [f"  NEW {s} {c} {i}" for s, c, i in new]
            lines += [f"  CLEARED {s} {c} {i}" for s, c, i in cleared]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args_in = list(sys.argv[1:] if argv is None else argv)
    for arg in args_in:
        if arg.split("=", 1)[0] in _WRITE_FLAGS:
            print(
                f"error: {arg.split('=', 1)[0]}: the gate sweep is report-only and has no write mode.", file=sys.stderr
            )
            return 2
    ap = argparse.ArgumentParser(
        prog="python -m math_engine.gate_sweep", description=__doc__.split("\n\n")[0], allow_abbrev=False
    )
    ap.add_argument("--base", metavar="REF", help="also diff the REF gate code against HEAD's on this corpus")
    ap.add_argument("--json", action="store_true", help="print machine-readable output (IDs and counts only)")
    ap.add_argument("--root", type=Path, default=None, help="corpus root (default: this repository)")
    ap.add_argument("--collect-json", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(args_in)
    root = (args.root or _repo_root()).resolve()

    if args.collect_json:  # internal: used for the base-ref run
        print(json.dumps(collect(root)))
        return 0
    head = collect(root)
    base_sha = diff = None
    unavailable: list[str] = []
    if args.base:
        try:
            base_sha, base_report = collect_at_ref(_repo_root() if args.root is None else root, args.base)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        diff = delta(head, base_report)
        unavailable = [g for g in GATES if diff[g].get("error")]
    unavailable = [g for g in GATES if g in unavailable or head[g]["error"]]
    if args.json:
        print(json.dumps({"head": head, "base": args.base, "baseSha": base_sha, "delta": diff}))
    else:
        print(format_report(head, base_sha, args.base, diff))
    if unavailable:
        print(
            f"error: result or delta unavailable for {', '.join(unavailable)} (see the report above).", file=sys.stderr
        )
        return EXIT_DELTA_UNAVAILABLE
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
