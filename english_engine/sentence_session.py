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
from english_engine.word_session import BridgeError, _locked

MAX_REQUEST_BYTES = 4096
_CAPS = {
    "minutes": progress.PRACTICE_MINUTES,
    "maxOrder": sb.MAX_S1_PER_DAY,
    "maxWriting": sb.MAX_S2_PER_DAY,
    "maxConfirm": sb.MAX_CONFIRM_PER_ROUND,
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
        if entry.get("id") and entry.get("word") and not vocab_bank.is_draft(entry)
    }


def _writing_id(entry: dict[str, str]) -> str:
    return ws.opaque_id("itemId", f"s2:{entry['id']}:{entry['word']}:{progress.sentence_id(entry['sentence'])}")


def _eligible_item(entry: dict, word_id: str, started: dict, state: dict, today: str) -> sb.ChunkItem | None:
    if word_id in started:
        return None
    item = sb.chunk_item(entry)
    if not item or progress.skipped(state["choices"].get(item.sentence_id)):
        return None
    review = state["review"].get(item.item_id)
    if review and (not review["due"] or review["due"] > today):
        return None
    return item


def _confirmed_before(state: dict, item: sb.ChunkItem, today: str) -> bool:
    choice = state["choices"].get(item.sentence_id)
    return isinstance(choice, dict) and choice["choice"] == "confirm" and choice["day"] < today


def _needs_confirmation(state: dict, item: sb.ChunkItem) -> bool:
    # Version 1 stored no date, so an old confirmation cannot establish an earlier round.
    return state["choices"].get(item.sentence_id) in (None, "confirm")


def _item_token(item: sb.ChunkItem, round_state: dict, kind: str) -> str:
    # The secret shuffle seed keeps public IDs from exposing the order.
    return ws.opaque_id("itemId", f"{round_state['shuffleSeed']}:{kind}:{item.original}:{item.order}")


def _active_card(state: dict, round_state: dict, entries: dict, started: dict, today: str) -> dict | None:
    active = round_state["active"]
    if not active:
        return None
    wid, iid, kind = active["wordId"], active["itemId"], active["kind"]
    entry = entries.get(wid)
    if not entry:
        return None
    if kind == "write" and _writing_id(entry) == iid:
        return _writing_card(entry, iid, state["choices"])
    item = _eligible_item(entry, wid, started, state, today)
    if not item or _item_token(item, round_state, kind) != iid:
        return None
    if kind == "order" and round_state["phase"] == "practice" and _confirmed_before(state, item, today):
        return {"kind": kind, "itemId": iid, "chunks": item.shuffled(round_state["shuffleSeed"])}
    if kind == "confirm" and round_state["phase"] == "confirm" and _needs_confirmation(state, item):
        return {"kind": kind, "itemId": iid, "sentence": item.original}
    return None


def _next_card(state: dict, day: dict, entries: dict, started: dict, today: str) -> dict:
    round_state = day["round"]
    active_card = _active_card(state, round_state, entries, started, today)
    if active_card:
        return active_card
    round_state["active"] = None

    if round_state["phase"] == "practice":
        if progress.remaining_due(day) > 0:
            if len(round_state["order"]) < sb.MAX_S1_PER_DAY:
                candidates = []
                for wid, entry in entries.items():
                    item = _eligible_item(entry, wid, started, state, today)
                    if item and _confirmed_before(state, item, today) and item.sentence_id not in round_state["order"]:
                        review = state["review"].get(item.item_id)
                        candidates.append((review["due"] if review else today, review is None, wid, item))
                if candidates:
                    _, _, wid, item = min(candidates)
                    round_state["order"].append(item.sentence_id)
                    if item.sentence_id not in state["seen"]:
                        state["seen"].append(item.sentence_id)
                    return _serve_item(state, round_state, entries, started, today, wid, "order", item)
            if len(round_state["write"]) < sb.MAX_S2_PER_DAY:
                # Prefer words seen in this round, then words already started, with opaque-id tie breaks.
                for wid in sorted(
                    entries, key=lambda wid: (wid not in round_state["orderedWords"], wid not in started, wid)
                ):
                    entry = entries[wid]
                    if not sb.english_script(entry["word"]) or len(entry["word"]) > wi.MAX_TEXT:
                        continue
                    iid = _writing_id(entry)
                    if iid not in round_state["write"]:
                        round_state["write"].append(iid)
                        round_state["active"] = {"kind": "write", "wordId": wid, "itemId": iid}
                        return _writing_card(entry, iid, state["choices"])
        round_state["phase"] = "confirm"

    if round_state["phase"] == "confirm" and len(round_state["confirm"]) < sb.MAX_CONFIRM_PER_ROUND:
        for wid, entry in sorted(entries.items()):
            item = _eligible_item(entry, wid, started, state, today)
            if item and _needs_confirmation(state, item) and item.sentence_id not in round_state["confirm"]:
                round_state["confirm"].append(item.sentence_id)
                return _serve_item(state, round_state, entries, started, today, wid, "confirm", item)

    round_state["phase"] = "done"
    return {"kind": "done", "reason": "finished" if entries else "no_words"}


