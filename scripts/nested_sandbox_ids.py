"""Select the pytest node IDs the health check may rerun outside the outer Seatbelt (Run B). Read-only.

Run A (inside the outer OS sandbox) writes `--junitxml`; tests that start their own `sandbox-exec` fail there with
the `SandboxUnavailableError` sentence from `code_engine/sandbox.py`. A node ID is selected only when its failure
contains that exact sentence AND its file or its exact node ID is on the reviewed allowlists below. Everything else stays a real failure.
With `--tb=long` the sentence can also match the printed source listing of `code_engine/sandbox.py:993-995`, so
selection can only widen; this is fail-safe, because any Run B failure still counts as real.

    python -m scripts.nested_sandbox_ids logs/pytest-a.xml
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET

SENTENCE = "macOS Seatbelt (/usr/bin/sandbox-exec) is unavailable; refusing unconfined PRG execution."

# Reviewed single tests in otherwise unreviewed files: the file also holds many unrelated tests, so only these IDs.
ALLOWLIST_NODES = (
    "tests/test_choice_prompt_duplication_gate.py::test_code_contract_and_ingest_reject_choice_prompt_listing_options",
    "tests/test_quality_gates.py::TestQualityGates::test_5_valid_problems_pass_all_gates",
    "tests/test_unit_scope.py::test_prg_load_scope_archetypes_and_ingest_unit_stamp",
)

# Reviewed PRG/sandbox test files; a new file needs a review before it is added here.
ALLOWLIST = (
    "tests/test_ai_code_ingest.py",
    "tests/test_lab_ingest_react_dom.py",
    "tests/test_prg_review_record.py",
    "tests/test_prg_runner_isolation.py",
    "tests/test_prg_workspace_safety.py",
    "tests/test_sandbox_sigterm_race.py",
)


def node_id(classname: str, name: str) -> tuple[str, str]:
    """(file, node id) from a JUnit classname such as `tests.test_x.TestY` and a test name."""
    parts = classname.split(".")
    idx = next((i for i, p in enumerate(parts) if p.startswith("test_")), None)
    if idx is None:
        return "", ""
    path = "/".join(parts[: idx + 1]) + ".py"
    return path, "::".join([path, *parts[idx + 1 :], name])


def select(
    xml_path: str, allowlist: tuple[str, ...] = ALLOWLIST, nodes: tuple[str, ...] = ALLOWLIST_NODES
) -> tuple[list[str], list[str]]:
    """(selected node ids, other failed node ids that stay real failures)."""
    selected: list[str] = []
    other: list[str] = []
    for case in ET.parse(xml_path).getroot().iter("testcase"):
        bad = [c for c in list(case) if c.tag in ("failure", "error")]
        if not bad:
            continue
        path, nid = node_id(case.get("classname", ""), case.get("name", ""))
        text = "\n".join((c.get("message") or "") + "\n" + (c.text or "") for c in bad)
        if (path in allowlist or nid in nodes) and SENTENCE in text:
            selected.append(nid)
        else:
            other.append(nid or f"{case.get('classname')}::{case.get('name')}")
    return selected, other


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.nested_sandbox_ids", description=__doc__.split("\n\n")[0])
    ap.add_argument("junit_xml", help="Run A --junitxml file")
    args = ap.parse_args(argv)
    selected, other = select(args.junit_xml)
    print("\n".join(selected))
    print(f"selected {len(selected)} node id(s) for Run B; {len(other)} other failure(s) stay real", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
