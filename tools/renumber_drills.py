"""Preview or apply a drill ID migration from the repository root.

Run with Studio and other progress writers stopped. Keep the original id_map.json
until the migration succeeds so a failed Notion update can be retried by page ID.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from notion_sync import client
from notion_sync.id_map import prop_text
from progress_store import contained_progress_path, find_repo_root, pilot_mode, progress_root

DRILL_ID = re.compile(r"DRL-[A-Z0-9]+(?:-[A-Z0-9]+)*-[0-9]{2,}")


def drill_id(value: str) -> str:
    if len(value) > 128 or not DRILL_ID.fullmatch(value):
        raise argparse.ArgumentTypeError("Expected a drill ID such as DRL-MTH-T99-C01-U01-01")
    return value


def rename_pair(value: str) -> tuple[str, str]:
    old, separator, new = value.partition("=")
    if not separator:
        raise argparse.ArgumentTypeError("Use --rename OLD_ID=NEW_ID")
    return drill_id(old), drill_id(new)


def migration_order(renames: dict[str, str], deleted: set[str]) -> list[str]:
    targets = set(renames.values())
    if len(targets) != len(renames):
        raise ValueError("More than one drill maps to the same target")
    if deleted & (renames.keys() | targets):
        raise ValueError("A deleted ID cannot be a rename source or target")
    graph = {old: (new,) if new in renames else () for old, new in renames.items()}
    try:
        return list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("Rename mapping contains a cycle") from exc


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def plan_progress(renames: dict[str, str], deleted: set[str], root: str) -> tuple[dict[Path, bytes], dict[Path, bytes]]:
    originals: dict[Path, bytes] = {}
    outputs: dict[Path, bytes] = {}
    sources = renames.keys() | deleted
    targets = set(renames.values())
    free_targets = targets - sources
    for prefix in ("", "_notion_sync/"):
        paths = {did: Path(contained_progress_path(f"{prefix}{did}.json", root)) for did in sources | targets}
        for target in sorted(free_targets):
            if paths[target].exists():
                raise ValueError(f"Refusing to overwrite existing target {prefix}{target}.json")

        for old in sorted(sources):
            path = paths[old]
            if not path.exists():
                print(f"Progress: no {prefix}{old}.json")
                continue
            raw = originals[path] = path.read_bytes()
            doc = json.loads(raw) if not prefix else None
            if not prefix and (not isinstance(doc, dict) or doc.get("drillId") != old):
                raise ValueError(f"Progress drillId does not match {path.name}")
            if old in deleted:
                print(f"Progress: delete {prefix}{old}.json")
                continue
            new = renames[old]
            print(f"Progress: move {prefix}{old}.json -> {prefix}{new}.json")
            outputs[paths[new]] = json_bytes({**doc, "drillId": new}) if doc is not None else raw

    # Review outcomes can be newer than the per-drill record, so move their keys and IDs together.
    review_path = Path(contained_progress_path("review_items.json", root))
    if review_path.is_file():
        raw = review_path.read_bytes()
        schedule = json.loads(raw)
        if not isinstance(schedule, dict):
            raise ValueError("Expected a JSON object in review_items.json")
        items = schedule["items"] if isinstance(schedule.get("items"), dict) else schedule
        updated = {}
        for key, item in items.items():
            old = item.get("drillId") if isinstance(item, dict) else None
            if old in free_targets or key.split("/", 1)[0] in free_targets:
                raise ValueError(f"Refusing to overwrite existing review target {key}")
            if old in deleted:
                continue
            if old in renames:
                new = renames[old]
                qid = item.get("qid")
                if not isinstance(qid, str) or not qid:
                    raise ValueError(f"Review item has no question ID: {key}")
                key, item = f"{new}/{qid}", {**item, "drillId": new}
            if key in updated:
                raise ValueError(f"Refusing to overwrite existing review target {key}")
            updated[key] = item
        if updated != items:
            print("Progress: migrate matching entries in review_items.json")
            originals[review_path] = raw
            outputs[review_path] = json_bytes({**schedule, "items": updated} if items is not schedule else updated)
    return originals, outputs


def apply_progress(directory: Path, originals: dict[Path, bytes], outputs: dict[Path, bytes]) -> None:
    if not originals:
        return
    for path, original in originals.items():
        if path.read_bytes() != original:
            raise ValueError(f"Progress changed during preflight: {path.name}")

    stage = Path(tempfile.mkdtemp(prefix=".renumber-drills-", dir=directory))
    backups: dict[Path, Path] = {}
    installed: list[Path] = []
    try:
        staged = {}
        for index, (path, data) in enumerate(outputs.items()):
            new_file = stage / f"new-{index}"
            new_file.write_bytes(data)
            new_file.chmod(0o600)
            staged[path] = new_file
        for path in originals:
            backup = stage / "original" / path.relative_to(directory)
            backup.parent.mkdir(parents=True, exist_ok=True)
            path.rename(backup)
            backups[path] = backup
        for path, new_file in staged.items():
            os.link(new_file, path)  # Publish atomically and fail if the target appeared after preflight.
            installed.append(path)
    except BaseException:
        try:
            for path in installed:
                path.unlink()
            for path, backup in backups.items():
                os.link(backup, path)
        except OSError as exc:
            raise RuntimeError(f"Progress rollback requires recovery from {stage}") from exc
        shutil.rmtree(stage)
        raise
    shutil.rmtree(stage)


def text_property(kind: str, content: str) -> dict:
    return {kind: [{"type": "text", "text": {"content": content}}]}


def plan_notion(
    id_map: dict, renames: dict[str, str], deleted: set[str], order: list[str]
) -> list[tuple[str, str, str | None, str]]:
    sources = renames.keys() | deleted
    for new in sorted(set(renames.values()) - sources):
        if new in id_map:
            raise ValueError(f"Notion target already has a page in id_map.json: {new}")
    plan = []
    pages = set()
    for old in [*order, *sorted(deleted)]:
        entry = id_map.get(old, {})
        page_id = entry.get("id")
        title = entry.get("title", "")
        if not page_id or page_id.replace("-", "") in pages:
            raise ValueError(f"Expected a distinct Notion page in id_map.json for {old}")
        pages.add(page_id.replace("-", ""))
        new = renames.get(old)
        if new:
            if old in title:
                title = title.replace(old, new)
            title_update = f"; title: {title}" if old in entry.get("title", "") else ""
            print(f"Notion: update {page_id} Drill ID {old} -> {new}{title_update}")
            print("Notion: update the saved file path and Practice Studio link where present")
        else:
            print(f"Notion: trash {page_id} ({old})")
        plan.append((page_id, old, new, title))
    return plan


def studio_link_updates(page_id: str, old: str, new: str, token: str) -> list[tuple[str, dict]]:
    updates = []
    for block in client.get_all_blocks(page_id, token):
        if block.get("type") != "callout":
            continue
        rich_text = block["callout"]["rich_text"]
        text = "".join(part.get("plain_text", "") for part in rich_text)
        if "Open in Practice Studio" not in text or old not in text:
            continue
        parts = []
        for part in rich_text:
            kind = part["type"]
            value = dict(part[kind])
            if kind == "text":
                value["content"] = value["content"].replace(old, new)
                if link := value.get("link"):
                    value["link"] = {"url": link["url"].replace(old, new)}
            parts.append({"type": kind, kind: value, "annotations": part["annotations"]})
        updates.append((f"blocks/{block['id']}", {"callout": {"rich_text": parts}}))
    return updates


def apply_notion(plan: list[tuple[str, str, str | None, str]], token: str) -> None:
    updates = []
    for page_id, old, new, title in plan:
        endpoint = f"pages/{page_id}"
        page = client.notion_request("GET", endpoint, token)
        properties = page["properties"]
        if prop_text(properties.get("Drill ID")) not in (old, new) or (new and page.get("archived")):
            raise ValueError(f"Notion page for {old} has an unexpected Drill ID or archive state")
        if not new:
            updates.append((endpoint, {"archived": True}))
            continue
        props = {"Drill ID": text_property("rich_text", new), "Drill": text_property("title", title)}
        if path := prop_text(properties.get("Local File Path")):
            props["Local File Path"] = text_property("rich_text", path.replace(old, new))
        updates.append((endpoint, {"properties": props}))
        updates.extend(studio_link_updates(page_id, old, new, token))
    for endpoint, payload in updates:
        client.notion_request("PATCH", endpoint, token, payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rename", action="append", type=rename_pair, default=[], metavar="OLD_ID=NEW_ID")
    parser.add_argument("--delete", action="append", type=drill_id, default=[], metavar="DRILL_ID")
    parser.add_argument("--apply", action="store_true", help="Apply files and Notion changes. Default: preview only.")
    args = parser.parse_args(argv)
    renames, deleted = dict(args.rename), set(args.delete)
    if not (renames or deleted) or len(renames) != len(args.rename):
        parser.error("Specify at least one operation and use each rename source only once")

    try:
        order = migration_order(renames, deleted)
        root = find_repo_root()
        directory = Path(progress_root(root))
        skip_notion = pilot_mode() or os.getenv("NOTION_DRY_RUN", "").strip().lower() in ("1", "true", "yes")
        print(f"{'Apply' if args.apply else 'Dry run'}: {directory}")
        originals, outputs = plan_progress(renames, deleted, root)
        registry = json.loads((Path(root) / "id_map.json").read_text(encoding="utf-8"))
        plan = plan_notion(registry, renames, deleted, order)
        if args.apply:
            if skip_notion:
                print("Notion: dry-run or pilot mode enabled; no requests sent")
            else:
                token = client.require_token(os.getenv("NOTION_TOKEN") or client.load_env().get("NOTION_TOKEN"))
                apply_notion(plan, token)
            apply_progress(directory, originals, outputs)
            print("Progress: migration applied")
        print(
            "After the live Notion changes, regenerate id_map.json with notion_sync.id_map.rebuild_id_map and save_id_map."
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Renumber failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
