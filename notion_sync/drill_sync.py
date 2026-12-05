#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Drill persistence + Notion sync (used by practice-studio's /api/sync-notion route).

- validate_and_sanitize_drill_doc: zero-leak guard for inputHint (rules/00_core.md section 6)
- save_drill_doc: sanitise in memory, then save learner progress to progress/<DRILL_ID>.json
  (drill content in drills/data is never rewritten; see progress_store.py)
- sync_drill_to_notion: save, then sync score/mistakes/steps to Notion ('Learning Practice & Drills')

Extracted from the retired practice_hub.py (P4). Run from the repo root (relative paths).
Imported by practice-studio's sync-notion route as `notion_sync.drill_sync`.
"""

import argparse
import contextvars
import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from code_engine.sandbox import JSON_SUFFIXES, assert_safe_contained_path
from notion_sync.blocks import (
    bullet,
    callout_block,
    code_block,
    divider_block,
    eq_block,
    h2,
    p_block,
    replace_page_blocks,
    toggle_block,
)
from notion_sync.client import (
    block_hash,
    get_all_blocks,
    load_env,
    notion_request,
    page_sync_context,
    remaining_sync_seconds,
    retry_page_cleanup,
    sync_deadline,
    sync_progress,
)
from notion_sync.id_map import save_id_map
from progress_store import (
    apply_progress,
    contained_progress_path,
    has_practice,
    is_timestamp_in_cycle,
    load_progress,
    merge_review_schedule,
    pilot_mode,
    save_progress,
    strip_progress,
)


def get_data_root() -> str:
    return os.environ.get("DRILLS_DATA_DIR", "drills/data")


def validate_and_sanitize_drill_doc(drill_doc: dict) -> None:
    """
    Strict Invariant: Zero-Leak Placeholder & Hint Policy.
    Detects and scrubs any answer spoilers or accidental e.g. leaks in inputHint.
    """
    for p in drill_doc.get("problems", []):
        accepted_tokens = set()
        for a in p.get("answerSpec", {}).get("accepted", []):
            s = str(a).strip().lower()
            if len(s) >= 2:
                accepted_tokens.add(s)
        plain = str(p.get("answerPlain", "")).strip().lower()
        if len(plain) >= 2:
            accepted_tokens.add(plain)
        disp = str(p.get("answerDisplay", "")).strip().lower()
        clean_disp = re.sub(r"\\[a-zA-Z]+|\$|\{|\}|\^", "", disp).strip()
        if len(clean_disp) >= 2:
            accepted_tokens.add(clean_disp)

        input_hint = p.get("inputHint")
        if input_hint:
            lower_hint = input_hint.lower()
            leaked = [tok for tok in accepted_tokens if tok in lower_hint]
            if leaked:
                cleaned = re.sub(r"\s*\([^)]*e\.g\.[^)]*\)", "", input_hint, flags=re.IGNORECASE).strip()
                if not any(tok in cleaned.lower() for tok in accepted_tokens) and len(cleaned) > 5:
                    p["inputHint"] = cleaned
                else:
                    if p.get("codeType") == "predict-output" or drill_doc.get("subject") == "PRG":
                        p["inputHint"] = "Type predicted output..."
                    else:
                        p["inputHint"] = "Type final answer..."


def _drill_content_path(drill_doc: dict) -> str:
    drill_id = drill_doc.get("drillId")
    if not drill_id:
        raise ValueError("Missing drillId")
    unit_code = drill_doc.get("unitCode", "MTH-T02-C01-U01")
    data_root = _contained_data_root()
    assert_safe_contained_path(
        f"{unit_code}/{drill_id}.json", data_root, relative=True, allow_missing=True, suffixes=JSON_SUFFIXES
    )
    return os.path.join(get_data_root(), unit_code, f"{drill_id}.json")


def save_drill_doc(drill_doc: dict) -> str:
    """Persist the learner's progress (progress/<DRILL_ID>.json) and return the drill's content path.

    The drill content file in drills/data is never rewritten here: practice must not dirty
    curriculum content. inputHint sanitisation is applied in memory so the Notion copy is clean.
    """
    path = _drill_content_path(drill_doc)
    validate_and_sanitize_drill_doc(drill_doc)
    save_progress(drill_doc)
    return path


REQUIRED_DRILL_FIELDS = ("drillId", "unitCode", "chapterCode", "topicCode", "problems")
REQUIRED_PROBLEM_FIELDS = ("id", "levelLabel", "category", "prompt")


def missing_sync_fields(drill_doc: dict) -> list[str]:
    """Fields the Notion page needs. Checked before any Notion call, so a gap never leaves a half-built page."""
    missing = [f"drill.{k}" for k in REQUIRED_DRILL_FIELDS if k != "problems" and not drill_doc.get(k)]
    problems = drill_doc.get("problems")
    if not isinstance(problems, list) or not problems:
        return [*missing, "drill.problems"]
    is_prg = drill_doc.get("subject") == "PRG" or str(drill_doc.get("unitCode", "")).startswith("PRG-")
    step_keys = ("explain",) if is_prg else ("latex", "explain")
    seen_ids: set[str] = set()
    for i, p in enumerate(problems, 1):
        if not isinstance(p, dict):
            missing.append(f"#{i}")
            continue
        pid = p.get("id") or f"#{i}"
        if not isinstance(pid, str) or pid in seen_ids:
            missing.append(f"#{i}.id (must be unique)")
        else:
            seen_ids.add(pid)
        missing += [f"{pid}.{k}" for k in REQUIRED_PROBLEM_FIELDS if not p.get(k)]
        for s_i, st in enumerate(p.get("steps") or [], 1):
            missing += [f"{pid}.steps[{s_i}].{k}" for k in step_keys if k not in st]
        spec = p.get("answerSpec") or {}
        if spec.get("type") == "choice":
            for o_i, opt in enumerate(spec.get("options") or [], 1):
                missing += [f"{pid}.options[{o_i}].{k}" for k in ("id", "label") if k not in opt]
    return missing


def covered_units(drill_doc: dict, unit_code: str, id_map: dict) -> list[str]:
    """Unit codes a drill covers: a unit drill covers its unit; a chapter mixed drill covers every unit its
    problems come from; a bridge drill covers every unit listed in each problem's `unitCodes`/`references`."""
    codes: list[str] = [unit_code] if "-U" in unit_code else []
    is_bridge = unit_code == "MTH-BRIDGE" or drill_doc.get("unitCode") == "MTH-BRIDGE"
    for p in drill_doc.get("problems", []):
        if not isinstance(p, dict):
            continue
        if p.get("unitCode") and p.get("unitCode") != "MTH-BRIDGE":
            codes.append(p["unitCode"])
        for u in p.get("unitCodes") or []:
            if isinstance(u, str) and u.strip():
                codes.append(u.strip())
        if is_bridge or p.get("unitCodes") or not p.get("unitCode"):
            for ref in p.get("references") or []:
                if isinstance(ref, str) and ref.strip() and not ref.strip().startswith("CON-"):
                    if "-U" in ref or is_bridge:
                        codes.append(ref.strip())
    return [u for u in dict.fromkeys(codes) if isinstance(id_map.get(u), dict)]


