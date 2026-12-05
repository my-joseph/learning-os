# -*- coding: utf-8 -*-
"""Shared Notion REST client (stdlib only): .env loader, IPv4 patch, SSL context, retrying request.

Importing this module applies the process-wide IPv4-only and 15s default socket timeout settings.

Behaviour notes:
- TLS is always verified. If the macOS system bundle exists it is used,
  otherwise Python's default trust store.
- Only transient failures are retried: network errors, 409 (conflict),
  429 (rate limit, honours Retry-After) and 5xx. A 400/401/403/404 fails
  immediately with Notion's error body, instead of sleeping ~95s first.
- Block-children writes (`write_children`) are not blindly replayed after an
  ambiguous failure (lost response, reset, timeout, 5xx): the parent's children
  are re-read first and only the part that did not land is written. 409/429 and
  failures before the request was sent are retried as before.
- `replace_page_blocks` appends the new content BEFORE deleting the old,
  so a network failure midway never leaves a page empty.
"""

import contextvars
import json
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

NOTION_VERSION = "2022-06-28"
RETRYABLE_STATUS = {409, 429, 500, 502, 503, 504}
RETRY_REQUEST_MARGIN_S = 0.1
_sync_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar("notion_sync_deadline", default=None)
_progress_callback: contextvars.ContextVar[Callable[[str], None] | None] = contextvars.ContextVar(
    "notion_sync_progress", default=None
)


_reconcile_hook: contextvars.ContextVar[Callable[[], tuple[dict | None, dict | None]] | None] = contextvars.ContextVar(
    "notion_reconcile_hook", default=None
)


@contextmanager
def reconciling(hook: Callable[[], tuple[dict | None, dict | None]]):
    """Make the next `notion_request` call reconcile ambiguous failures through `hook` before replaying."""
    token = _reconcile_hook.set(hook)
    try:
        yield
    finally:
        _reconcile_hook.reset(token)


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


