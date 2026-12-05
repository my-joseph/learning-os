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
        except (urllib.error.URLError, ConnectionResetError, ssl.SSLError, TimeoutError, OSError):
            if last:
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


def append_blocks(
    page_id: str,
    blocks: list[dict],
    token: str,
    chunk_size: int = 100,
    after_id: str | None = None,
) -> list[dict]:
    """Append blocks to `page_id` in Notion API batches (up to 100 children per request)."""
    created: list[dict] = []
    cursor_after = after_id
    for i in range(0, len(blocks), chunk_size):
        _ensure_sync_time()
        payload: dict = {"children": blocks[i : i + chunk_size]}
        if cursor_after:
            payload["after"] = cursor_after
        res = notion_request("PATCH", f"blocks/{page_id}/children", token, payload)
        results = res.get("results") or []
        created.extend(results)
        if cursor_after and results:
            cursor_after = results[-1]["id"]
    return created


def _can_update_block_in_place(live_block: dict, new_block: dict) -> bool:
    btype = new_block.get("type")
    if btype not in _UPDATABLE_LEAF_TYPES or live_block.get("type") != btype or live_block.get("has_children"):
        return False
    body = new_block.get(btype)
    return isinstance(body, dict) and "children" not in body


def _plan_incremental_block_sync(
    live_blocks: list[dict],
    new_blocks: list[dict],
    cached_entries: list[dict],
) -> tuple[list[tuple[str, str, dict]], list[tuple[str, list[dict]]], list[str], list[tuple]] | None:
    """Build an ordered in-place/insert/delete plan from cached block hashes, or None to fall back to full replace."""
    cached_by_id = {e["id"]: e["hash"] for e in cached_entries if isinstance(e, dict) and e.get("id") and e.get("hash")}
    old_hashes = [cached_by_id.get(b.get("id")) for b in live_blocks]
    new_hashes = [block_hash(b) for b in new_blocks]
    if old_hashes == new_hashes and len(live_blocks) == len(new_blocks):
        sources = [("existing", b["id"], h) for b, h in zip(live_blocks, new_hashes)]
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
                sources.append(("existing", bid, new_hashes[j_off]))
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
                    sources.append(("existing", lb["id"], new_hashes[j1 + k]))
                if j1 + pair_count < j2:
                    if anchor_id is None:
                        return None
                    grp_idx = len(insertions)
                    insertions.append((anchor_id, new_blocks[j1 + pair_count : j2]))
                    for off, j_off in enumerate(range(j1 + pair_count, j2)):
                        sources.append(("new", grp_idx, off, new_hashes[j_off]))
                if i1 + pair_count < i2:
                    to_delete.extend(live_blocks[i]["id"] for i in range(i1 + pair_count, i2))
            else:
                grp_idx = len(insertions)
                insertions.append((anchor_id, new_blocks[j1:j2]))
                for off, j_off in enumerate(range(j1, j2)):
                    sources.append(("new", grp_idx, off, new_hashes[j_off]))
                to_delete.extend(live_blocks[i]["id"] for i in range(i1, i2))
        elif tag == "insert":
            if anchor_id is None:
                return None
            grp_idx = len(insertions)
            insertions.append((anchor_id, new_blocks[j1:j2]))
            for off, j_off in enumerate(range(j1, j2)):
                sources.append(("new", grp_idx, off, new_hashes[j_off]))
    return (in_place_updates, insertions, to_delete, sources)


def _record_block_entries(state: dict | None, new_blocks: list[dict], created: list[dict]) -> None:
    if state is None or len(created) != len(new_blocks):
        return
    ids = [b.get("id") for b in created if isinstance(b, dict) and b.get("id")]
    if len(ids) == len(new_blocks):
        state["result_block_entries"] = [{"id": bid, "hash": block_hash(nb)} for bid, nb in zip(ids, new_blocks)]


def replace_page_content(page_id: str, new_blocks: list[dict], token: str, label: str = "") -> list[tuple[str, str]]:
    """Append new blocks first, then delete the old ones (using incremental diff when block hashes match).

    If appending fails, the old content is still there (plus a partial
    copy at the end), so nothing is lost. Delete failures are reported,
    not swallowed.
    """
    state = _page_sync_state.get()
    eff_label = label or page_id

    if state is not None and state.get("page_id") == page_id and state.get("newly_created"):
        created = append_blocks(page_id, new_blocks, token) or []
        _record_block_entries(state, new_blocks, created)
        return []

    live_blocks = get_all_blocks(page_id, token)
    if state is not None and state.get("page_id") == page_id and isinstance(state.get("cached_block_entries"), list):
        plan = _plan_incremental_block_sync(live_blocks, new_blocks, state["cached_block_entries"])
        if plan is not None:
            in_place_updates, insertions, to_delete, sources = plan
            for bid, btype, bbody in in_place_updates:
                _ensure_sync_time()
                notion_request("PATCH", f"blocks/{bid}", token, {btype: bbody})
            inserted_ids: dict[int, list[str]] = {}
            for grp_idx, (after_id, chunk_blocks) in enumerate(insertions):
                created = append_blocks(page_id, chunk_blocks, token, after_id=after_id) or []
                inserted_ids[grp_idx] = [b["id"] for b in created if isinstance(b, dict) and b.get("id")]
            failed = delete_blocks(to_delete, token, eff_label)
            if not failed:
                entries = []
                valid = True
                for src in sources:
                    if src[0] == "existing":
                        entries.append({"id": src[1], "hash": src[2]})
                    else:
                        grp_idx, off, h = src[1], src[2], src[3]
                        grp_list = inserted_ids.get(grp_idx, [])
                        if off >= len(grp_list):
                            valid = False
                            break
                        entries.append({"id": grp_list[off], "hash": h})
                if valid and len(entries) == len(new_blocks):
                    state["result_block_entries"] = entries
            return failed

    old_ids = [b["id"] for b in live_blocks]
    created = append_blocks(page_id, new_blocks, token) or []
    failed = delete_blocks(old_ids, token, eff_label)
    if not failed and state is not None and state.get("page_id") == page_id:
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