def _serve_item(
    state: dict, round_state: dict, entries: dict, started: dict, today: str, wid: str, kind: str, item: sb.ChunkItem
) -> dict:
    round_state["active"] = {"kind": kind, "wordId": wid, "itemId": _item_token(item, round_state, kind)}
    return _active_card(state, round_state, entries, started, today)


def _writing_card(entry: dict[str, str], item_id: str, choices: dict) -> dict:
    scene = entry["useFor"].strip()
    if progress.skipped(choices.get(progress.sentence_id(scene))):
        scene = ""
    return {
        "kind": "write",
        "itemId": item_id,
        "word": entry["word"],
        "scene": scene if sb.english_script(scene) and wi.usable_use_for(scene, entry["word"]) else "",
    }


def _new_round() -> dict:
    return {
        "shuffleSeed": ws.opaque_id("session", secrets.token_hex(16)),
        "phase": "practice",
        "order": [],
        "orderedWords": [],
        "write": [],
        "confirm": [],
        "active": None,
    }


def _check_card(req: dict, state: dict, round_state: dict, entries: dict, started: dict, today: str) -> dict:
    cmd, iid = req["cmd"], req.get("itemId")
    active = round_state["active"]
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
        if progress.skipped(state["choices"].get(progress.sentence_id(reference))):
            reference = ""
        checks = sb.check_writing(answer, entry["word"], reference)
        state["writing"].append({"day": today, "itemId": iid, "checks": checks})
        return {"kind": "written", "checks": checks}
    item = _eligible_item(entry, wid, started, state, today)
    if not item or _item_token(item, round_state, cmd) != iid:
        raise BridgeError("stale_item")
    if cmd == "confirm":
        choice = req.get("choice")
        if choice not in ("confirm", "skip"):
            raise BridgeError("bad_request")
        if round_state["phase"] != "confirm" or not _needs_confirmation(state, item):
            raise BridgeError("stale_item")
        state["choices"][item.sentence_id] = {"choice": choice, "day": today}
        return {"kind": "confirmed"}
    if round_state["phase"] != "practice" or not _confirmed_before(state, item, today):
        raise BridgeError("stale_item")
    order = req.get("order")
    chunks = item.shuffled(round_state["shuffleSeed"])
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
    round_state["orderedWords"].append(wid)
    return {"kind": "ordered", "matched": matched, "sentence": item.original}


def dispatch(req: dict[str, Any], *, now: int | None = None) -> dict:
    cmd = req.get("cmd")
    if cmd == "plan":
        return {"caps": _CAPS}
    if cmd not in ("start", "next", "confirm", "order", "write"):
        raise BridgeError("bad_request")
    today = req.get("today", date.today().isoformat())
    ws._parse_date(today)
    # Check the destination and its directory before opening the shared lock.
    progress.store_path()
    with _locked():
        state = progress.load()
        clock = time.time_ns() // 1_000_000 if now is None else now
        day = progress.practice_day(state, today, clock, start=cmd == "start")
        if not day or day["expires"] <= clock:
            return {"kind": "done", "reason": "time"}
        if day["round"] is None:
            if cmd != "start":
                raise BridgeError("stale_item")
            day["round"] = _new_round()
        round_state = day["round"]
        entries, started = _entries(), ws.load_store()["words"]
        if cmd in ("start", "next"):
            result = _next_card(state, day, entries, started, today)
        else:
            result = _check_card(req, state, round_state, entries, started, today)
            round_state["active"] = None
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