def unit_relation_ids(drill_doc: dict, unit_code: str, id_map: dict) -> list[str]:
    """Notion page IDs of the units a drill covers (see `covered_units`)."""
    return [id_map[u]["id"] for u in covered_units(drill_doc, unit_code, id_map)]


def _block_text(block: dict) -> str:
    """Return plain text from a Notion block's rich text, for sync-log deduplication."""
    body = block.get(block.get("type", ""), {})
    rich_text = body.get("rich_text", []) if isinstance(body, dict) else []
    return "".join(item.get("plain_text") or item.get("text", {}).get("content", "") for item in rich_text)


def _has_mistake_log_entry(blocks: list[dict], attempt_date: str, drill_id: str, id_map: dict) -> bool:
    """Match a date plus either the drill mention or its literal ID in a unit log line."""
    drill_entry = id_map.get(drill_id)
    drill_page_id = drill_entry.get("id") if isinstance(drill_entry, dict) else drill_entry
    for block in blocks:
        body = block.get(block.get("type", ""), {})
        rich_text = body.get("rich_text", []) if isinstance(body, dict) else []
        if f"[{attempt_date}]" not in _block_text(block):
            continue
        page_mention = any(
            item.get("type") == "mention"
            and item.get("mention", {}).get("type") == "page"
            and item.get("mention", {}).get("page", {}).get("id") == drill_page_id
            for item in rich_text
        )
        if page_mention or drill_id in _block_text(block):
            return True
    return False


def update_unit_reviews(
    units: list[str],
    attempt_date: str,
    id_map: dict,
    token: str,
    *,
    save_cache: bool = True,
) -> dict:
    """After practice, write evidence-based Mastery (0-4), Last Reviewed and Next Review to each unit page
    that has those properties (rules/01 §7-8). Returns {unit: update} for what was written."""
    if pilot_mode():
        print(f"[PILOT] skipped Notion write: unit review update ({', '.join(units)})", file=sys.stderr)
        return {}
    from scripts.weak_spots import review_update

    written = {}
    cache_updates = {}
    try:
        for unit in units:
            page_id = id_map[unit]["id"]
            props = notion_request("GET", f"pages/{page_id}", token).get("properties", {})
            if not all(k in props for k in ("Mastery (0-4)", "Last Reviewed", "Next Review")):
                continue
            current_mastery = props["Mastery (0-4)"].get("number")
            upd = review_update(unit, current_mastery, attempt_date)
            if not upd:
                continue
            current_last = (props["Last Reviewed"].get("date") or {}).get("start")
            current_next = (props["Next Review"].get("date") or {}).get("start")
            if (
                current_mastery != upd["mastery"]
                or current_last != upd["lastReviewed"]
                or current_next != upd["nextReview"]
            ):
                notion_request(
                    "PATCH",
                    f"pages/{page_id}",
                    token,
                    {
                        "properties": {
                            "Mastery (0-4)": {"number": upd["mastery"]},
                            "Last Reviewed": {"date": {"start": upd["lastReviewed"]}},
                            "Next Review": {"date": {"start": upd["nextReview"]}},
                        }
                    },
                )
            written[unit] = upd
            entry = {
                "mastery": upd["mastery"],
                "lastReviewed": upd["lastReviewed"],
                "nextReview": upd["nextReview"],
            }
            if isinstance(upd.get("masteryCap"), dict):
                entry["masteryCap"] = upd["masteryCap"]
            title = id_map[unit].get("title") if isinstance(id_map.get(unit), dict) else None
            if title:
                entry["title"] = title
            cache_updates[unit] = entry
    except TimeoutError:
        raise
    finally:
        if save_cache and cache_updates:
            merge_review_schedule(cache_updates)
    return written


