"""Personal English vocabulary bank.

Reads the learner's Notion "Vocabulary" database (read-only; never writes to Notion), normalises each entry and
stores a local snapshot at `<progress root>/_english/vocab.json` (gitignored learner data). Quizzes and lessons
read the snapshot through `load_bank` / `select`.

CLI (run from the repo root):
  python -m english_engine.vocab_bank sync [--dry-run]
  python -m english_engine.vocab_bank stats
  python -m english_engine.vocab_bank list [--pos verb] [--status Learning] [--flag duplicate] [--has-sentence]
                                           [--search text] [--sample N] [--seed N] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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
        if not entry["meaningTh"]:
            flags.append("no-meaning")
        if not entry["sentence"]:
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="english_engine.vocab_bank", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_sync = sub.add_parser("sync", help="read the Notion Vocabulary database and save the local snapshot")
    p_sync.add_argument("--dry-run", action="store_true", help="fetch and report, do not save")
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
    args = parser.parse_args(argv)

    if args.cmd == "sync":
        from notion_sync.client import load_env

        token = os.environ.get("NOTION_TOKEN") or load_env().get("NOTION_TOKEN", "")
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
            print(f"saved {save_bank(bank)}")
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
