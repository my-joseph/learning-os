# -*- coding: utf-8 -*-
"""Shared Notion REST client (stdlib only): .env loader, IPv4 patch, SSL context, retrying request.

Importing this module applies the process-wide IPv4-only and 15s default socket timeout settings.

Behaviour notes:
- TLS is always verified. If the macOS system bundle exists it is used,
  otherwise Python's default trust store.
- Only transient failures are retried: network errors, 409 (conflict),
  429 (rate limit, honours Retry-After) and 5xx. A 400/401/403/404 fails
  immediately with Notion's error body, instead of sleeping ~95s first.
- `replace_page_blocks` appends the new content BEFORE deleting the old,
  so a network failure midway never leaves a page empty.
"""

import contextvars
import difflib
import hashlib
import http.client
import json
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

NOTION_VERSION = "2022-06-28"
RETRYABLE_STATUS = {409, 429, 500, 502, 503, 504}
MAX_DEADLINE_RETRY_WAIT_S = 10.0
_UPDATABLE_LEAF_TYPES = {"callout", "paragraph", "heading_2", "heading_3", "quote", "equation", "code", "to_do"}
_sync_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar("notion_sync_deadline", default=None)
_progress_callback: contextvars.ContextVar[Callable[[str], None] | None] = contextvars.ContextVar(
    "notion_sync_progress", default=None
)
_page_sync_state: contextvars.ContextVar[dict | None] = contextvars.ContextVar("notion_page_sync_state", default=None)
_retry_network_errors: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "notion_retry_network_errors", default=True
)
_append_known_ids: contextvars.ContextVar[set[str] | None] = contextvars.ContextVar(
    "notion_append_known_ids", default=None
)

_DEFAULT_ANNOTATIONS = {
    "bold": False,
    "italic": False,
    "strikethrough": False,
    "underline": False,
    "code": False,
    "color": "default",
}


@contextmanager
def _network_retries(enabled: bool):
    token = _retry_network_errors.set(enabled)
    try:
        yield
    finally:
        _retry_network_errors.reset(token)


@contextmanager
def _known_block_ids(ids: set[str] | None):
    token = _append_known_ids.set(ids)
    try:
        yield
    finally:
        _append_known_ids.reset(token)


@contextmanager
def sync_deadline(timeout_s: float):
    """Set a thread/task-local monotonic deadline for a complete Notion sync."""
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    token = _sync_deadline.set(deadline)
    try:
        yield
    finally:
        _sync_deadline.reset(token)


@contextmanager
def sync_progress(callback: Callable[[str], None] | None):
    """Set a thread/task-local status callback for long retry waits."""
    token = _progress_callback.set(callback)
    try:
        yield
    finally:
        _progress_callback.reset(token)


@contextmanager
def page_sync_context(state: dict):
    """Pass per-call page hints (newly_created, cached_block_entries) and capture resulting block entries."""
    token = _page_sync_state.set(state)
    try:
        yield state
    finally:
        _page_sync_state.reset(token)


def block_hash(block: dict) -> str:
    """Return a stable SHA-256 hex digest of a Notion block payload."""
    encoded = json.dumps(block, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def remaining_sync_seconds() -> float | None:
    """Return the active sync budget, or ``None`` when no deadline is active."""
    deadline = _sync_deadline.get()
    return None if deadline is None else deadline - time.monotonic()


def _ensure_sync_time() -> float | None:
    remaining = remaining_sync_seconds()
    if remaining is not None and remaining <= 0:
        raise TimeoutError("Notion sync deadline exceeded")
    return remaining


socket.setdefaulttimeout(15)


def main_checkout_env(cwd: str = ".") -> str | None:
    """In a git worktree `.git` is a file (`gitdir: <main>/.git/worktrees/<name>`).
    Return `<main>/.env` if it exists, so worktrees use the main checkout's secrets without copying them."""
    try:
        with open(os.path.join(cwd, ".git"), "r", encoding="utf-8") as f:
            text = f.read().strip()
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    gitdir = os.path.abspath(os.path.join(cwd, text.split(":", 1)[1].strip()))
    worktrees_dir = os.path.dirname(gitdir)
    if os.path.basename(worktrees_dir) != "worktrees":
        return None
    candidate = os.path.join(os.path.dirname(os.path.dirname(worktrees_dir)), ".env")
    return candidate if os.path.exists(candidate) else None


def load_env(path: str = ".env") -> dict[str, str]:
    """Read KEY=VALUE pairs. With the default path, a git worktree falls back to the main checkout's .env."""
    env = {}
    if path == ".env" and not os.path.exists(path):
        path = main_checkout_env() or path
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
    return env


# Force IPv4 to avoid macOS / Cloudflare IPv6 socket hang.
orig_getaddrinfo = socket.getaddrinfo


def getaddrinfo_ipv4(host, port, family=0, type=0, proto=0, flags=0):
    return orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)


