"""Personal English vocabulary bank.

Sync reads the learner's Notion Vocabulary database into a local snapshot at
`<progress root>/_english/vocab.json` (gitignored learner data). Add creates a word in Notion and updates
that snapshot, keeping private scene fields on-device. Quizzes and lessons read it through `load_bank` / `select`.

CLI (run from the repo root):
  python -m english_engine.vocab_bank sync [--dry-run]
  python -m english_engine.vocab_bank add --stdin-json [--dry-run]
  python -m english_engine.vocab_bank stats
  python -m english_engine.vocab_bank list [--pos verb] [--status Learning] [--flag duplicate] [--has-sentence]
                                           [--search text] [--sample N] [--seed N] [--json]
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import random
import re
import sys
from collections import Counter
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from english_engine import word_items, word_stages
from notion_sync.client import MissingNotionToken, load_env, notion_request, require_token
from progress_store import pilot_mode

VOCAB_DB = os.environ.get("LEARNINGOS_VOCAB_DB", "df93818f-8ba0-8208-bb98-011d524a2958")
DICT_PATH = Path("/usr/share/dict/words")

POS_ALIASES = {
    "n": "noun",
    "noun": "noun",
    "v": "verb",
    "verb": "verb",
    "adj": "adjective",
    "adjective": "adjective",
    "adv": "adverb",
    "adverb": "adverb",
    "phr": "phrase",
    "phrase": "phrase",
    "phrasal verb": "phrase",
    "idiom": "phrase",
    "prep": "preposition",
    "preposition": "preposition",
    "conj": "conjunction",
    "conjunction": "conjunction",
    "pron": "pronoun",
    "pronoun": "pronoun",
}
# One or more trailing tags such as "(v.)", "(n./v.)", "(adj)".
_TAG_RE = re.compile(r"\s*\(([A-Za-z ./,&]+)\)\s*$")
_SUFFIXES = ("ies", "es", "s", "ed", "ing", "ly", "er", "est")


def _text(prop: dict | None) -> str:
    if not prop:
        return ""
    value = prop.get(prop.get("type", ""))
    if isinstance(value, list):
        return "".join(part.get("plain_text", "") for part in value).strip()
    return ""


def _select(prop: dict | None) -> str | None:
    value = (prop or {}).get((prop or {}).get("type", ""))
    return value.get("name") if isinstance(value, dict) else None


_SCENE_FIELDS = (("metIn", "Where I met it"), ("originalLine", "Original line"), ("useFor", "What I'd use it for"))


def _field_key(name: str) -> str:
    return " ".join(name.replace("\u2019", "'").replace("\u2018", "'").split()).lower()


def _find_prop(props: dict, name: str) -> dict | None:
    """Property by name, tolerant of curly apostrophes and spacing in the Notion column title."""
    if name in props:
        return props[name]
    wanted = _field_key(name)
    return next((v for k, v in props.items() if _field_key(k) == wanted), None)


# Never printed, listed, sampled or put in a model's context: the learner keeps these on this machine only.
PRIVATE_FIELDS = ("originalLine", "metIn")
_ADD_RICH_TEXT = (
    ("meaningTh", "Meaning"),
    ("sentence", "Sentence"),
    ("note", "Description"),
    *_SCENE_FIELDS,
)
_ADD_TEXT_LIMITS = {
    "word": 120,
    "meaningTh": 300,
    "useFor": 300,
    "metIn": 300,
    "sentence": 500,
    "originalLine": 500,
    "note": 500,
}
_ADD_POS = {"Noun", "Verb", "Adjective", "Adverb", "Phrase", "Preposition", "Conjunction"}
_ADD_STATUSES = {"New word", "Learning", "Pending review"}
_UNSAFE_TEXT = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]")


class VocabAddError(Exception):
    """A short error code that never carries learner text or credentials."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def validate_new_word(payload: dict) -> dict:
    allowed = _ADD_TEXT_LIMITS.keys() | {"pos", "source", "status", "allowDuplicate"}
    if not isinstance(payload, dict) or payload.keys() - allowed:
        raise VocabAddError("bad_request")

    validated = {}
    for key, limit in _ADD_TEXT_LIMITS.items():
        value = payload.get(key, "")
        if not isinstance(value, str) or _UNSAFE_TEXT.search(value) or len(value.strip()) > limit:
            raise VocabAddError("bad_request")
        validated[key] = value.strip()
    if not validated["word"]:
        raise VocabAddError("empty_word")

    pos = payload.get("pos", [])
    if not isinstance(pos, list):
        raise VocabAddError("invalid_pos")
    canonical = []
    for value in pos:
        if not isinstance(value, str):
            raise VocabAddError("invalid_pos")
        if _UNSAFE_TEXT.search(value):
            raise VocabAddError("bad_request")
        option = POS_ALIASES.get(value.strip().lower(), "").title()
        if option not in _ADD_POS:
            raise VocabAddError("invalid_pos")
        canonical.append(option)
    validated["pos"] = list(dict.fromkeys(canonical))

    source = payload.get("source", "")
    status = payload.get("status", "New word")
    if any(isinstance(value, str) and _UNSAFE_TEXT.search(value) for value in (source, status)):
        raise VocabAddError("bad_request")
    if not isinstance(source, str) or len(source.strip()) > 40 or "," in source:
        raise VocabAddError("invalid_source")
    if not isinstance(status, str) or status.strip() not in _ADD_STATUSES:
        raise VocabAddError("invalid_status")
    allow_duplicate = payload.get("allowDuplicate", False)
    if not isinstance(allow_duplicate, bool):
        raise VocabAddError("bad_request")
    return {**validated, "source": source.strip(), "status": status.strip(), "allowDuplicate": allow_duplicate}


