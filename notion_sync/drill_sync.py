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
import json
import os
import re
import sys
from collections.abc import Callable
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
    get_all_blocks,
    load_env,
    notion_request,
    reconciling,
    remaining_sync_seconds,
    retry_page_cleanup,
    sync_deadline,
    sync_progress,
)
from notion_sync.id_map import save_id_map
from progress_store import (
    apply_progress,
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


def _block_rich_text(block: dict) -> list[dict]:
    body = block.get(block.get("type", ""), {})
    return body.get("rich_text", []) if isinstance(body, dict) else []


def _block_text(block: dict) -> str:
    """Return plain text from a Notion block's rich text, for sync-log deduplication."""
    rich_text = _block_rich_text(block)
    return "".join(item.get("plain_text") or item.get("text", {}).get("content", "") for item in rich_text)


def _page_mention_id(item: dict) -> str:
    if item.get("type") == "mention" and item.get("mention", {}).get("type") == "page":
        page_id = item["mention"].get("page", {}).get("id") or ""
        return page_id.replace("-", "").lower()
    return ""


def _has_mistake_log_entry(blocks: list[dict], attempt_date: str, drill_id: str, id_map: dict) -> bool:
    """Match a date plus either the drill mention or its literal ID in a unit log line."""
    drill_entry = id_map.get(drill_id)
    drill_page_id = drill_entry.get("id") if isinstance(drill_entry, dict) else drill_entry
    mention_id = drill_page_id.replace("-", "").lower() if drill_page_id else None
    for block in blocks:
        text = _block_text(block)
        if f"[{attempt_date}]" not in text:
            continue
        if drill_id in text or any(_page_mention_id(item) == mention_id for item in _block_rich_text(block)):
            return True
    return False


def _repoint_mistake_log_entry(
    blocks: list[dict], attempt_date: str, former_page_ids: list[str], page_id: str, token: str
) -> bool:
    former_mentions = {pid.replace("-", "").lower() for pid in former_page_ids}
    for block in blocks:
        if f"[{attempt_date}]" not in _block_text(block):
            continue
        rich_text = _block_rich_text(block)
        if not any(_page_mention_id(item) in former_mentions for item in rich_text):
            continue
        updated = []
        for item in rich_text:
            writable = {key: value for key, value in item.items() if key not in ("plain_text", "href")}
            if _page_mention_id(item) in former_mentions:
                writable["mention"] = {"type": "page", "page": {"id": page_id}}
            updated.append(writable)
        notion_request("PATCH", f"blocks/{block['id']}", token, {block["type"]: {"rich_text": updated}})
        return True
    return False


def update_unit_reviews(units: list[str], attempt_date: str, id_map: dict, token: str) -> dict:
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
            upd = review_update(unit, props["Mastery (0-4)"].get("number"), attempt_date)
            if not upd:
                continue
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
        if cache_updates:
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


def _is_timeout_failure(err: BaseException | str | None = None) -> bool:
    if isinstance(err, TimeoutError):
        return True
    if err is not None and "deadline exceeded" in str(err).lower():
        return True
    rem = remaining_sync_seconds()
    return rem is not None and rem <= 0


def _page_is_gone(page_id: str, token: str) -> bool:
    """True when a saved page was archived, trashed or deleted (a retry must not reuse it)."""
    try:
        page = notion_request("GET", f"pages/{page_id}", token)
    except RuntimeError as err:
        if "HTTP 404" in str(err):
            return True
        raise
    return bool(page.get("archived") or page.get("in_trash"))


def _active_drill_page_ids(db_id: str, drill_id: str, token: str) -> set[str]:
    payload = {"filter": {"property": "Drill ID", "rich_text": {"equals": drill_id}}}
    page_ids = set()
    while True:
        query = notion_request("POST", f"databases/{db_id}/query", token, payload)
        if not isinstance(query, dict) or not isinstance(query.get("results"), list):
            raise RuntimeError("Notion Drill ID query returned no results list")
        for page in query["results"]:
            if not isinstance(page, dict):
                raise RuntimeError("Notion Drill ID query returned an invalid row")
            if page.get("archived") or page.get("in_trash"):
                continue
            if not isinstance(page.get("id"), str) or not page["id"]:
                raise RuntimeError("Notion Drill ID query returned a row without a page ID")
            page_ids.add(page["id"])
        if not query.get("has_more"):
            return page_ids
        cursor = query.get("next_cursor")
        if not isinstance(cursor, str) or not cursor or cursor == payload.get("start_cursor"):
            raise RuntimeError("Notion Drill ID query returned an invalid page cursor")
        payload["start_cursor"] = cursor


def _degraded_sync(err: BaseException, path: str, content_only: bool) -> dict:
    prefix = "Notion was not updated (content-only)" if content_only else "Saved locally; Notion was not updated"
    out = {"ok": True, "localFilePath": path, "drillPageId": None, "degraded": True, "warning": f"{prefix}: {err}"}
    if _is_timeout_failure(err):
        out["timedOut"] = True
    return out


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
        retry_pending = set(retry["failedSteps"]) if retry else None
        former_page_ids = list(retry.get("formerDrillPageIds", [])) if retry else []
        if retry and _page_is_gone(retry["drillPageId"], token):
            # Recover page content and any completed log link for the replaced page.
            former_page_ids.append(retry["drillPageId"])
            retry_pending = (retry_pending - {"blockCleanup"}) | {"pageContent"}
            if has_mistake_log and "mistakeLog" not in retry_pending:
                retry_pending.add("mistakeLogLink")
            retry = None
        warning = None
        if retry:
            page_id = retry["drillPageId"]
            id_map[drill_id] = {"id": page_id, "title": title}
        else:
            results = _active_drill_page_ids(drills_db_id, drill_id, token)
            if results:
                page_id = min(results)
                if len(results) > 1:
                    warning = f"Found {len(results)} active Notion rows for {drill_id}. Selected page {page_id}."
                notion_request("PATCH", f"pages/{page_id}", token, {"icon": icon_payload, "properties": props})
            else:

                def reconcile_create() -> tuple[dict | None, dict | None]:
                    matches = _active_drill_page_ids(drills_db_id, drill_id, token)
                    if len(matches) == 1:
                        return {"id": matches.pop()}, None
                    # A query with no unique match cannot prove that the POST did not commit.
                    raise RuntimeError(f"Could not verify the Notion page for {drill_id} after an ambiguous create.")

                try:
                    with reconciling(reconcile_create):
                        created = notion_request(
                            "POST",
                            "pages",
                            token,
                            {"parent": {"database_id": drills_db_id}, "icon": icon_payload, "properties": props},
                        )
                except (OSError, RuntimeError, json.JSONDecodeError) as err:
                    return {**_degraded_sync(err, path, content_only), "failedSteps": ["drillPage"]}
                page_id = created["id"]
            id_map[drill_id] = {"id": page_id, "title": title}
            save_id_map(id_map)

        pending = retry_pending
        failed_steps = []
        cleanup_ids = []
        timed_out = False
        emit_progress(2, "pageContent", "Updating drill page blocks…")
        if pending is None or "pageContent" in pending:
            try:
                cleanup_failures = replace_page_blocks(page_id, blocks, drill_id, token) or []
                cleanup_ids = [block_id for block_id, _ in cleanup_failures]
                if any(_is_timeout_failure(msg) for _, msg in cleanup_failures):
                    timed_out = True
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

        # Also append attempt log to parent Unit or Chapter page if an attempt was made
        reviews = {}
        next_step = 3
        if units_to_review:
            emit_progress(next_step, "unitReview", "Updating unit mastery & schedule…")
            next_step += 1
            for unit in units_to_review:
                step = f"unitReview:{unit}"
                if pending is not None and step not in pending:
                    continue
                if timed_out or _is_timeout_failure():
                    timed_out = True
                    failed_steps.append(step)
                    continue
                try:
                    reviews.update(update_unit_reviews([unit], attempt_date, id_map, token))
                except (OSError, RuntimeError, ValueError) as err:
                    failed_steps.append(step)
                    if _is_timeout_failure(err):
                        timed_out = True
        write_mistake_log = pending is None or "mistakeLog" in pending
        log_step = "mistakeLog" if write_mistake_log else "mistakeLogLink"
        if has_mistake_log and (write_mistake_log or log_step in pending):
            emit_progress(next_step, "mistakeLog", "Updating Mistake Log…")
            if pilot_mode():
                print(f"[PILOT] skipped Notion write: unit Mistake Log append ({unit_code})", file=sys.stderr)
            elif timed_out or _is_timeout_failure():
                timed_out = True
                failed_steps.append(log_step)
            else:
                try:
                    from notion_sync.unit_page import insert_after, section_end

                    unit_blocks = get_all_blocks(parent_page_id, token)
                    repointed = former_page_ids and _repoint_mistake_log_entry(
                        unit_blocks, attempt_date, former_page_ids, page_id, token
                    )
                    if (
                        write_mistake_log
                        and not repointed
                        and not _has_mistake_log_entry(unit_blocks, attempt_date, drill_id, id_map)
                    ):
                        pct = summary.get("accuracyPct", 0)
                        mistakes_str = ", ".join(mistake_cats) if mistake_cats else "None"
                        log_line = (
                            f"**[{attempt_date}] [[{drill_id}]] ({diff_mode}, {q_count} Qs):** "
                            f"Score **{score}/{max_score} ({pct}%)** — Status: **{status}** | "
                            f"Mistake Tags: `{mistakes_str}` | Paper Divergence: {diverged_summary}"
                        )
                        # Append new results at the end of the learner's log section (rules/02 §7a).
                        insert_after(
                            parent_page_id,
                            section_end(unit_blocks, "Mistake Log"),
                            [bullet(log_line, id_map)],
                            token,
                            known_ids=[b["id"] for b in unit_blocks],
                        )
                except (OSError, RuntimeError) as err:
                    failed_steps.append(log_step)
                    if _is_timeout_failure(err):
                        timed_out = True

    result = {"ok": not failed_steps, "drillPageId": page_id, "parentPageId": parent_page_id, "unitReviews": reviews}
    if warning:
        result["warning"] = warning
    if timed_out:
        result["timedOut"] = True
    if failed_steps:
        next_retry = {"drillPageId": page_id, "failedSteps": failed_steps, "cleanupBlockIds": cleanup_ids}
        if former_page_ids and log_step in failed_steps:
            next_retry["formerDrillPageIds"] = former_page_ids
        result.update(
            partial=True,
            failedSteps=failed_steps,
            retry=next_retry,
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
        return _degraded_sync(err, path, content_only)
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
