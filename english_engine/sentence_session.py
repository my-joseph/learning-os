"""One stdin/stdout request for Practice Studio Sentence Builder."""

from __future__ import annotations

import json
import secrets
import sys
import time
from datetime import date, timedelta
from typing import Any

from code_engine.sandbox import assert_safe_contained_path
from english_engine import sentence_builder as sb
from english_engine import sentence_progress as progress
from english_engine import vocab_bank
from english_engine import word_items as wi
from english_engine import word_stages as ws
from english_engine.word_session import SESSION_MINUTES, BridgeError, _locked, _token

MAX_REQUEST_BYTES = 4096
SESSION_MS = SESSION_MINUTES * 60_000
_CAPS = {
    "minutes": SESSION_MINUTES,
    "maxOrder": sb.MAX_S1_PER_SESSION,
    "maxWriting": sb.MAX_S2_PER_SESSION,
    "maxDue": ws.MAX_DUE_ITEMS_PER_SESSION,
    "minWords": sb.MIN_S2_WORDS,
    "maxWords": sb.MAX_S2_WORDS,
    "maxWritingChars": sb.MAX_WRITING_CHARS,
}


def _entries() -> dict[str, dict[str, str]]:
    try:
        path = assert_safe_contained_path(vocab_bank.bank_path(), ws.english_dir().parent)
        entries = json.loads(path.read_text(encoding="utf-8")).get("entries", [])
    except FileNotFoundError:
        return {}
    return {
        ws.opaque_word_id(entry["id"]): {key: entry.get(key) or "" for key in ("id", "word", "sentence", "useFor")}
        for entry in entries
        if entry.get("id") and entry.get("word")
    }


def _writing_id(entry: dict[str, str]) -> str:
    return ws.opaque_id("itemId", f"s2:{entry['id']}:{entry['word']}:{progress.sentence_id(entry['sentence'])}")


def _order_item(
    entry: dict[str, str],
    word_id: str,
    started: dict,
    state: dict,
    today: str,
) -> sb.ChunkItem | None:
    if word_id in started:
        return None
    item = sb.chunk_item(entry)
    if not item or state["choices"].get(item.sentence_id) == "skip":
        return None
    review = state["review"].get(item.item_id)
    if review and (not review["due"] or review["due"] > today):
        return None
    return item


def _order_token(item: sb.ChunkItem, session: dict) -> str:
    # Per-session secret keeps the client from reconstructing the order from its public ID or shuffle.
    return ws.opaque_id("itemId", f"{session['shuffleSeed']}:{item.original}:{item.order}")


def _next_card(state: dict, session: dict, entries: dict, started: dict, today: str) -> dict:
    active = session["active"]
    if active:
        wid = active["wordId"]
        entry = entries.get(wid)
        if entry and active["kind"] == "write" and _writing_id(entry) == active["itemId"]:
            return _writing_card(entry, active["itemId"], state["choices"])
        item = _order_item(entry, wid, started, state, today) if entry else None
        if item and _order_token(item, session) == active["itemId"]:
            if active["kind"] == "order" and state["choices"].get(item.sentence_id) == "confirm":
                return {"kind": "order", "itemId": active["itemId"], "chunks": item.shuffled(session["shuffleSeed"])}
            if active["kind"] == "confirm" and item.sentence_id not in state["choices"]:
                return {"kind": "confirm", "itemId": active["itemId"], "sentence": item.original}
        session["active"] = None

    can_order = (
        len(session["order"]) < sb.MAX_S1_PER_SESSION
        and session["wordDue"] + len(session["order"]) + len(session["write"]) < ws.MAX_DUE_ITEMS_PER_SESSION
    )
    if can_order:
        candidates = []
        for wid, entry in entries.items():
            item = _order_item(entry, wid, started, state, today)
            if item and item.item_id not in session["order"]:
                review = state["review"].get(item.item_id)
                candidates.append((review["due"] if review else today, review is None, wid, item))
        if candidates:
            _, _, wid, item = min(candidates)
            confirmed = state["choices"].get(item.sentence_id) == "confirm"
            token = _order_token(item, session)
            session["active"] = {"kind": "order" if confirmed else "confirm", "wordId": wid, "itemId": token}
            if confirmed:
                session["order"].append(item.item_id)
                if item.sentence_id not in state["seen"]:
                    state["seen"].append(item.sentence_id)
                return {"kind": "order", "itemId": token, "chunks": item.shuffled(session["shuffleSeed"])}
            return {"kind": "confirm", "itemId": token, "sentence": item.original}

    can_write = (
        len(session["write"]) < sb.MAX_S2_PER_SESSION
        and session["wordDue"] + len(session["order"]) + len(session["write"]) < ws.MAX_DUE_ITEMS_PER_SESSION
    )
    if can_write:
        # Prefer words seen in this round, then words already started, with opaque-id tie breaks.
        for wid in sorted(entries, key=lambda wid: (wid not in session["orderedWords"], wid not in started, wid)):
            entry = entries[wid]
            if not sb.english_script(entry["word"]) or len(entry["word"]) > wi.MAX_TEXT:
                continue
            iid = _writing_id(entry)
            if iid in session["write"]:
                continue
            session["write"].append(iid)
            session["active"] = {"kind": "write", "wordId": wid, "itemId": iid}
            return _writing_card(entry, iid, state["choices"])
    return {"kind": "done", "reason": "finished" if entries else "no_words"}