def _notion_text(value: str) -> list[dict]:
    return [{"type": "text", "text": {"content": value}}]


def build_notion_properties(validated: dict) -> dict:
    """Map populated fields to the Vocabulary schema, including fields used only for local normalization."""
    props = {
        "Word": {"title": _notion_text(validated["word"])},
        "Process": {"status": {"name": validated["status"]}},
    }
    if validated["pos"]:
        props["Word Type"] = {"multi_select": [{"name": option} for option in validated["pos"]]}
    if validated["source"]:
        props["From"] = {"select": {"name": validated["source"]}}
    for key, name in _ADD_RICH_TEXT:
        if validated[key]:
            props[name] = {"rich_text": _notion_text(validated[key])}
    return props


def _local_page(props: dict, created: str) -> dict:
    """Adapt create properties to the shape returned by Notion for local validation and pilot mode."""
    properties = {}
    for name, prop in props.items():
        ((kind, value),) = prop.items()
        if kind in ("title", "rich_text"):
            value = [{"plain_text": block["text"]["content"]} for block in value]
        properties[name] = {"type": kind, kind: value}
    return {"created_time": created, "properties": properties}


def public_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """The entry without the private scene fields (use for any output or selection)."""
    return {k: v for k, v in entry.items() if k not in PRIVATE_FIELDS}


def split_pos(raw_word: str) -> tuple[str, list[str]]:
    """Return the word without trailing part-of-speech tags, plus the tags found ('Notice (v.)' -> 'Notice', ['verb'])."""
    word, found = raw_word.strip(), []
    while True:
        match = _TAG_RE.search(word)
        if not match:
            break
        parts = [p.strip(" .").lower() for p in re.split(r"[/,&]", match.group(1)) if p.strip(" .")]
        mapped = [POS_ALIASES[p] for p in parts if p in POS_ALIASES]
        if not mapped or len(mapped) != len(parts):
            break  # not a POS tag, e.g. "Bank (river)"; keep it in the word
        found = mapped + found
        word = word[: match.start()].strip()
    return word, found


def normalize_page(page: dict) -> dict[str, Any]:
    """One Notion page -> one bank entry (no flags yet)."""
    props = page.get("properties", {})
    title = next((_text(v) for v in props.values() if v.get("type") == "title"), "")
    word, tag_pos = split_pos(title)
    types = [t.get("name", "").lower() for t in (props.get("Word Type", {}).get("multi_select") or [])]
    pos: list[str] = []
    for item in tag_pos + [POS_ALIASES.get(t, t) for t in types if t]:
        if item not in pos:
            pos.append(item)
    if not pos and " " in word:
        pos = ["phrase"]
    status = props.get("Process", {}).get("status") or {}
    return {
        "id": page.get("id", ""),
        "word": word,
        "rawTitle": title,
        "pos": pos,
        "meaningTh": _text(props.get("Meaning")),
        "sentence": _text(props.get("Sentence")),
        "note": _text(props.get("Description")),
        **{key: _text(_find_prop(props, name)) for key, name in _SCENE_FIELDS},
        "source": _select(props.get("From")),
        "status": status.get("name"),
        "created": (props.get("Date") or {}).get("created_time") or page.get("created_time"),
        "flags": [],
    }


def _load_dictionary(path: Path = DICT_PATH) -> set[str]:
    try:
        return {line.strip().lower() for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()}
    except OSError:
        return set()


