"""Gap report between English language-vault archetypes and known format cards."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from english_engine.archetype_vault import (
    KNOWN_FORMATS_PATH,
    VAULT_DIR,
    load_known_formats,
    select_active_archetypes,
)

DEFAULT_VAULT = VAULT_DIR / "ENG-T01-C01.json"


def compute_archetype_gaps(
    vault_data: dict[str, Any],
    known_formats: dict[str, dict[str, str]],
) -> dict[str, Any]:
    """Report active archetypes with no usable format, missing format IDs, and unused formats."""
    active = select_active_archetypes(vault_data)
    archetypes_without_usable_format: list[str] = []
    nonexistent_format_refs: dict[str, list[str]] = {}
    used_formats: set[str] = set()

    for arch in active:
        key = arch["archetypeKey"]
        bound_ids = [fmt["formatId"] for fmt in arch.get("formats", [])]
        usable = [fid for fid in bound_ids if fid in known_formats]
        missing = [fid for fid in bound_ids if fid not in known_formats]
        if missing:
            nonexistent_format_refs[key] = sorted(set(missing))
        if not usable:
            archetypes_without_usable_format.append(key)
        used_formats.update(usable)

    unused_formats = sorted(set(known_formats) - used_formats)
    return {
        "chapterCode": vault_data.get("chapterCode"),
        "activeArchetypes": len(active),
        "knownFormats": len(known_formats),
        "archetypesWithoutUsableFormat": sorted(archetypes_without_usable_format),
        "nonexistentFormatRefs": nonexistent_format_refs,
        "unusedFormats": unused_formats,
        "note": "Unused formats are informational; not every format requires an archetype.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report English archetype and format-card coverage gaps.")
    parser.add_argument("--vault", type=Path, default=DEFAULT_VAULT, help="Path to language-vault JSON.")
    parser.add_argument("--formats", type=Path, default=KNOWN_FORMATS_PATH, help="Path to known_format_ids.json.")
    parser.add_argument("--catalogue", type=Path, default=None, help="Optional local ENG-formats-v1.jsonl.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output.")
    args = parser.parse_args(argv)

    vault_data = json.loads(args.vault.read_text(encoding="utf-8"))
    known_formats = load_known_formats(args.formats, args.catalogue)
    report = compute_archetype_gaps(vault_data, known_formats)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"Vault {report['chapterCode']}: {report['activeArchetypes']} active archetypes, "
            f"{report['knownFormats']} known formats"
        )
        print(
            "Archetypes without usable format:",
            ", ".join(report["archetypesWithoutUsableFormat"]) or "none",
        )
        print(
            "Nonexistent format refs:",
            json.dumps(report["nonexistentFormatRefs"]) if report["nonexistentFormatRefs"] else "none",
        )
        print(f"Unused formats ({len(report['unusedFormats'])}): {', '.join(report['unusedFormats'])}")
        print(f"Note: {report['note']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