def _sent_nothing(exc: BaseException) -> bool:
    """True when a transport error proves the request never reached Notion (DNS, refused connection)."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    return isinstance(reason, (socket.gaierror, ConnectionRefusedError))


def notion_request(
    method: str,
    endpoint: str,
    token: str,
    payload: dict | None = None,
    max_retries: int = 7,
) -> dict:
    """Send one request with the retry policy above.

    A `reconcile` hook (set with `reconciling()`, so the call signature stays the same) is for
    non-idempotent writes. After an ambiguous failure (the request may have been
    committed: a lost response, reset, timeout or 5xx) and the usual backoff, it is called before
    anything is replayed. It returns `(result, None)` when the write already landed, or `(None, payload)`
    with the part still to write. If it raises, the error is surfaced and nothing is replayed.
    """
    require_token(token)
    reconcile = _reconcile_hook.get()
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
        rate_limited = False
        retry_margin = 0.0
        ambiguous = False
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            timeout = min(30.0, remaining) if remaining is not None else 30.0
            with urllib.request.urlopen(req, context=SSL_CTX, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            if e.code not in RETRYABLE_STATUS or last:
                raise RuntimeError(f"HTTP {e.code} on {method} {endpoint}: {body}") from e
            retry_after = e.headers.get("Retry-After") if e.headers else None
            try:
                wait = float(retry_after) if retry_after else 1.5 * (2**attempt)
                if retry_after:
                    retry_margin = RETRY_REQUEST_MARGIN_S
            except ValueError:
                wait = 1.5 * (2**attempt)
            if remaining is None:
                wait = min(wait, 60)
            rate_limited = e.code == 429
            ambiguous = e.code >= 500
        except (urllib.error.URLError, ConnectionResetError, ssl.SSLError, TimeoutError, OSError) as e:
            if last:
                raise
            wait = 1.5 * (2**attempt)
            ambiguous = not _sent_nothing(e)
        remaining = _ensure_sync_time()
        if remaining is not None and wait + retry_margin >= remaining:
            raise TimeoutError("Notion sync deadline exceeded")
        if wait >= 1.0:
            cb = _progress_callback.get()
            if cb is not None:
                retry_note = "Temporary Notion error — retrying…"
                if rate_limited:
                    retry_note = f"Rate-limited by Notion — retrying in {max(1, round(wait))}s…"
                cb(retry_note)
        time.sleep(wait)
        if ambiguous and reconcile is not None:
            _ensure_sync_time()
            hook_token = _reconcile_hook.set(None)  # the re-read must not reconcile itself
            try:
                done, replay = reconcile()
            finally:
                _reconcile_hook.reset(hook_token)
            if done is not None:
                return done
            if replay is not None:
                data = json.dumps(replay).encode("utf-8")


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


def _norm_id(block_id: str) -> str:
    return str(block_id).replace("-", "").lower()


def _rich_text(items: list | None) -> str:
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "equation" or "equation" in item:
            out.append("$" + str((item.get("equation") or {}).get("expression", "")) + "$")
        elif item.get("type") == "mention":
            out.append("@" + json.dumps(item.get("mention", {}), sort_keys=True))
        else:
            out.append(item.get("plain_text") or (item.get("text") or {}).get("content", ""))
    return "".join(out)


def block_fingerprint(block: dict) -> tuple:
    """Canonical content of a block, the same for a payload we send and the block Notion returns:
    type, text, equation/code/to-do facts, and whether it has children."""
    kind = block.get("type", "")
    body = block.get(kind) if isinstance(block.get(kind), dict) else {}
    return (
        kind,
        _rich_text(body.get("rich_text")),
        _rich_text(body.get("caption")),
        body.get("expression", ""),
        body.get("language", ""),
        bool(body.get("checked", False)),
        bool(body.get("children") or block.get("has_children")),
    )


def landed_blocks(current: list[dict], batch: list[dict], known_ids: set[str], after: str | None = None) -> list[dict]:
    """The leading part of `batch` that is already in `current` (the parent's children).

    Only blocks that were not there before the write count (`known_ids`), starting right after
    `after` (or anywhere, for an append at the end). They must match the batch's start in order.
    Raises RuntimeError when they do not, because then nothing can safely be replayed.
    """
    candidates = current
    if after:
        index = next((i for i, b in enumerate(current) if _norm_id(b.get("id", "")) == _norm_id(after)), None)
        if index is None:
            raise RuntimeError("ambiguous Notion write could not be reconciled: the insert anchor is gone")
        candidates = current[index + 1 :]
        stop = next((i for i, b in enumerate(candidates) if _norm_id(b.get("id", "")) in known_ids), len(candidates))
        candidates = candidates[:stop]
    new = [b for b in candidates if _norm_id(b.get("id", "")) not in known_ids]
    if len(new) > len(batch) or any(block_fingerprint(a) != block_fingerprint(b) for a, b in zip(new, batch)):
        raise RuntimeError("ambiguous Notion write could not be reconciled: unexpected blocks on the page")
    return new


def write_children(
    parent_id: str,
    children: list[dict],
    token: str,
    *,
    after: str | None = None,
    known_ids: Iterable[str] | None = None,
    request: Callable[..., dict] | None = None,
) -> dict:
    """PATCH one batch of children (append at the end, or after `after`) without duplicating it.

    After a lost response or 5xx the parent's children are re-read; blocks that landed are kept and only
    the missing suffix is written. `known_ids` are the ids that existed before the write (read once when
    not given). Returns `{"results": [...]}` for the whole batch, like a single successful request.
    """
    known = {
        _norm_id(i)
        for i in (known_ids if known_ids is not None else (b["id"] for b in get_all_blocks(parent_id, token)))
    }
    landed: list[dict] = []

    def reconcile() -> tuple[dict | None, dict | None]:
        current = get_all_blocks(parent_id, token)
        found = landed_blocks(current, children, known, after)
        if len(found) == len(children):
            landed.clear()
            return {"results": found}, None
        landed[:] = found
        rest: dict = {"children": children[len(found) :]}
        anchor = found[-1]["id"] if found else after
        if anchor:
            rest["after"] = anchor
        return None, rest

    payload: dict = {"children": children}
    if after:
        payload["after"] = after
    with reconciling(reconcile):
        res = (request or notion_request)("PATCH", f"blocks/{parent_id}/children", token, payload)
    if landed:
        res = {**res, "results": landed + list(res.get("results") or [])}
    return res


def append_blocks(
    page_id: str, blocks: list[dict], token: str, chunk_size: int = 100, known_ids: Iterable[str] | None = None
) -> None:
    """Append blocks to `page_id` in Notion API batches (up to 100 children per request).

    Each batch is reconciled before any replay (see `write_children`). `known_ids` are the block ids
    that were on the page before this call.
    """
    known = {
        _norm_id(i) for i in (known_ids if known_ids is not None else (b["id"] for b in get_all_blocks(page_id, token)))
    }
    for i in range(0, len(blocks), chunk_size):
        _ensure_sync_time()
        res = write_children(page_id, blocks[i : i + chunk_size], token, known_ids=known)
        known.update(_norm_id(b["id"]) for b in res.get("results") or [] if b.get("id"))


def replace_page_content(page_id: str, new_blocks: list[dict], token: str, label: str = "") -> list[tuple[str, str]]:
    """Append new blocks first, then delete the old ones.

    If appending fails, the old content is still there (plus a partial
    copy at the end), so nothing is lost. Delete failures are reported,
    not swallowed.
    """
    old_ids = [b["id"] for b in get_all_blocks(page_id, token)]
    append_blocks(page_id, new_blocks, token, known_ids=old_ids)
    return delete_blocks(old_ids, token, label or page_id)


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