def _known(word: str, dictionary: set[str]) -> bool:
    w = word.lower()
    if w in dictionary:
        return True
    for suffix in _SUFFIXES:
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            stem = w[: -len(suffix)]
            if stem in dictionary or stem + "e" in dictionary or (suffix == "ies" and stem + "y" in dictionary):
                return True
            if len(stem) > 3 and stem[-1] == stem[-2] and stem[:-1] in dictionary:  # stopped -> stop
                return True
    return False


def _is_duplicate(entry: dict, same_word: list[dict]) -> bool:
    """Same spelling counts as a duplicate unless both entries name different parts of speech (Approach v. / n.)."""
    for other in same_word:
        if other is entry:
            continue
        if not entry["pos"] or not other["pos"] or set(entry["pos"]) & set(other["pos"]):
            return True
    return False


def known_words_path() -> Path:
    """Learner-confirmed spellings that the system dictionary lacks (one per line; gitignored learner data)."""
    return bank_path().parent / "known_words.txt"


def load_known_words(path: Path | None = None) -> set[str]:
    try:
        text = (path or known_words_path()).read_text(encoding="utf-8")
    except OSError:
        return set()
    return {w.strip().lower() for w in text.splitlines() if w.strip() and not w.startswith("#")}


def add_flags(entries: list[dict], dictionary: set[str] | None = None, known: set[str] | None = None) -> list[dict]:
    """Flag duplicates, possible misspellings (single words missing from the system dictionary) and gaps."""
    dictionary = _load_dictionary() if dictionary is None else dictionary
    known = set() if known is None else known
    groups: dict[str, list[dict]] = {}
    for entry in entries:
        groups.setdefault(entry["word"].lower(), []).append(entry)
    for entry in entries:
        flags = []
        if _is_duplicate(entry, groups[entry["word"].lower()]):
            flags.append("duplicate")
        single = re.fullmatch(r"[A-Za-z]+(?:-[A-Za-z]+)*", entry["word"])
        if (
            dictionary
            and single
            and entry["word"].lower() not in known
            and not all(_known(p, dictionary) for p in entry["word"].split("-"))
        ):
            flags.append("check-spelling")
        if not entry.get("meaningTh"):
            flags.append("no-meaning")
        if not entry.get("sentence"):
            flags.append("no-sentence")
        if not entry["pos"]:
            flags.append("no-pos")
        entry["flags"] = flags
    return entries


def bank_path(repo_root: str | None = None) -> Path:
    from progress_store import progress_root

    return Path(progress_root(repo_root)) / "_english" / "vocab.json"


def fetch_pages(token: str, db_id: str = VOCAB_DB) -> list[dict]:
    from notion_sync.id_map import query_all

    return [p for p in query_all(db_id, token) if not p.get("archived")]


def build_bank(pages: list[dict], dictionary: set[str] | None = None, known: set[str] | None = None) -> dict[str, Any]:
    entries = add_flags([normalize_page(p) for p in pages], dictionary, known)
    entries.sort(key=lambda e: (e["created"] or "", e["word"].lower()))
    return {
        "source": {"notionDatabase": VOCAB_DB, "readOnly": True},
        "syncedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(entries),
        "entries": entries,
    }