def _mention_or_code(code: str, id_map: dict) -> str:
    return f"[[{code}]]" if code in id_map else f"`{code}`"


_NOTION_CHECK_VERDICTS = ("correct", "incorrect", "partial", "equivalent_not_in_form")


def _notion_attempt_evidence(state: dict | None, *, is_prg: bool) -> tuple[bool, bool]:
    """Return (attempted, skipped) for Notion disclosure and result eligibility."""
    if not isinstance(state, dict):
        return False, False
    cycle = state.get("cycleStartedAt")

    def in_cycle(ts: str | None) -> bool:
        return is_timestamp_in_cycle(ts, cycle if isinstance(cycle, str) else None)

    def records(key: str) -> list[dict]:
        raw = state.get(key)
        return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []

    current = [a.get("verdict") for a in records("attempts") if a.get("kind") != "variant" and in_cycle(a.get("ts"))]
    last_check = state.get("lastCheck")
    if not cycle and isinstance(last_check, dict):
        current.append(last_check.get("verdict"))
    skipped = "skipped" in current or (not cycle and state.get("skipped") is True)
    checked = any(v in _NOTION_CHECK_VERDICTS for v in current)

    def ran_tests(report: dict | None) -> bool:
        if not isinstance(report, dict) or not isinstance(report.get("allPassed"), bool):
            return False
        total = report.get("totalCount")
        if total is None:
            total = report.get("total")
        return (total is None or (type(total) in (int, float) and 0 < total < float("inf"))) and in_cycle(
            report.get("ts") or report.get("updatedAt")
        )

    attempted = checked or (
        is_prg
        and (
            any(ran_tests(run) for run in records("testRuns"))
            or ran_tests(state.get("lastTestReport"))
            or any(
                r.get("verdict") in ("pass", "revise") and in_cycle(r.get("at") or r.get("ts"))
                for r in records("reviews")
            )
        )
    )
    return attempted, skipped