socket.getaddrinfo = getaddrinfo_ipv4


def make_ssl_context():
    if os.path.exists("/etc/ssl/cert.pem"):
        return ssl.create_default_context(cafile="/etc/ssl/cert.pem")
    return ssl.create_default_context()


SSL_CTX = make_ssl_context()


class MissingNotionToken(RuntimeError):
    """Raised before any network call when no Notion token was loaded."""


def require_token(token: str | None) -> str:
    if not token or str(token).strip() in ("", "None"):
        env_path = os.path.join(os.getcwd(), ".env")
        where = "exists but has no NOTION_TOKEN" if os.path.exists(env_path) else "does not exist"
        raise MissingNotionToken(
            f"NOTION_TOKEN not found: {env_path} {where}. "
            "Run from the repo root (or a git worktree of it) whose main checkout holds .env."
        )
    return token


def notion_request(method: str, endpoint: str, token: str, payload: dict | None = None, max_retries: int = 7) -> dict:
    require_token(token)
    url = f"https://api.notion.com/v1/{endpoint}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
        "Connection": "close",
    }
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    retry_limit = min(max_retries, 4) if remaining_sync_seconds() is not None else max_retries
    for attempt in range(retry_limit):
        remaining = _ensure_sync_time()
        last = attempt == retry_limit - 1
        retry_note = "Temporary Notion error — retrying…"
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            timeout = min(15.0, remaining) if remaining is not None else 30.0
            with urllib.request.urlopen(req, context=SSL_CTX, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            if e.code not in RETRYABLE_STATUS or last:
                raise RuntimeError(f"HTTP {e.code} on {method} {endpoint}: {body}") from e
            retry_after = e.headers.get("Retry-After") if e.headers else None
            has_retry_after = False
            try:
                if retry_after:
                    wait = float(retry_after)
                    has_retry_after = True
                else:
                    wait = 1.5 * (2**attempt)
            except ValueError:
                wait = 1.5 * (2**attempt)
            if remaining is not None:
                if has_retry_after and wait > MAX_DEADLINE_RETRY_WAIT_S:
                    raise TimeoutError(
                        f"Notion sync deadline exceeded (Retry-After {wait:g}s exceeds retry budget)"
                    ) from e
                wait = min(wait, MAX_DEADLINE_RETRY_WAIT_S)
            else:
                wait = min(wait, 60)
            if e.code == 429:
                retry_note = f"Rate-limited by Notion — retrying in {max(1, round(wait))}s…"
        except (
            urllib.error.URLError,
            ConnectionResetError,
            ssl.SSLError,
            TimeoutError,
            OSError,
            http.client.HTTPException,
        ):
            if not _retry_network_errors.get() or last:
                raise
            wait = 1.5 * (2**attempt)
            if remaining is not None:
                wait = min(wait, MAX_DEADLINE_RETRY_WAIT_S)
        remaining = _ensure_sync_time()
        if remaining is not None and wait >= remaining:
            raise TimeoutError("Notion sync deadline exceeded")
        if wait >= 1.0:
            cb = _progress_callback.get()
            if cb is not None:
                cb(retry_note)
        time.sleep(wait)


def get_all_blocks(block_id: str, token: str) -> list[dict]:
    blocks = []
    cursor = None
    while True:
        ep = f"blocks/{block_id}/children?page_size=100"
        if cursor:
            ep += f"&start_cursor={cursor}"
        res = notion_request("GET", ep, token)
        blocks.extend(res.get("results", []))
        if not res.get("has_more"):
            break
        cursor = res.get("next_cursor")
    return blocks


def _normalize_rich_text_item(item: dict) -> tuple:
    stype = item.get("type")
    raw_ann = item.get("annotations") or {}
    ann = {k: raw_ann.get(k, v) for k, v in _DEFAULT_ANNOTATIONS.items()}
    if stype == "text":
        val = (item.get("text") or {}).get("content", "")
    elif stype == "equation":
        val = (item.get("equation") or {}).get("expression", "")
    elif stype == "mention":
        val = item.get("mention")
    else:
        val = item.get("plain_text", "")
    return (stype, val, ann)


def _canonical_block_content(block: dict) -> tuple:
    btype = block.get("type")
    body = block.get(btype) if isinstance(block.get(btype), dict) else {}
    rich_text = [_normalize_rich_text_item(rt) for rt in (body.get("rich_text") or []) if isinstance(rt, dict)]
    has_children = bool(block.get("has_children") or body.get("children"))
    color = body.get("color", "default") if ("color" in body or btype == "callout") else None
    language = body.get("language") if btype == "code" else None
    expression = body.get("expression") if btype == "equation" else None
    checked = bool(body.get("checked", False)) if btype == "to_do" else None
    caption = (
        [_normalize_rich_text_item(rt) for rt in (body.get("caption") or []) if isinstance(rt, dict)]
        if "caption" in body
        else None
    )
    return (btype, rich_text, has_children, color, language, expression, checked, caption)


def _content_hash(block: dict) -> str:
    """Hash canonical block content across local payloads and Notion GET responses."""
    encoded = json.dumps(
        _canonical_block_content(block), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _live_block_fingerprint(block: dict) -> str:
    """Hash Notion's serialized block state (including inline children/icon/archive flags) to detect remote edits."""
    btype = block.get("type")
    body = block.get(btype) if isinstance(block.get(btype), dict) else {}
    children = [_live_block_fingerprint(c) for c in (body.get("children") or []) if isinstance(c, dict)]
    payload = {
        "content": _canonical_block_content(block),
        "archived": bool(block.get("archived", False)),
        "in_trash": bool(block.get("in_trash", False)),
        "icon": body.get("icon"),
        "children": children,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _make_block_entry(
    new_block: dict, server_block: dict | None, bid: str | None = None, new_hash: str | None = None
) -> dict:
    resolved_id = bid or (server_block.get("id") if isinstance(server_block, dict) else None)
    ref_block = server_block if isinstance(server_block, dict) and server_block.get("type") else new_block
    entry: dict = {
        "id": resolved_id,
        "hash": new_hash or block_hash(new_block),
        "liveHash": _live_block_fingerprint(ref_block),
    }
    if isinstance(server_block, dict) and server_block.get("last_edited_time"):
        entry["lastEditedTime"] = server_block["last_edited_time"]
    return entry


def _match_landed_batch(
    live: list[dict],
    batch: list[dict],
    *,
    anchor_id: str | None,
    known_ids: set[str] | None,
) -> list[dict]:
    """Return the prefix of `batch` that already landed in `live` in matching content hash and order."""
    if not batch or not live:
        return []
    batch_hashes = [_content_hash(b) for b in batch]

    if anchor_id is not None:
        anchor_idx = next((i for i, b in enumerate(live) if b.get("id") == anchor_id), None)
        if anchor_idx is None:
            return []
        tail = live[anchor_idx + 1 :]
        if known_ids is not None:
            candidates = []
            for b in tail:
                if b.get("id") in known_ids:
                    break
                candidates.append(b)
        else:
            candidates = tail
        matched = 0
        for lb, expected_h in zip(candidates, batch_hashes):
            if _content_hash(lb) != expected_h:
                break
            matched += 1
        return candidates[:matched]

    if known_ids is not None:
        candidates = [b for b in live if b.get("id") not in known_ids]
        matched = 0
        for lb, expected_h in zip(candidates, batch_hashes):
            if _content_hash(lb) != expected_h:
                break
            matched += 1
        return candidates[:matched]

    live_hashes = [_content_hash(b) for b in live]
    for k in range(min(len(batch_hashes), len(live_hashes)), 0, -1):
        if live_hashes[-k:] == batch_hashes[:k]:
            return live[-k:]
    return []


def _append_blocks_impl(
    page_id: str,
    blocks: list[dict],
    token: str,
    chunk_size: int = 100,
    after_id: str | None = None,
    known_ids: set[str] | None = None,
) -> list[dict]:
    """Append blocks in batches while reconciling ambiguous network errors instead of blindly replaying."""
    created: list[dict] = []
    cursor_after = after_id
    anchor_for_check = after_id
    seen_ids: set[str] | None = set(known_ids) if known_ids is not None else None

    for i in range(0, len(blocks), chunk_size):
        pending_batch = list(blocks[i : i + chunk_size])
        max_attempts = 4 if remaining_sync_seconds() is not None else 7
        attempt = 0
        while pending_batch:
            _ensure_sync_time()
            payload: dict = {"children": pending_batch}
            if cursor_after:
                payload["after"] = cursor_after
            try:
                with _network_retries(False):
                    res = notion_request("PATCH", f"blocks/{page_id}/children", token, payload)
                results = res.get("results") or []
                created.extend(results)
                if seen_ids is not None:
                    seen_ids.update(b["id"] for b in results if isinstance(b, dict) and b.get("id"))
                if results and results[-1].get("id"):
                    anchor_for_check = results[-1]["id"]
                    if cursor_after:
                        cursor_after = anchor_for_check
                break
            except (
                urllib.error.URLError,
                ConnectionResetError,
                ssl.SSLError,
                TimeoutError,
                OSError,
                http.client.HTTPException,
            ) as exc:
                remaining = remaining_sync_seconds()
                if remaining is not None and remaining <= 0:
                    raise
                live = get_all_blocks(page_id, token)
                landed = _match_landed_batch(
                    live,
                    pending_batch,
                    anchor_id=anchor_for_check,
                    known_ids=seen_ids,
                )
                if landed:
                    created.extend(landed)
                    if seen_ids is not None:
                        seen_ids.update(b["id"] for b in landed if isinstance(b, dict) and b.get("id"))
                    if landed[-1].get("id"):
                        anchor_for_check = landed[-1]["id"]
                        if cursor_after:
                            cursor_after = anchor_for_check
                    pending_batch = pending_batch[len(landed) :]
                    if not pending_batch:
                        break
                    attempt = 0
                    continue
                attempt += 1
                if attempt >= max_attempts:
                    raise
                wait = 1.5 * (2 ** (attempt - 1))
                remaining = _ensure_sync_time()
                if remaining is not None:
                    wait = min(wait, MAX_DEADLINE_RETRY_WAIT_S)
                    if wait >= remaining:
                        raise TimeoutError("Notion sync deadline exceeded") from exc
                else:
                    wait = min(wait, 60)
                if wait >= 1.0:
                    cb = _progress_callback.get()
                    if cb is not None:
                        cb("Temporary Notion error — retrying…")
                time.sleep(wait)
    return created


def append_blocks(
    page_id: str,
    blocks: list[dict],
    token: str,
    chunk_size: int = 100,
    after_id: str | None = None,
) -> list[dict]:
    """Append blocks to `page_id` in Notion API batches (up to 100 children per request)."""
    return _append_blocks_impl(
        page_id, blocks, token, chunk_size=chunk_size, after_id=after_id, known_ids=_append_known_ids.get()
    )


def _can_update_block_in_place(live_block: dict, new_block: dict) -> bool:
    btype = new_block.get("type")
    if btype not in _UPDATABLE_LEAF_TYPES or live_block.get("type") != btype or live_block.get("has_children"):
        return False
    body = new_block.get(btype)
    return isinstance(body, dict) and "children" not in body


def _cached_block_matches_live(live_block: dict, entry: dict | None) -> bool:
    if not entry:
        return False
    if live_block.get("archived") or live_block.get("in_trash"):
        return False
    cached_ts = entry.get("lastEditedTime")
    if cached_ts and live_block.get("last_edited_time") != cached_ts:
        return False
    cached_live_hash = entry.get("liveHash")
    if not cached_live_hash:
        return False
    return _live_block_fingerprint(live_block) == cached_live_hash


def _plan_incremental_block_sync(
    live_blocks: list[dict],
    new_blocks: list[dict],
    cached_entries: list[dict],
    *,
    dirty: bool = False,
) -> tuple[list[tuple[str, str, dict]], list[tuple[str, list[dict]]], list[str], list[tuple]] | None:
    """Build an ordered in-place/insert/delete plan from verified cached block entries, or None for full replace."""
    if dirty:
        return None
    cached_by_id = {e["id"]: e for e in cached_entries if isinstance(e, dict) and e.get("id") and e.get("hash")}
    old_hashes = [
        cached_by_id[b["id"]]["hash"] if _cached_block_matches_live(b, cached_by_id.get(b.get("id"))) else None
        for b in live_blocks
    ]
    new_hashes = [block_hash(b) for b in new_blocks]
    if old_hashes == new_hashes and len(live_blocks) == len(new_blocks):
        sources = [("existing", i, b["id"], h) for i, (b, h) in enumerate(zip(live_blocks, new_hashes))]
        return ([], [], [], sources)

    sm = difflib.SequenceMatcher(None, old_hashes, new_hashes, autojunk=False)
    in_place_updates: list[tuple[str, str, dict]] = []
    insertions: list[tuple[str, list[dict]]] = []
    to_delete: list[str] = []
    sources: list[tuple] = []
    anchor_id: str | None = None

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for i_off, j_off in zip(range(i1, i2), range(j1, j2)):
                bid = live_blocks[i_off]["id"]
                anchor_id = bid
                sources.append(("existing", i_off, bid, new_hashes[j_off]))
        elif tag == "delete":
            to_delete.extend(live_blocks[i]["id"] for i in range(i1, i2))
        elif tag == "replace":
            if anchor_id is None:
                pair_count = min(i2 - i1, j2 - j1)
                for k in range(pair_count):
                    lb = live_blocks[i1 + k]
                    nb = new_blocks[j1 + k]
                    if not _can_update_block_in_place(lb, nb):
                        return None
                    in_place_updates.append((lb["id"], nb["type"], nb[nb["type"]]))
                    anchor_id = lb["id"]
                    sources.append(("updated", lb["id"], new_hashes[j1 + k], nb))
                if j1 + pair_count < j2:
                    if anchor_id is None:
                        return None
                    grp_idx = len(insertions)
                    insertions.append((anchor_id, new_blocks[j1 + pair_count : j2]))
                    for off, j_off in enumerate(range(j1 + pair_count, j2)):
                        sources.append(("new", grp_idx, off, new_hashes[j_off], new_blocks[j_off]))
                if i1 + pair_count < i2:
                    to_delete.extend(live_blocks[i]["id"] for i in range(i1 + pair_count, i2))
            else:
                grp_idx = len(insertions)
                insertions.append((anchor_id, new_blocks[j1:j2]))
                for off, j_off in enumerate(range(j1, j2)):
                    sources.append(("new", grp_idx, off, new_hashes[j_off], new_blocks[j_off]))
                to_delete.extend(live_blocks[i]["id"] for i in range(i1, i2))
        elif tag == "insert":
            if anchor_id is None:
                return None
            grp_idx = len(insertions)
            insertions.append((anchor_id, new_blocks[j1:j2]))
            for off, j_off in enumerate(range(j1, j2)):
                sources.append(("new", grp_idx, off, new_hashes[j_off], new_blocks[j_off]))
    return (in_place_updates, insertions, to_delete, sources)


def _record_block_entries(state: dict | None, new_blocks: list[dict], created: list[dict]) -> None:
    if state is None or len(created) != len(new_blocks):
        return
    ids = [b.get("id") for b in created if isinstance(b, dict) and b.get("id")]
    if len(ids) == len(new_blocks):
        state["result_block_entries"] = [
            _make_block_entry(nb, cb, bid=bid) for bid, nb, cb in zip(ids, new_blocks, created)
        ]


def replace_page_content(page_id: str, new_blocks: list[dict], token: str, label: str = "") -> list[tuple[str, str]]:
    """Append new blocks first, then delete the old ones (using incremental diff when block hashes match).

    If appending fails, the old content is still there (plus a partial
    copy at the end), so nothing is lost. Delete failures are reported,
    not swallowed.
    """
    state = _page_sync_state.get()
    has_page_state = state is not None and state.get("page_id") == page_id
    mark_dirty = state.get("mark_dirty") if has_page_state and callable(state.get("mark_dirty")) else None
    eff_label = label or page_id

    if has_page_state and state.get("newly_created"):
        if new_blocks and mark_dirty is not None:
            mark_dirty()
        with _known_block_ids(set()):
            created = append_blocks(page_id, new_blocks, token) or []
        _record_block_entries(state, new_blocks, created)
        return []

    live_blocks = get_all_blocks(page_id, token)
    if has_page_state and isinstance(state.get("cached_block_entries"), list):
        plan = _plan_incremental_block_sync(
            live_blocks,
            new_blocks,
            state["cached_block_entries"],
            dirty=bool(state.get("dirty")),
        )
        if plan is not None:
            in_place_updates, insertions, to_delete, sources = plan
            if (in_place_updates or insertions or to_delete) and mark_dirty is not None:
                mark_dirty()
            updated_by_id: dict[str, dict] = {}
            for bid, btype, bbody in in_place_updates:
                _ensure_sync_time()
                updated_by_id[bid] = notion_request("PATCH", f"blocks/{bid}", token, {btype: bbody})
            known_ids = {b["id"] for b in live_blocks if isinstance(b, dict) and b.get("id")}
            inserted_blocks: dict[int, list[dict]] = {}
            for grp_idx, (after_id, chunk_blocks) in enumerate(insertions):
                with _known_block_ids(known_ids):
                    created = append_blocks(page_id, chunk_blocks, token, after_id=after_id) or []
                inserted_blocks[grp_idx] = created
                known_ids.update(b["id"] for b in created if isinstance(b, dict) and b.get("id"))
            failed = delete_blocks(to_delete, token, eff_label)
            if not failed:
                entries = []
                valid = True
                for src in sources:
                    kind = src[0]
                    if kind == "existing":
                        live_idx, bid, h = src[1], src[2], src[3]
                        entries.append(
                            _make_block_entry(new_blocks[len(entries)], live_blocks[live_idx], bid=bid, new_hash=h)
                        )
                    elif kind == "updated":
                        bid, h, nb = src[1], src[2], src[3]
                        entries.append(_make_block_entry(nb, updated_by_id.get(bid), bid=bid, new_hash=h))
                    else:
                        grp_idx, off, h, nb = src[1], src[2], src[3], src[4]
                        grp_list = inserted_blocks.get(grp_idx, [])
                        if off >= len(grp_list) or not grp_list[off].get("id"):
                            valid = False
                            break
                        entries.append(_make_block_entry(nb, grp_list[off], new_hash=h))
                if valid and len(entries) == len(new_blocks):
                    state["result_block_entries"] = entries
            return failed

    old_ids = [b["id"] for b in live_blocks]
    if (new_blocks or old_ids) and mark_dirty is not None:
        mark_dirty()
    with _known_block_ids(set(old_ids)):
        created = append_blocks(page_id, new_blocks, token) or []
    failed = delete_blocks(old_ids, token, eff_label)
    if not failed and has_page_state:
        _record_block_entries(state, new_blocks, created)
    return failed


def retry_page_cleanup(page_id: str, block_ids: list[str], token: str, label: str) -> list[tuple[str, str]]:
    """Retry only obsolete blocks that are still present, including after a lost delete response."""
    pending = set(block_ids)
    return delete_blocks([b["id"] for b in get_all_blocks(page_id, token) if b["id"] in pending], token, label)


def delete_blocks(block_ids: list[str], token: str, label: str) -> list[tuple[str, str]]:
    """Delete blocks concurrently (up to 5 workers) while propagating deadline and progress context."""
    if not block_ids:
        return []
    remaining = remaining_sync_seconds()
    if remaining is not None and remaining <= 0:
        failed = [(b_id, "Notion sync deadline exceeded") for b_id in block_ids]
    else:

        def _delete(b_id: str) -> tuple[str, str] | None:
            try:
                _ensure_sync_time()
                notion_request("DELETE", f"blocks/{b_id}", token)
                return None
            except Exception as exc:  # noqa: BLE001 - collect and report below
                return (b_id, str(exc)[:200])

        if len(block_ids) == 1:
            res = _delete(block_ids[0])
            failed = [res] if res is not None else []
        else:
            with ThreadPoolExecutor(max_workers=min(5, len(block_ids))) as pool:
                futures = [pool.submit(contextvars.copy_context().run, _delete, b_id) for b_id in block_ids]
                failed = [r for r in (fut.result() for fut in futures) if r is not None]
    if failed:
        print(
            f"  WARNING [{label}]: {len(failed)} old block(s) could not be deleted:",
            file=sys.stderr,
        )
        for b_id, err in failed[:5]:
            print(f"    - {b_id}: {err}", file=sys.stderr)
    return failed