def save_bank(bank: dict, path: Path | None = None) -> Path:
    path = path or bank_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(bank, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def load_bank(path: Path | None = None) -> dict[str, Any]:
    """Load the snapshot. Snapshots written before the scene fields existed get them as empty strings."""
    bank = json.loads((path or bank_path()).read_text(encoding="utf-8"))
    for entry in bank.get("entries", []):
        for key, _name in _SCENE_FIELDS:
            entry.setdefault(key, "")
    return bank


@contextmanager
def _bank_lock(path: Path):
    # Share the lock with My words and serialize snapshot writers.
    path.parent.mkdir(parents=True, exist_ok=True)
    with (path.parent / ".word_stages.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _create_notion_word(token: str | None, db_id: str, props: dict) -> dict:
    try:
        if token is None:
            token = os.environ.get("NOTION_TOKEN") or load_env().get("NOTION_TOKEN", "")
        # POST creates a page. Retrying an ambiguous network failure could create a second page.
        page = notion_request(
            "POST",
            "pages",
            require_token(token),
            {"parent": {"database_id": db_id}, "properties": props},
            max_retries=1,
        )
    except MissingNotionToken:
        raise VocabAddError("missing_notion_token") from None
    except RuntimeError as exc:
        rejected = re.match(r"HTTP (400|401|403|404)\b", str(exc))
        raise VocabAddError("notion_rejected" if rejected else "notion_unavailable") from None
    except (OSError, ValueError):
        raise VocabAddError("notion_unavailable") from None
    try:
        entry = normalize_page(page)
        if not isinstance(entry["id"], str) or not entry["id"] or not entry["word"]:
            raise ValueError
    except (AttributeError, TypeError, ValueError):
        raise VocabAddError("notion_unavailable") from None
    return entry


def add_word(
    payload: dict, *, token: str | None = None, db_id: str = VOCAB_DB, path: Path | None = None, dry_run: bool = False
) -> dict:
    """Add a validated word and return only sync status, flags and an opaque ID."""
    validated = validate_new_word(payload)
    props = build_notion_properties(validated)
    target_path = path or bank_path()
    dry_run = dry_run or os.environ.get("NOTION_DRY_RUN") == "1"
    pilot = pilot_mode()
    with _bank_lock(target_path):
        try:
            bank = load_bank(target_path)
        except FileNotFoundError:
            bank = {"entries": []}
        except (ValueError, AttributeError, TypeError):
            raise VocabAddError("corrupt_bank") from None
        entries = bank.get("entries", [])
        if not isinstance(entries, list) or any(
            not isinstance(e.get("word"), str)
            or not isinstance(e.get("pos"), list)
            or any(not isinstance(pos, str) for pos in e["pos"])
            or not isinstance(e.get("created"), (str, type(None)))
            or not isinstance(e.get("useFor"), str)
            for e in entries
        ):
            raise VocabAddError("corrupt_bank")
        now_iso = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        entry = normalize_page(_local_page(props, now_iso))
        if not entry["word"]:
            raise VocabAddError("empty_word")
        same_word = [e for e in entries if e["word"].lower() == entry["word"].lower()]
        if not validated["allowDuplicate"] and _is_duplicate(entry, same_word):
            raise VocabAddError("duplicate_word")

        try:
            known = load_known_words(target_path.parent / "known_words.txt")
        except UnicodeError:
            raise VocabAddError("local_unavailable") from None
        if dry_run or pilot:
            key = f"{validated['word']}|{sorted(validated['pos'])}|{now_iso}"
            entry["id"] = "pilot-" + hashlib.sha256(key.encode()).hexdigest()[:24]
        else:
            notion_props = props.copy()
            for key, name in _SCENE_FIELDS:
                if key in PRIVATE_FIELDS:
                    notion_props.pop(name, None)
            entry = _create_notion_word(token, db_id, notion_props)
            entry.update({key: validated[key] for key in PRIVATE_FIELDS})

        add_flags([*entries, entry], known=known)
        playable = bool(
            word_items.build_items(entry, 2, pool=entries) or word_items.build_items(entry, 3, pool=entries)
        )
        summary = {"flags": entry["flags"], "playableInMyWords": playable}
        if dry_run:
            return {"ok": True, "dryRun": True, "notionSynced": False, "localSynced": False, **summary}

        entries.append(entry)
        entries.sort(key=lambda e: (e.get("created") or "", e["word"].lower()))
        bank.setdefault("source", {"notionDatabase": db_id})
        bank.update(entries=entries, syncedAt=now_iso, count=len(entries))
        try:
            save_bank(bank, target_path)
        except OSError:
            return {"ok": False, "error": "local_save_failed", "notionSynced": not pilot, "localSynced": False}
        return {
            "ok": True,
            **({"pilot": True} if pilot else {}),
            "wordId": word_stages.opaque_word_id(entry["id"]),
            "notionSynced": not pilot,
            "localSynced": True,
            "entryCount": len(entries),
            **summary,
        }


def _preserve_local_scenes(bank: dict, path: Path) -> None:
    try:
        previous = load_bank(path)
    except (FileNotFoundError, ValueError, AttributeError, TypeError):
        return
    by_id = {entry["id"]: entry for entry in previous.get("entries", []) if entry.get("id")}
    for entry in bank["entries"]:
        old = by_id.get(entry["id"], {})
        for key in PRIVATE_FIELDS:
            if not entry[key] and key in old:
                entry[key] = old[key]


def select(
    entries: list[dict],
    *,
    pos: str | None = None,
    status: str | None = None,
    flag: str | None = None,
    has_sentence: bool = False,
    search: str | None = None,
    sample: int | None = None,
    seed: int | None = None,
    include_private: bool = False,
) -> list[dict]:
    """Filter entries for a quiz or lesson. `sample` picks N at random (repeatable with `seed`).

    Entries come back without `originalLine` and `metIn` unless `include_private=True` (local code only)."""
    out = [
        e
        for e in entries
        if (not pos or POS_ALIASES.get(pos.lower(), pos.lower()) in e["pos"])
        and (not status or (e["status"] or "").lower() == status.lower())
        and (not flag or flag in e["flags"])
        and (not has_sentence or e["sentence"])
        and (not search or search.lower() in (e["word"] + " " + e["meaningTh"]).lower())
    ]
    if sample is not None and sample < len(out):
        out = random.Random(seed).sample(out, sample)
    return out if include_private else [public_entry(e) for e in out]


def stats(bank: dict) -> dict[str, Any]:
    entries = bank["entries"]
    return {
        "count": len(entries),
        "syncedAt": bank.get("syncedAt"),
        "status": Counter(e["status"] for e in entries).most_common(),
        "pos": Counter(p for e in entries for p in (e["pos"] or ["(none)"])).most_common(),
        "flags": Counter(f for e in entries for f in e["flags"]).most_common(),
        "duplicates": sorted({e["word"] for e in entries if "duplicate" in e["flags"]}),
        "checkSpelling": sorted(e["word"] for e in entries if "check-spelling" in e["flags"]),
    }


class _AddArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse would otherwise echo unrecognized arguments, which may contain learner text.
        raise VocabAddError("bad_request")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser_class = _AddArgumentParser if argv[:1] == ["add"] else argparse.ArgumentParser
    parser = parser_class(prog="english_engine.vocab_bank", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_sync = sub.add_parser("sync", help="read the Notion Vocabulary database and save the local snapshot")
    p_sync.add_argument("--dry-run", action="store_true", help="fetch and report, do not save")
    p_add = sub.add_parser("add", help="add a new word to Notion and sync the local snapshot", allow_abbrev=False)
    p_add.add_argument("--stdin-json", action="store_true", required=True, help="read one JSON payload from stdin")
    p_add.add_argument(
        "--dry-run", action="store_true", help="validate and check duplicates without writing to Notion or disk"
    )
    sub.add_parser("stats", help="summarise the local snapshot")
    p_list = sub.add_parser("list", help="filter entries for a quiz or lesson")
    p_list.add_argument("--pos")
    p_list.add_argument("--status")
    p_list.add_argument("--flag")
    p_list.add_argument("--has-sentence", action="store_true")
    p_list.add_argument("--search")
    p_list.add_argument("--sample", type=int)
    p_list.add_argument("--seed", type=int)
    p_list.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except VocabAddError as exc:
        print(json.dumps({"ok": False, "error": exc.code}))
        return 1

    if args.cmd == "add":
        try:
            payload = json.load(sys.stdin)
        except (OSError, ValueError, RecursionError):
            result = {"ok": False, "error": "bad_request"}
        else:
            try:
                result = add_word(payload, dry_run=args.dry_run)
            except VocabAddError as exc:
                result = {"ok": False, "error": exc.code}
            except OSError:
                result = {"ok": False, "error": "local_unavailable"}
        print(json.dumps(result))
        return 0 if result["ok"] else 1
    if args.cmd == "sync":
        token = os.environ.get("NOTION_TOKEN") or load_env().get("NOTION_TOKEN", "")
        path = bank_path()
        with nullcontext() if args.dry_run else _bank_lock(path):
            try:
                pages = fetch_pages(token)
            except RuntimeError as exc:
                if "accessible by this API bot" in str(exc) or "HTTP 404" in str(exc):
                    print(
                        "Cannot read the Vocabulary database: share it with the LearningOS integration in Notion "
                        "(open the database > ... > Connections > add the integration), then run sync again."
                    )
                    return 2
                raise
            bank = build_bank(pages, known=load_known_words())
            if not args.dry_run:
                _preserve_local_scenes(bank, path)
                print(f"saved {save_bank(bank, path)}")
        print(json.dumps(stats(bank), ensure_ascii=False, indent=2))
        return 0
    bank = load_bank()
    if args.cmd == "stats":
        print(json.dumps(stats(bank), ensure_ascii=False, indent=2))
        return 0
    rows = select(
        bank["entries"],
        pos=args.pos,
        status=args.status,
        flag=args.flag,
        has_sentence=args.has_sentence,
        search=args.search,
        sample=args.sample,
        seed=args.seed,
    )
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for e in rows:
            print(
                f"{e['word']}\t{'/'.join(e['pos']) or '-'}\t{e['meaningTh']}\t{e['sentence']}\t{','.join(e['flags'])}"
            )
        print(f"({len(rows)} entries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