def _writing_card(entry: dict[str, str], item_id: str, choices: dict[str, str]) -> dict:
    scene = entry["useFor"].strip()
    if choices.get(progress.sentence_id(scene)) == "skip":
        scene = ""
    return {
        "kind": "write",
        "itemId": item_id,
        "word": entry["word"],
        "scene": scene if sb.english_script(scene) and wi.usable_use_for(scene, entry["word"]) else "",
    }


def _new_session(req: dict, now: int, today: str) -> dict:
    start = req.get("startedAt", now)
    word_due = req.get("wordDue", 0)
    if type(start) is not int or not 0 <= start <= now + 5_000:
        raise BridgeError("bad_request")
    if type(word_due) is not int or not 0 <= word_due <= ws.MAX_DUE_ITEMS_PER_SESSION:
        raise BridgeError("bad_request")
    return {
        "day": today,
        "expires": min(start, now) + SESSION_MS,
        "shuffleSeed": ws.opaque_id("session", secrets.token_hex(16)),
        "wordDue": word_due,
        "order": [],
        "orderedWords": [],
        "write": [],
        "active": None,
    }


def _check_card(req: dict, state: dict, sid: str, session: dict, entries: dict, started: dict, today: str) -> dict:
    cmd, iid = req["cmd"], req.get("itemId")
    active = session["active"]
    if not active or active["kind"] != cmd or iid != active["itemId"]:
        raise BridgeError("stale_item")
    wid = active["wordId"]
    entry = entries.get(wid)
    if not entry:
        raise BridgeError("stale_item")
    if cmd == "write":
        answer = req.get("text")
        if not isinstance(answer, str) or not answer.strip() or len(answer) > sb.MAX_WRITING_CHARS:
            raise BridgeError("bad_request")
        if _writing_id(entry) != iid:
            raise BridgeError("stale_item")
        reference = entry["sentence"]
        if state["choices"].get(progress.sentence_id(reference)) == "skip":
            reference = ""
        checks = sb.check_writing(answer, entry["word"], reference)
        state["writing"].append({"day": today, "session": sid, "itemId": iid, "checks": checks})
        return {"kind": "written", "checks": checks}
    item = _order_item(entry, wid, started, state, today)
    if not item or _order_token(item, session) != iid:
        raise BridgeError("stale_item")
    if cmd == "confirm":
        choice = req.get("choice")
        if choice not in ("confirm", "skip"):
            raise BridgeError("bad_request")
        if item.sentence_id in state["choices"]:
            raise BridgeError("stale_item")
        state["choices"][item.sentence_id] = choice
        return {"kind": "confirmed"}
    if state["choices"].get(item.sentence_id) != "confirm":
        raise BridgeError("stale_item")
    order = req.get("order")
    chunks = item.shuffled(session["shuffleSeed"])
    if (
        not isinstance(order, list)
        or any(type(index) is not int for index in order)
        or sorted(order) != list(range(len(chunks)))
    ):
        raise BridgeError("bad_request")
    matched = item.accepts(tuple(chunks[index] for index in order))
    misses = state["review"].get(item.item_id, {}).get("misses", 0) + int(not matched)
    next_day = None
    if not matched and misses <= len(sb.REVIEW_GAPS):
        next_day = (date.fromisoformat(today) + timedelta(days=sb.REVIEW_GAPS[misses - 1])).isoformat()
    state["review"][item.item_id] = {"due": next_day, "misses": misses}
    session["orderedWords"].append(wid)
    return {"kind": "ordered", "matched": matched, "sentence": item.original}


def dispatch(req: dict[str, Any], *, now: int | None = None) -> dict:
    cmd = req.get("cmd")
    if cmd == "plan":
        return {"caps": _CAPS}
    if cmd not in ("start", "next", "confirm", "order", "write"):
        raise BridgeError("bad_request")
    sid = ws.opaque_id("session", _token(req.get("session")))
    today = req.get("today", date.today().isoformat())
    ws._parse_date(today)
    now = time.time_ns() // 1_000_000 if now is None else now
    # Check the destination and its directory before opening the shared lock.
    progress.store_path()
    with _locked():
        state = progress.load()
        sessions = state["sessions"]
        if cmd == "start" and sid not in sessions:
            state["sessions"] = {key: value for key, value in sessions.items() if value["expires"] > now}
            state["sessions"][sid] = _new_session(req, now, today)
        session = state["sessions"].get(sid)
        if not session or session["day"] != today or session["expires"] <= now:
            return {"kind": "done", "reason": "time"}
        entries, started = _entries(), ws.load_store()["words"]
        if cmd in ("start", "next"):
            result = _next_card(state, session, entries, started, today)
        else:
            result = _check_card(req, state, sid, session, entries, started, today)
            session["active"] = None
        progress.save(state)
        return result


def main() -> int:
    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES:
            raise ValueError
        req = json.loads(raw)
        if not isinstance(req, dict):
            raise ValueError
        result = dispatch(req)
    except BridgeError as exc:
        result = {"error": exc.code}
    except ValueError:
        result = {"error": "bad_request"}
    except Exception:  # noqa: BLE001 - a traceback could contain private writing or bank data
        result = {"error": "internal"}
    print(json.dumps(result))
    return int("error" in result)


if __name__ == "__main__":
    raise SystemExit(main())