def _stable_hash(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_sync_cache(drill_id: str) -> dict:
    try:
        path = contained_progress_path(f"_notion_sync_cache/{drill_id}.json")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_sync_cache(drill_id: str, cache: dict) -> None:
    try:
        path = contained_progress_path(f"_notion_sync_cache/{drill_id}.json")
    except ValueError:
        return
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=f".{drill_id}_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def _prop_plain_text(items: object) -> str:
    if not isinstance(items, list):
        return ""
    return "".join(
        item.get("plain_text") or (item.get("text") or {}).get("content", "")
        for item in items
        if isinstance(item, dict)
    )


def _page_properties_match(live_page: dict, expected_props: dict) -> bool:
    """Compare our owned Notion page properties against a live GET pages/{id} payload."""
    live_props = live_page.get("properties")
    if not isinstance(live_props, dict):
        return False
    for name, expected in expected_props.items():
        actual = live_props.get(name)
        if not isinstance(actual, dict):
            return False
        if "title" in expected:
            if _prop_plain_text(actual.get("title")) != _prop_plain_text(expected["title"]):
                return False
        elif "rich_text" in expected:
            if _prop_plain_text(actual.get("rich_text")) != _prop_plain_text(expected["rich_text"]):
                return False
        elif "select" in expected:
            exp_name = (expected.get("select") or {}).get("name")
            act_name = (actual.get("select") or {}).get("name")
            if act_name != exp_name:
                return False
        elif "number" in expected:
            exp_num = expected.get("number")
            act_num = actual.get("number")
            if exp_num is None or act_num is None:
                if act_num != exp_num:
                    return False
            elif float(act_num) != float(exp_num):
                return False
        elif "multi_select" in expected:
            exp_names = [x.get("name") for x in expected.get("multi_select") or [] if isinstance(x, dict)]
            act_names = [x.get("name") for x in actual.get("multi_select") or [] if isinstance(x, dict)]
            if act_names != exp_names:
                return False
        elif "relation" in expected:
            exp_ids = [x.get("id") for x in expected.get("relation") or [] if isinstance(x, dict)]
            act_ids = [x.get("id") for x in actual.get("relation") or [] if isinstance(x, dict)]
            if act_ids != exp_ids:
                return False
        elif "date" in expected:
            exp_start = (expected.get("date") or {}).get("start")
            act_start = (actual.get("date") or {}).get("start")
            if act_start != exp_start:
                return False
    return True


def _is_timeout_failure(err: BaseException | str | None = None) -> bool:
    if isinstance(err, TimeoutError):
        return True
    if isinstance(err, str) and "deadline exceeded" in err.lower():
        return True
    rem = remaining_sync_seconds()
    return rem is not None and rem <= 0


def _sync_drill_to_notion_with_deadline(
    drill_doc: dict,
    path: str,
    *,
    content_only: bool = False,
    retry: dict | None = None,
    progress_cb: Callable[[dict], None] | None = None,
) -> dict:
    env = load_env()
    token = env.get("NOTION_TOKEN")
    with open("id_map.json", "r", encoding="utf-8") as f:
        id_map = json.load(f)

    drills_entry = id_map.get("DRILLS_DB")
    drills_db_id = drills_entry["id"] if isinstance(drills_entry, dict) else drills_entry
    if not drills_db_id:
        raise RuntimeError("DRILLS_DB not found in id_map.json")

    drill_id = drill_doc["drillId"]
    unit_code = drill_doc["unitCode"]
    chapter_code = drill_doc["chapterCode"]
    topic_code = drill_doc["topicCode"]
    unit_title = drill_doc.get("unitTitle", unit_code)
    cfg = drill_doc.get("config", {})
    summary = drill_doc.get("sessionSummary", {})
    problems = drill_doc.get("problems", [])

    q_count = int(cfg.get("questionCount", len(problems)))
    diff_mode = cfg.get("difficultyMode", "Mixed Exam Mode")
    score = float(summary.get("score", 0))
    max_score = float(summary.get("maxScore", q_count))
    status = summary.get("practiceStatus", "Ready")
    mistake_cats = summary.get("mistakeCategories", [])
    diverged_summary = summary.get("divergedStepsSummary", "No diverged steps logged.")
    attempt_date = summary.get("attemptDate")

    is_prg = drill_doc.get("subject") == "PRG" or unit_code.startswith("PRG-")
    drill_kind = "Programming" if is_prg else "Math"
    title = f"{unit_title} — Verified {drill_kind} Drill ({q_count} Qs · {diff_mode})"
    is_unit = "-U" in unit_code
    scope_name = "Bridge Synthesis" if unit_code == "MTH-BRIDGE" else ("Unit Drill" if is_unit else "Chapter Mixed")

    props = {
        "Drill": {"title": [{"type": "text", "text": {"content": title}}]},
        "Drill ID": {"rich_text": [{"type": "text", "text": {"content": drill_id}}]},
        "Scope Level": {"select": {"name": scope_name}},
        "Format": {"select": {"name": "Interactive HTML"}},
        "Difficulty Mode": {"select": {"name": diff_mode}},
        "Question Count": {"number": q_count},
        "Practice Status": {"select": {"name": status}},
        "Score": {"number": score},
        "Max Score": {"number": max_score},
        "Mistake Categories": {
            "multi_select": [{"name": tag.replace(",", " /")[:100].strip()} for tag in mistake_cats]
        },
        "Diverged Steps Summary": {"rich_text": [{"type": "text", "text": {"content": diverged_summary[:1900]}}]},
        "Local File Path": {"rich_text": [{"type": "text", "text": {"content": path}}]},
    }
    unit_ids = unit_relation_ids(drill_doc, unit_code, id_map)
    if unit_ids:
        props["Units"] = {"relation": [{"id": i} for i in unit_ids]}
    if chapter_code in id_map:
        props["Chapters"] = {"relation": [{"id": id_map[chapter_code]["id"]}]}
    if topic_code in id_map:
        props["Topics"] = {"relation": [{"id": id_map[topic_code]["id"]}]}
    if attempt_date:
        props["Attempt Date"] = {"date": {"start": attempt_date}}

    icon_color = "blue" if is_prg else "purple"
    icon_payload = {"type": "icon", "icon": {"name": "code" if is_prg else "target", "color": icon_color}}
    page_payload = {"icon": icon_payload, "properties": props}
    props_hash = _stable_hash(page_payload)
    cache = {} if (content_only or pilot_mode()) else _load_sync_cache(drill_id)

    parent_entry = id_map.get(unit_code) or id_map.get(chapter_code)
    parent_page_id = parent_entry["id"] if isinstance(parent_entry, dict) else parent_entry
    units_to_review = covered_units(drill_doc, unit_code, id_map) if (attempt_date and not content_only) else []
    has_mistake_log = bool(attempt_date and parent_page_id and not content_only)
    total_steps = 2 + (1 if units_to_review else 0) + (1 if has_mistake_log else 0)
    progress_state = {"step": 1, "total": total_steps, "stage": "drillPage"}

    def emit_progress(step: int, stage: str, label: str) -> None:
        progress_state["step"] = step
        progress_state["stage"] = stage
        if progress_cb is not None:
            progress_cb({"step": step, "total": total_steps, "stage": stage, "label": label})

    def emit_retry_note(note: str) -> None:
        if progress_cb is not None:
            progress_cb(
                {
                    "step": progress_state["step"],
                    "total": progress_state["total"],
                    "stage": progress_state["stage"],
                    "label": note,
                }
            )

    # Populate Notion Drill Page Body with clean 100% English formatting
    player_url = f"http://localhost:3000/?drill={drill_id}"
    callout_color = "blue_background" if is_prg else "purple_background"

    # Extract Focus & Trap badges
    mistake_tags = drill_doc.get("mistakeTags", [])
    trap_bullets = (
        [
            bullet(f"**Trap:** `{tag.get('name', tag.get('id'))}` — {tag.get('label', '')}", id_map)
            for tag in mistake_tags[:4]
        ]
        if mistake_tags
        else [bullet("Enforce fundamental invariants and verify step-by-step logic.", id_map)]
    )

    skipped_count = int(
        summary.get(
            "skippedCount",
            sum(1 for p in problems if _notion_attempt_evidence(p.get("state"), is_prg=is_prg)[1]),
        )
    )
    skipped_problems = summary.get(
        "skippedProblems",
        [
            f"{p['id']} ({p.get('category')})"
            for p in problems
            if _notion_attempt_evidence(p.get("state"), is_prg=is_prg)[1]
        ],
    )

    skipped_str = f" | **Concept Gaps (Skipped):** `{skipped_count}`" if skipped_count > 0 else ""
    status_badge = (
        f"**Session Score:** `{score}/{max_score}` ({round((score / max_score) * 100, 1)}%) — Status: **{status}**{skipped_str}"
        if attempt_date or status != "Ready"
        else "**Session Status:** `Ready for Practice` — Awaiting learner attempt in Practice Studio / Terminal."
    )

    blocks = [
        callout_block(
            f"**Interactive {drill_kind} Drill (`{drill_id}`):** Data file `{path}` | Open in Practice Studio at `{player_url}`.\n"
            f"Scope: {_mention_or_code(unit_code, id_map)} | Chapter: {_mention_or_code(chapter_code, id_map)} | Topic: {_mention_or_code(topic_code, id_map)} | Config: `{q_count} Questions ({diff_mode})`\n"
            f"{status_badge}",
            id_map,
            color=callout_color,
        ),
        divider_block(),
        h2("1. Drill Blueprint & Learning Focus", id_map),
        p_block(
            f"This drill tests foundational mastery for {_mention_or_code(unit_code, id_map)}. "
            "Open the drill in Practice Studio to solve each problem independently.",
            id_map,
        ),
        bullet(
            "**Core Objectives:**",
            id_map,
            children=[
                bullet(f"Verify and solidify understanding of `{unit_title}`.", id_map),
                bullet(f"Solve all {q_count} questions adhering to exact formula and invariant boundaries.", id_map),
            ],
        ),
        bullet("**Common Traps & Invariant Guardrails:**", id_map, children=trap_bullets),
    ]

    if skipped_count > 0:
        blocks.append(
            callout_block(
                f"**Review Priority (Concept Gaps):** The learner skipped {skipped_count} questions without guessing: "
                + ", ".join(skipped_problems)
                + ". Prioritize these topics during the next Spaced Review.",
                id_map,
                color="orange_background",
            )
        )

    attempted_problems = [p for p in problems if _notion_attempt_evidence(p.get("state"), is_prg=is_prg)[0]]
    if attempted_problems:
        blocks.extend([divider_block(), h2("2. Attempted Questions & Step-by-Step Solutions", id_map)])

    for p in attempted_problems:
        ref_str = " ".join(f"([[{r}]])" for r in p.get("references", []) if r in id_map)
        header_line = f"**{p['id']} ({p['levelLabel']} — {p['category']}):** {p['prompt']}" + (
            f" {ref_str}" if ref_str else ""
        )
        children = []

        if p.get("codeSnippet"):
            children.append(code_block(p["codeSnippet"], lang=p.get("language", "javascript")))
        elif p.get("display"):
            children.append(eq_block(p["display"]))

        if p.get("answerSpec", {}).get("type") == "choice" and p.get("answerSpec", {}).get("options"):
            opt_bullets = [
                bullet(f"**Option {opt['id']}:** {opt['label']}", id_map) for opt in p["answerSpec"]["options"]
            ]
            children.append(bullet("**Multiple Choice Options:**", id_map, children=opt_bullets))

        if p.get("plainText"):
            children.append(p_block(f"**Plain-Text / CAS Input:** `{p['plainText']}`", id_map))
        if p.get("checkpointHint"):
            children.append(p_block(f"**Intermediate Checkpoint:** {p['checkpointHint']}", id_map))

        if not is_prg and p.get("steps"):
            aligned_lines = []
            for st in p.get("steps", []):
                latex_line = st["latex"].replace("=", "&=", 1) if "=" in st["latex"] else "& " + st["latex"]
                aligned_lines.append(latex_line)
            aligned_tex = "\\begin{aligned}\n" + " \\\\\n".join(aligned_lines) + "\n\\end{aligned}"
            children.append(eq_block(aligned_tex))

        for s_i, st in enumerate(p.get("steps", []), 1):
            children.append(bullet(f"**Step {s_i}:** {st['explain']}", id_map))

        final_ans = p.get("answerDisplay", "")
        if is_prg:
            children.append(p_block(f"**Verified Final Answer:** `{final_ans}`", id_map))
        else:
            children.append(p_block(f"**Verified Final Answer:** ${final_ans}$", id_map))

        blocks.append(toggle_block(header_line, children, id_map))

    with sync_progress(emit_retry_note if progress_cb is not None else None):
        emit_progress(1, "drillPage", "Updating drill record…")
        newly_created = False
        id_map_entry = id_map.get(drill_id)
        id_map_page_id = id_map_entry.get("id") if isinstance(id_map_entry, dict) else id_map_entry
        cached_page_id = cache.get("pageId") if isinstance(cache.get("pageId"), str) else None
        known_page_id = cached_page_id if (cached_page_id and cached_page_id == id_map_page_id) else None

        if retry:
            page_id = retry["drillPageId"]
            id_map[drill_id] = {"id": page_id, "title": title}
        else:
            resolved_from_cache = False
            if known_page_id:
                page_id = known_page_id
                try:
                    if cache.get("propsHash") == props_hash:
                        live_page = notion_request("GET", f"pages/{page_id}", token)
                        if live_page.get("archived") or live_page.get("in_trash"):
                            raise RuntimeError("HTTP 404 cached drill page archived")
                        if not _page_properties_match(live_page, props):
                            notion_request("PATCH", f"pages/{page_id}", token, page_payload)
                        resolved_from_cache = True
                    else:
                        notion_request("PATCH", f"pages/{page_id}", token, page_payload)
                        resolved_from_cache = True
                except RuntimeError as exc:
                    # Fall back to query/create if the cached page was deleted or archived in Notion.
                    if "HTTP 404" not in str(exc) and "archived" not in str(exc).lower():
                        raise
                    cache.pop("pageId", None)
                    cache.pop("propsHash", None)
                    cache.pop("blocksHash", None)
                    cache.pop("blockEntries", None)
                    cache.pop("dirty", None)
            if not resolved_from_cache:
                q = notion_request(
                    "POST",
                    f"databases/{drills_db_id}/query",
                    token,
                    {"filter": {"property": "Drill ID", "rich_text": {"equals": drill_id}}},
                )
                results = q.get("results", [])
                if results:
                    page_id = results[0]["id"]
                    notion_request("PATCH", f"pages/{page_id}", token, page_payload)
                else:
                    created = notion_request(
                        "POST",
                        "pages",
                        token,
                        {"parent": {"database_id": drills_db_id}, **page_payload},
                    )
                    page_id = created["id"]
                    newly_created = True
            desired_id_entry = {"id": page_id, "title": title}
            if id_map.get(drill_id) != desired_id_entry:
                id_map[drill_id] = desired_id_entry
                save_id_map(id_map)
            if not content_only and not pilot_mode():
                cache["pageId"] = page_id
                cache["propsHash"] = props_hash

        pending = set(retry["failedSteps"]) if retry else None
        failed_steps = []
        cleanup_ids = []
        timed_out = False
        blocks_hash = block_hash(blocks)
        emit_progress(2, "pageContent", "Updating drill page blocks…")
        if pending is None or "pageContent" in pending:

            def _mark_cache_dirty() -> None:
                if content_only or pilot_mode():
                    return
                cache["pageId"] = page_id
                cache["dirty"] = True
                cache.pop("blocksHash", None)
                cache.pop("blockEntries", None)
                _save_sync_cache(drill_id, cache)

            hint: dict = {
                "page_id": page_id,
                "newly_created": newly_created,
                "dirty": bool(cache.get("dirty")),
                "mark_dirty": _mark_cache_dirty,
            }
            if (
                not content_only
                and not cache.get("dirty")
                and cache.get("pageId") == page_id
                and isinstance(cache.get("blockEntries"), list)
            ):
                hint["cached_block_entries"] = cache["blockEntries"]
            try:
                with page_sync_context(hint):
                    cleanup_failures = replace_page_blocks(page_id, blocks, drill_id, token) or []
                cleanup_ids = [block_id for block_id, _ in cleanup_failures]
                if any(_is_timeout_failure(msg) for _, msg in cleanup_failures):
                    timed_out = True
                if not cleanup_ids and not content_only and not pilot_mode():
                    cache.pop("dirty", None)
                    cache["blocksHash"] = blocks_hash
                    if isinstance(hint.get("result_block_entries"), list):
                        cache["blockEntries"] = hint["result_block_entries"]
                    else:
                        cache.pop("blockEntries", None)
            except (OSError, RuntimeError) as err:
                failed_steps.append("pageContent")
                if _is_timeout_failure(err):
                    timed_out = True
        elif "blockCleanup" in pending:
            cleanup_ids = retry["cleanupBlockIds"]
            try:
                cleanup_failures = retry_page_cleanup(page_id, cleanup_ids, token, drill_id) or []
                cleanup_ids = [block_id for block_id, _ in cleanup_failures]
                if any(_is_timeout_failure(msg) for _, msg in cleanup_failures):
                    timed_out = True
            except (OSError, RuntimeError) as err:
                # A failed read cannot tell us which of the pending deletions already happened.
                if _is_timeout_failure(err):
                    timed_out = True
        if cleanup_ids:
            failed_steps.append("blockCleanup")
            if not content_only and not pilot_mode():
                cache["dirty"] = True
                cache.pop("blocksHash", None)
                cache.pop("blockEntries", None)

        # Also append attempt log to parent Unit or Chapter page if an attempt was made
        reviews = {}
        next_step = 3
        if units_to_review:
            emit_progress(next_step, "unitReview", "Updating unit mastery & schedule…")
            next_step += 1
            pending_units = [u for u in units_to_review if pending is None or f"unitReview:{u}" in pending]
            if timed_out or _is_timeout_failure():
                timed_out = True
                failed_steps.extend(f"unitReview:{u}" for u in pending_units)
            elif len(pending_units) == 1:
                unit = pending_units[0]
                try:
                    reviews.update(update_unit_reviews([unit], attempt_date, id_map, token))
                except (OSError, RuntimeError, ValueError) as err:
                    failed_steps.append(f"unitReview:{unit}")
                    if _is_timeout_failure(err):
                        timed_out = True
            elif len(pending_units) > 1:

                def _run_unit(u: str) -> tuple[str, dict | None, BaseException | None]:
                    try:
                        return (u, update_unit_reviews([u], attempt_date, id_map, token, save_cache=False), None)
                    except (OSError, RuntimeError, ValueError) as err:
                        return (u, None, err)

                with ThreadPoolExecutor(max_workers=min(4, len(pending_units))) as pool:
                    futures = [pool.submit(contextvars.copy_context().run, _run_unit, u) for u in pending_units]
                    unit_outcomes = [fut.result() for fut in futures]
                cache_batch = {}
                for u, upd_map, unit_err in unit_outcomes:
                    if upd_map is None:
                        failed_steps.append(f"unitReview:{u}")
                        if _is_timeout_failure(unit_err):
                            timed_out = True
                    else:
                        reviews.update(upd_map)
                        if u in upd_map:
                            upd = upd_map[u]
                            entry = {
                                "mastery": upd["mastery"],
                                "lastReviewed": upd["lastReviewed"],
                                "nextReview": upd["nextReview"],
                            }
                            if isinstance(upd.get("masteryCap"), dict):
                                entry["masteryCap"] = upd["masteryCap"]
                            title_u = id_map[u].get("title") if isinstance(id_map.get(u), dict) else None
                            if title_u:
                                entry["title"] = title_u
                            cache_batch[u] = entry
                if cache_batch:
                    merge_review_schedule(cache_batch)

        if has_mistake_log and (pending is None or "mistakeLog" in pending):
            emit_progress(next_step, "mistakeLog", "Updating Mistake Log…")
            if pilot_mode():
                print(f"[PILOT] skipped Notion write: unit Mistake Log append ({unit_code})", file=sys.stderr)
            elif timed_out or _is_timeout_failure():
                timed_out = True
                failed_steps.append("mistakeLog")
            else:
                mistake_key = f"{parent_page_id}:{attempt_date}"
                cached_keys = set(cache.get("mistakeLogKeys") or [])
                if pending is None and mistake_key in cached_keys:
                    emit_progress(next_step, "mistakeLog", "Mistake Log already up to date")
                else:
                    pct = summary.get("accuracyPct", 0)
                    mistakes_str = ", ".join(mistake_cats) if mistake_cats else "None"
                    log_line = (
                        f"**[{attempt_date}] [[{drill_id}]] ({diff_mode}, {q_count} Qs):** "
                        f"Score **{score}/{max_score} ({pct}%)** — Status: **{status}** | "
                        f"Mistake Tags: `{mistakes_str}` | Paper Divergence: {diverged_summary}"
                    )
                    try:
                        # Results go at the end of the learner's "My Implementation & Mistake Log" section (rules/02 §7a),
                        # or at the end of the page if it has no such section.
                        from notion_sync.unit_page import insert_after, section_end

                        unit_blocks = get_all_blocks(parent_page_id, token)
                        anchor = section_end(unit_blocks, "Mistake Log")
                        if not _has_mistake_log_entry(unit_blocks, attempt_date, drill_id, id_map):
                            insert_after(parent_page_id, anchor, [bullet(log_line, id_map)], token)
                        cached_keys.add(mistake_key)
                        cache["mistakeLogKeys"] = sorted(cached_keys)
                    except (OSError, RuntimeError) as err:
                        failed_steps.append("mistakeLog")
                        if _is_timeout_failure(err):
                            timed_out = True

        if not content_only and not pilot_mode() and cache:
            _save_sync_cache(drill_id, cache)

    result = {"ok": not failed_steps, "drillPageId": page_id, "parentPageId": parent_page_id, "unitReviews": reviews}
    if timed_out:
        result["timedOut"] = True
    if failed_steps:
        result.update(
            partial=True,
            failedSteps=failed_steps,
            retry={"drillPageId": page_id, "failedSteps": failed_steps, "cleanupBlockIds": cleanup_ids},
        )
    return result


def _sync_drill_to_notion_inner(
    drill_doc: dict,
    path: str,
    *,
    content_only: bool = False,
    retry: dict | None = None,
    progress_cb: Callable[[dict], None] | None = None,
) -> dict:
    """Run all Notion work under one bounded deadline (default 75s, always < 90s)."""
    try:
        deadline_s = float(os.environ.get("NOTION_SYNC_DEADLINE_S", "75"))
    except (TypeError, ValueError):
        deadline_s = 75.0
    if deadline_s <= 0:
        deadline_s = 0.001
    deadline_s = min(deadline_s, 89.0)
    with sync_deadline(deadline_s):
        kwargs: dict = {"content_only": content_only}
        if retry:
            kwargs["retry"] = retry
        if progress_cb is not None:
            kwargs["progress_cb"] = progress_cb
        return _sync_drill_to_notion_with_deadline(drill_doc, path, **kwargs)


def sync_drill_to_notion(
    drill_doc: dict,
    *,
    content_only: bool = False,
    save_local: bool = True,
    studio_results: bool = False,
    retry: dict | None = None,
    progress_cb: Callable[[dict], None] | None = None,
) -> dict:
    """Save locally (unless `content_only=True` or `save_local=False`), then sync to Notion.

    - Incomplete drill data -> ok False with the missing fields; nothing is sent to Notion.
    - Notion/network unavailable (incl. missing token) -> ok True, degraded: the file is saved
      locally (when not content-only) and the sync can simply be retried.
    - Incomplete remote writes -> partial with failedSteps and a server-side retry plan.
    - Any other error is a bug -> ok False (never reported as success).
    """
    path = _drill_content_path(drill_doc)
    missing = missing_sync_fields(drill_doc)
    if missing:
        return {
            "ok": False,
            "localFilePath": path,
            "error": "Drill is missing fields needed for the Notion page: "
            + ", ".join(missing[:12])
            + (f" (+{len(missing) - 12} more)" if len(missing) > 12 else ""),
        }
    # Studio supplies a canonical snapshot with progress already loaded from
    # disk. Pristine registration runs through the authoring CLI.
    if content_only or studio_results or not save_local:
        validate_and_sanitize_drill_doc(drill_doc)
    else:
        save_drill_doc(drill_doc)
        apply_progress(drill_doc, load_progress(drill_doc["drillId"]))

    if studio_results:
        if pilot_mode():
            return {"ok": True, "localFilePath": path, "pilotSkipped": True}
        is_prg = drill_doc.get("subject") == "PRG" or drill_doc["unitCode"].startswith("PRG-")
        if not any(any(_notion_attempt_evidence(p.get("state"), is_prg=is_prg)) for p in drill_doc["problems"]):
            return {"ok": False, "localFilePath": path, "error": "Save an attempt or skip before syncing to Notion."}

    is_dry_run = os.environ.get("NOTION_DRY_RUN", "").lower() in ("1", "true", "yes") or drill_doc.get("dryRun")
    if is_dry_run:
        return {
            "ok": True,
            "localFilePath": path,
            "drillPageId": f"mock-{drill_doc.get('drillId')}",
            "parentPageId": None,
            "dryRun": True,
        }
    if pilot_mode() and has_practice(drill_doc):
        print(f"[PILOT] skipped Notion write: drill result sync ({drill_doc.get('drillId')})", file=sys.stderr)
        return {
            "ok": True,
            "localFilePath": path,
            "drillPageId": None,
            "parentPageId": None,
            "pilotSkipped": True,
        }
    try:
        inner_kwargs: dict = {}
        if retry:
            inner_kwargs["retry"] = retry
        if progress_cb is not None:
            inner_kwargs["progress_cb"] = progress_cb
        if content_only:
            inner_kwargs["content_only"] = True
        return _sync_drill_to_notion_inner(drill_doc, path, **inner_kwargs)
    except (OSError, RuntimeError) as err:
        # notion_request raises RuntimeError for HTTP errors / MissingNotionToken, OSError for network.
        prefix = "Notion was not updated (content-only)" if content_only else "Saved locally; Notion was not updated"
        out: dict = {
            "ok": True,
            "localFilePath": path,
            "drillPageId": None,
            "degraded": True,
            "warning": f"{prefix}: {err}",
        }
        if isinstance(err, TimeoutError) or "deadline exceeded" in str(err).lower():
            out["timedOut"] = True
        return out
    except Exception as err:  # noqa: BLE001 - surfaced to the Studio as a failure, not swallowed
        return {"ok": False, "localFilePath": path, "error": f"Notion sync failed: {type(err).__name__}: {err}"}


def _contained_data_root() -> Path:
    configured = os.environ.get("DRILLS_DATA_DIR")
    checkout = Path.cwd()
    root = Path(configured) if configured else checkout / "drills" / "data"
    boundary = checkout if root.absolute().is_relative_to(checkout) else root
    return assert_safe_contained_path(root, boundary, expect_file=False, allow_missing=True)


def _resolve_drill_path(target: str) -> Path:
    """Resolve a drill JSON path from a file path or a DRILL_ID under get_data_root()."""
    candidate = Path(target)
    data_root = _contained_data_root()
    if candidate.suffix == ".json":
        boundary = data_root if candidate.absolute().is_relative_to(data_root) else candidate.parent
        return assert_safe_contained_path(candidate, boundary, suffixes=JSON_SUFFIXES)

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", target):
        raise ValueError("Invalid drill ID")
    matches = []
    for item in sorted(data_root.rglob(f"{target}.json")):
        try:
            matches.append(assert_safe_contained_path(item, data_root, suffixes=JSON_SUFFIXES))
        except (OSError, ValueError):
            continue
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise FileNotFoundError(f"Multiple drill files matched '{target}': {', '.join(str(m) for m in matches)}")
    raise FileNotFoundError(f"Drill not found: '{target}' (checked path and {data_root}/**/{target}.json)")


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entrypoint: sync a pristine or attempted drill JSON to Notion."""
    parser = argparse.ArgumentParser(
        prog="python -m notion_sync.drill_sync",
        description="Save drill progress locally and sync the drill record to Notion.",
    )
    parser.add_argument("target", help="Drill ID (e.g. DRL-PRG-T00-C02-U01-01) or path to drill JSON")
    parser.add_argument("--dry-run", action="store_true", help="Run preflight and local save without calling Notion")
    parser.add_argument(
        "--content-only",
        action="store_true",
        help="Refresh the drill's Notion page with merged progress without writing local progress or unit reviews/Mistake Log",
    )
    args = parser.parse_args(argv)

    try:
        drill_path = _resolve_drill_path(args.target)
        drill_doc = strip_progress(json.loads(drill_path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    drill_id = drill_doc.get("drillId")
    if drill_id:
        apply_progress(drill_doc, load_progress(drill_id))

    if args.dry_run:
        drill_doc["dryRun"] = True

    result = sync_drill_to_notion(drill_doc, content_only=args.content_only)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
