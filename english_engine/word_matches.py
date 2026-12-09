"""Word-match record: which bank words fit which archetype slots (English unified practice, step 2).

Local and gitignored: `progress/_english/word_matches.json`. NO model is called here and no network is used.
The record is keyed by the opaque word id (`word_stages.opaque_word_id`). It holds no word text, no sentence and no
free text: every field is an id, a hash, a closed enum, a model name or a date. Error messages never carry values.

Model-input rule (docs/english_unified_practice.md): the matcher and its reviewer may receive ONLY `word`, `pos` and
`meaning` (= snapshot `meaningTh`), and only for non-Draft words. `matcher_inputs` is the one place that builds that
payload. The input hash covers exactly those three normalised fields, so edits to any other field never trigger a
re-match.

Serving: only `accept` + `strong` pairs, at most `MAX_SERVED_MATCHES_PER_WORD` per word. `partial` pairs go to the
reviewer only. A Draft word, or a word missing from the snapshot, has no servable match.

CLI (counts only, no words printed):
    python -m english_engine.word_matches coverage
    python -m english_engine.word_matches delta --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import secrets
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from english_engine import archetype_vault, progress_files
from english_engine import word_stages as ws

STORE_VERSION = 1

# Proposed closed list of reasons a word fits a slot. No free text: add a code here (with a PR) to extend it.
REASON_CODES = ("pos-fits-slot", "meaning-class-fits", "collocation", "contrast-pair")
FITS = ("strong", "partial")
VERDICTS = ("accept", "reject", "pending")

# Most matches one word can serve. Bounds how many archetypes one word-led drill can draw from; the pairs kept are
# the first N by (archetypeKey, slot), so the choice is stable between runs.
MAX_SERVED_MATCHES_PER_WORD = 5

_SALT_NAME = "word_match_salt"
_HASH = re.compile(r"^[0-9a-f]{64}$")
_ARCHETYPE_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_SLOT = re.compile(r"^\[[A-Za-z0-9_-]{1,32}\]$")
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,95}$")
_PROMPT_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
_REQUEST_KEY = re.compile(r"^r[0-9]+$")
_ISO_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_PROVIDER_PREFIXES = ("anthropic", "openai", "google", "vertex", "bedrock", "azure", "openrouter")
_VENDOR_PREFIX = re.compile(r"^(?:anthropic|openai|google|meta|mistral|amazon|cohere)\.")
_VERSION_SUFFIX = re.compile(r"-v[0-9]+(?::[0-9]+)?$")
_AT_DATE = re.compile(r"@[0-9][0-9-]*$")
_DATE_SUFFIX = re.compile(r"-(?:[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2})$")
# Payload limits: the vocab_bank entry limits, doubled because normalising (casefold) can lengthen text.
_MAX_WORD, _MAX_MEANING, _MAX_POS_ITEMS, _MAX_POS_LEN = 240, 600, 8, 40

PAIR_KEYS = frozenset(
    {
        "archetypeKey", "slot", "reasonCode", "fit", "model", "promptVersion", "matchedAt",
        "inputHash", "archetypeHash", "review",
    }
)  # fmt: skip
REVIEW_KEYS = frozenset({"verdict", "reviewerModel", "reviewedAt"})
CHECKED_KEYS = frozenset({"archetypeKey", "inputHash", "archetypeHash"})
WORD_KEYS = frozenset({"pairs", "checked"})
STORE_KEYS = frozenset({"version", "words"})

_CORRUPT = "word match store is corrupt or not the current shape; it was not changed. Fix or remove it by hand"


# --- Paths and store ------------------------------------------------------------------------------------------------
def store_path() -> Path:
    return ws.english_dir() / "word_matches.json"


def _assert_in_english_dir(path: Path) -> Path:
    base = ws.english_dir()
    resolved = progress_files.contained_file(path)
    if not resolved.is_relative_to(base):
        raise ValueError(f"word match records may only be saved under {base}")
    return resolved


def new_store() -> dict[str, Any]:
    return {"version": STORE_VERSION, "words": {}}


def load_store(path: Path | None = None) -> dict[str, Any]:
    """No file: an empty store. A corrupt or old-shape file raises ValueError and is never overwritten."""
    path = _assert_in_english_dir(path or store_path())
    if not path.exists():
        return new_store()
    try:
        store = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError(_CORRUPT) from None
    try:
        validate_store(store)
    except ValueError:
        raise ValueError(_CORRUPT) from None
    return store


def save_store(store: dict[str, Any], path: Path | None = None) -> Path:
    """Validate every record, then write atomically under the English lock. Refuses paths outside `_english/`."""
    path = _assert_in_english_dir(path or store_path())
    validate_store(store)
    with progress_files.locked():
        progress_files.atomic_write(path, json.dumps(store, indent=2, sort_keys=True) + "\n")
    return path


def update_store(mutator, path: Path | None = None) -> dict[str, Any]:
    """Locked read-modify-write. A corrupt store raises before anything is written."""
    path = _assert_in_english_dir(path or store_path())
    with progress_files.locked():
        store = load_store(path)
        mutator(store)
        validate_store(store)
        progress_files.atomic_write(path, json.dumps(store, indent=2, sort_keys=True) + "\n")
    return store


# --- Validation (validate_attempt style: exact keys, closed enums, no values in messages) ------------------------------
def _iso_date(value: Any, name: str) -> None:
    """Fixed-message date check: `date.fromisoformat` would put the input into its error."""
    if not (isinstance(value, str) and _ISO_DATE.match(value)):
        raise ValueError(f"{name} must be an ISO date")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} must be an ISO date") from None


def model_family(name: str) -> str:
    """Model name reduced to its base name, so that a reviewer must be a different model: casefolded, without a
    known provider prefix (`anthropic:`, `openrouter:anthropic/`), a vendor prefix (`anthropic.`), a `@date` or
    `-YYYYMMDD` suffix, `-latest` or a Bedrock `-v1:0` suffix. An unknown prefix such as `llama3:8b` stays part of
    the name."""
    text = name.strip().casefold()
    prefix, sep, rest = text.partition(":")
    if sep and prefix in _PROVIDER_PREFIXES:
        text = rest
    text = text.rsplit("/", 1)[-1]
    text = _VENDOR_PREFIX.sub("", text)
    text = _VERSION_SUFFIX.sub("", text)
    text = _AT_DATE.sub("", text)
    text = text.removesuffix("-latest")
    return _DATE_SUFFIX.sub("", text)


def _is_hash(value: Any) -> bool:
    return isinstance(value, str) and bool(_HASH.match(value))


def validate_pair(rec: dict[str, Any]) -> None:
    """Raise ValueError unless `rec` is exactly the allowed shape. Messages name fields, never values."""
    if not isinstance(rec, dict):
        raise ValueError("pair must be an object")
    extra = set(rec) - PAIR_KEYS
    if extra:
        raise ValueError(f"{len(extra)} unexpected pair key(s)")
    missing = PAIR_KEYS - set(rec)
    if missing:
        raise ValueError(f"missing pair keys: {sorted(missing)}")
    checks = (
        ("archetypeKey", _ARCHETYPE_KEY), ("slot", _SLOT), ("model", _MODEL), ("promptVersion", _PROMPT_VERSION),
    )  # fmt: skip
    for key, pattern in checks:
        if not (isinstance(rec[key], str) and pattern.match(rec[key])):
            raise ValueError(f"{key} has the wrong format")
    if rec["reasonCode"] not in REASON_CODES:
        raise ValueError("reasonCode must be one of the closed reason codes")
    if rec["fit"] not in FITS:
        raise ValueError("fit must be strong or partial")
    for key in ("inputHash", "archetypeHash"):
        if not _is_hash(rec[key]):
            raise ValueError(f"{key} must be a 64-char hex hash")
    _iso_date(rec["matchedAt"], "matchedAt")
    _validate_review(rec["review"], rec["model"])


def _validate_review(review: Any, matcher_model: str) -> None:
    if not isinstance(review, dict):
        raise ValueError("review must be an object")
    extra = set(review) - REVIEW_KEYS
    if extra:
        raise ValueError(f"{len(extra)} unexpected review key(s)")
    missing = REVIEW_KEYS - set(review)
    if missing:
        raise ValueError(f"missing review keys: {sorted(missing)}")
    verdict = review["verdict"]
    if verdict not in VERDICTS:
        raise ValueError("verdict must be accept, reject or pending")
    if verdict == "pending":
        if review["reviewerModel"] is not None or review["reviewedAt"] is not None:
            raise ValueError("a pending review has no reviewer model or date")
        return
    reviewer = review["reviewerModel"]
    if not (isinstance(reviewer, str) and _MODEL.match(reviewer)):
        raise ValueError("reviewerModel has the wrong format")
    if model_family(reviewer) == model_family(matcher_model):
        raise ValueError("the reviewer model must differ from the matcher model")
    _iso_date(review["reviewedAt"], "reviewedAt")


def _validate_checked(mark: Any) -> None:
    if not isinstance(mark, dict) or set(mark) != CHECKED_KEYS:
        raise ValueError("checked mark must have exactly archetypeKey, inputHash and archetypeHash")
    if not (isinstance(mark["archetypeKey"], str) and _ARCHETYPE_KEY.match(mark["archetypeKey"])):
        raise ValueError("archetypeKey has the wrong format")
    for key in ("inputHash", "archetypeHash"):
        if not _is_hash(mark[key]):
            raise ValueError(f"{key} must be a 64-char hex hash")


def validate_store(store: Any) -> None:
    if not isinstance(store, dict) or set(store) != STORE_KEYS:
        raise ValueError("store must have exactly version and words")
    if store["version"] != STORE_VERSION:
        raise ValueError("unsupported store version")
    if not isinstance(store["words"], dict):
        raise ValueError("words must be an object")
    for word_id, word in store["words"].items():
        if not (isinstance(word_id, str) and ws.ID_PATTERNS["wordId"].match(word_id)):
            raise ValueError("word key must be a typed opaque id such as w_<16 hex>")
        if not isinstance(word, dict) or set(word) != WORD_KEYS:
            raise ValueError("word record must have exactly pairs and checked")
        if not isinstance(word["pairs"], list) or not isinstance(word["checked"], list):
            raise ValueError("pairs and checked must be lists")
        seen: set[tuple[str, str, str, str]] = set()
        for pair in word["pairs"]:
            validate_pair(pair)
            ident = (pair["archetypeKey"], pair["slot"], pair["inputHash"], pair["archetypeHash"])
            if ident in seen:
                raise ValueError("duplicate pair for the same hashes")
            seen.add(ident)
        for mark in word["checked"]:
            _validate_checked(mark)


# --- Hashing and the model-input builder ----------------------------------------------------------------------------
def _norm(text: Any) -> str:
    return " ".join(unicodedata.normalize("NFC", str(text or "")).casefold().split())


def _norm_pos(pos: Any) -> list[str]:
    items = pos if isinstance(pos, (list, tuple)) else [pos]
    return sorted({n for n in (_norm(p) for p in items) if n})


def model_fields(entry: dict[str, Any]) -> dict[str, Any]:
    """The ONLY fields a model may see for one word, normalised: word, pos, meaning (= meaningTh)."""
    return {
        "word": _norm(entry.get("word")),
        "pos": _norm_pos(entry.get("pos")),
        "meaning": _norm(entry.get("meaningTh")),
    }


def get_salt() -> bytes:
    """Local secret salt for input hashes. Created on first use under `progress/_english/`; gitignored."""
    path = _assert_in_english_dir(ws.english_dir() / _SALT_NAME)
    with progress_files.locked():
        if not path.exists():
            progress_files.atomic_write(path, secrets.token_hex(32) + "\n")
        text = path.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", text):
        raise ValueError("word match salt file is not valid; it was not changed")
    return bytes.fromhex(text)


def input_hash(entry: dict[str, Any], salt: bytes) -> str:
    """Keyed hash over exactly the model-input fields. Unrelated field edits do not change it."""
    blob = json.dumps(model_fields(entry), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hmac.new(salt, blob.encode("utf-8"), hashlib.sha256).hexdigest()


def archetype_hash(archetype: dict[str, Any]) -> str:
    """Content hash of one archetype object, so a change re-matches only that archetype."""
    blob = json.dumps(archetype, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _entries(snapshot: Any) -> list[dict[str, Any]]:
    entries = snapshot.get("entries", []) if isinstance(snapshot, dict) else snapshot
    return [e for e in entries if isinstance(e, dict)]


def _eligible(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Non-Draft words with a word and a meaning, in a stable order."""
    from english_engine import vocab_bank

    out = []
    for entry in sorted(entries, key=lambda e: str(e.get("id", ""))):
        if vocab_bank.is_draft(entry) or not entry.get("id"):
            continue
        fields = model_fields(entry)
        if fields["word"] and fields["meaning"]:
            out.append(entry)
    return out


@dataclass(frozen=True)
class MatcherRequest:
    """`payload` is all that may leave the machine: request key -> {word, pos, meaning}. `request_ids` maps a request
    key (an ordinal such as r0) to the opaque word id. It stays local and is never part of the payload."""

    payload: dict[str, dict[str, Any]]
    request_ids: dict[str, str] = field(repr=False)


def matcher_inputs(snapshot: Any) -> MatcherRequest:
    """Pure, no network. Draft words are dropped before anything is built; only word, pos, meaning are copied."""
    payload: dict[str, dict[str, Any]] = {}
    request_ids: dict[str, str] = {}
    for index, entry in enumerate(_eligible(_entries(snapshot))):
        key = f"r{index}"
        payload[key] = model_fields(entry)
        request_ids[key] = ws.opaque_word_id(entry["id"])
    return MatcherRequest(payload=payload, request_ids=request_ids)


def validate_payload(payload: Any) -> None:
    """Guard for the step-3 caller: refuse any payload that is not exactly {rN: {word, pos, meaning}} with
    plain strings (word, meaning) and a short list of strings (pos). Messages never carry values."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    for key, item in payload.items():
        if not (isinstance(key, str) and _REQUEST_KEY.match(key)):
            raise ValueError("payload keys must be request ordinals")
        if not isinstance(item, dict) or set(item) != {"word", "pos", "meaning"}:
            raise ValueError("payload items must have exactly word, pos and meaning")
        for name, limit in (("word", _MAX_WORD), ("meaning", _MAX_MEANING)):
            if not isinstance(item[name], str) or not item[name].strip() or len(item[name]) > limit:
                raise ValueError(f"payload {name} must be a non-empty string within the limit")
        pos = item["pos"]
        if not isinstance(pos, list) or len(pos) > _MAX_POS_ITEMS:
            raise ValueError("payload pos must be a short list of strings")
        if not all(isinstance(p, str) and 0 < len(p) <= _MAX_POS_LEN for p in pos):
            raise ValueError("payload pos must be a short list of strings")


# --- Context: current hashes for the snapshot and the vault ---------------------------------------------------------
@dataclass(frozen=True)
class Context:
    words: dict[str, str]  # opaque word id -> current input hash (non-Draft words only)
    archetypes: dict[str, str]  # active archetype key -> current content hash
    slots: dict[str, frozenset[str]]  # active archetype key -> its vocab slots


def build_context(snapshot: Any, archetypes: list[dict[str, Any]], salt: bytes) -> Context:
    words = {ws.opaque_word_id(e["id"]): input_hash(e, salt) for e in _eligible(_entries(snapshot))}
    active = [a for a in archetypes if archetype_vault.is_reviewed(a)]  # reviewed only: no draft reaches the matcher
    return Context(
        words=words,
        archetypes={a["archetypeKey"]: archetype_hash(a) for a in active},
        slots={a["archetypeKey"]: frozenset(s["slot"] for s in a.get("vocabSlots", [])) for a in active},
    )


def load_archetypes() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path in sorted(archetype_vault.VAULT_DIR.glob("*.json")):
        out.extend(json.loads(path.read_text(encoding="utf-8")).get("archetypes", []))
    return out


# --- Delta, proposing and reviewing ---------------------------------------------------------------------------------
def _word(store: dict[str, Any], word_id: str) -> dict[str, Any]:
    return store["words"].setdefault(word_id, {"pairs": [], "checked": []})


def _is_current(pair: dict[str, Any], word_id: str, ctx: Context) -> bool:
    return (
        ctx.words.get(word_id) == pair["inputHash"]
        and ctx.archetypes.get(pair["archetypeKey"]) == pair["archetypeHash"]
    )


def delta(store: dict[str, Any], ctx: Context) -> list[tuple[str, str]]:
    """Word x archetype pairs that need a (re)match: no record, rejection or 'checked' mark at the current hashes."""
    need: list[tuple[str, str]] = []
    for word_id, in_hash in sorted(ctx.words.items()):
        record = store["words"].get(word_id, {"pairs": [], "checked": []})
        for key, a_hash in sorted(ctx.archetypes.items()):
            done = any(
                p["archetypeKey"] == key and p["inputHash"] == in_hash and p["archetypeHash"] == a_hash
                for p in record["pairs"]
            ) or any(
                m["archetypeKey"] == key and m["inputHash"] == in_hash and m["archetypeHash"] == a_hash
                for m in record["checked"]
            )
            if not done:
                need.append((word_id, key))
    return need


def _prune_superseded(record: dict[str, Any], word_id: str, archetype_key: str, ctx: Context) -> None:
    """Once the current hashes hold a verdict for an archetype, its older non-rejected pairs are gone
    (rejections stay: they are the memory that stops a re-proposal)."""
    record["pairs"] = [
        p
        for p in record["pairs"]
        if p["archetypeKey"] != archetype_key or p["review"]["verdict"] == "reject" or _is_current(p, word_id, ctx)
    ]


def mark_checked(store: dict[str, Any], word_id: str, archetype_key: str, ctx: Context) -> None:
    """The matcher looked at this word x archetype and found no pair: remember it so it is not asked again."""
    if word_id not in ctx.words or archetype_key not in ctx.archetypes:
        raise ValueError("word or archetype is not in the current snapshot")
    mark = {
        "archetypeKey": archetype_key,
        "inputHash": ctx.words[word_id],
        "archetypeHash": ctx.archetypes[archetype_key],
    }
    record = _word(store, word_id)
    record["checked"] = [m for m in record["checked"] if m["archetypeKey"] != archetype_key]
    record["checked"].append(mark)
    _prune_superseded(record, word_id, archetype_key, ctx)


def propose(
    store: dict[str, Any], word_id: str, archetype_key: str, slot: str, reason_code: str, fit: str,
    model: str, prompt_version: str, matched_at: str, ctx: Context,
) -> dict[str, Any]:  # fmt: skip
    """Add a pending pair at the current hashes. Refuses a pair rejected before at the same hashes. The old record
    (if any) stays servable until the new verdict lands."""
    if word_id not in ctx.words:
        raise ValueError("word is not in the current snapshot (or is a Draft)")
    if archetype_key not in ctx.archetypes:
        raise ValueError("archetype is not active")
    if slot not in ctx.slots[archetype_key]:
        raise ValueError("slot is not in the archetype")
    pair = {
        "archetypeKey": archetype_key, "slot": slot, "reasonCode": reason_code, "fit": fit, "model": model,
        "promptVersion": prompt_version, "matchedAt": matched_at, "inputHash": ctx.words[word_id],
        "archetypeHash": ctx.archetypes[archetype_key],
        "review": {"verdict": "pending", "reviewerModel": None, "reviewedAt": None},
    }  # fmt: skip
    validate_pair(pair)
    ident = (archetype_key, slot, pair["inputHash"], pair["archetypeHash"])
    for old in _word(store, word_id)["pairs"]:
        if (old["archetypeKey"], old["slot"], old["inputHash"], old["archetypeHash"]) == ident:
            if old["review"]["verdict"] == "reject":
                raise ValueError("this pair was rejected for the same inputs and is not proposed again")
            raise ValueError("this pair already exists for the same inputs")
    store["words"][word_id]["pairs"].append(pair)
    return pair


def review(
    store: dict[str, Any], word_id: str, archetype_key: str, slot: str, verdict: str, reviewer_model: str,
    reviewed_at: str, ctx: Context,
) -> None:  # fmt: skip
    """Record the verdict on the pending pair at the current hashes, then drop the archetype's older records it
    supersedes (rejections are kept per input hash, archetype hash and slot: they stop a re-proposal)."""
    if verdict not in ("accept", "reject"):
        raise ValueError("verdict must be accept or reject")
    record = store["words"].get(word_id)
    target = None
    for pair in (record or {"pairs": []})["pairs"]:
        if (
            pair["archetypeKey"] == archetype_key
            and pair["slot"] == slot
            and _is_current(pair, word_id, ctx)
            and pair["review"]["verdict"] == "pending"
        ):
            target = pair
    if target is None:
        raise ValueError("no pending pair at the current hashes")
    candidate = {"verdict": verdict, "reviewerModel": reviewer_model, "reviewedAt": reviewed_at}
    _validate_review(candidate, target["model"])
    target["review"] = candidate
    _prune_superseded(record, word_id, archetype_key, ctx)


# --- Serving --------------------------------------------------------------------------------------------------------
def servable(word_id: str, store: dict[str, Any], ctx: Context) -> list[dict[str, str]]:
    """Accepted strong pairs only, at most MAX_SERVED_MATCHES_PER_WORD. No Draft or missing word serves anything.
    Per archetype: once the current hashes hold a verdict (a checked mark, or any decided pair on any slot), only
    current records serve. Before that, the newest decided older record per slot keeps serving."""
    if word_id not in ctx.words:
        return []
    record = store["words"].get(word_id, {"pairs": [], "checked": []})
    by_archetype: dict[str, list[dict[str, Any]]] = {}
    for pair in record["pairs"]:
        known = pair["archetypeKey"] in ctx.archetypes and pair["slot"] in ctx.slots[pair["archetypeKey"]]
        if known and pair["review"]["verdict"] != "pending":
            by_archetype.setdefault(pair["archetypeKey"], []).append(pair)
    served: list[dict[str, str]] = []
    for key, decided in sorted(by_archetype.items()):
        current = [p for p in decided if _is_current(p, word_id, ctx)]
        marked = any(
            m["archetypeKey"] == key
            and m["inputHash"] == ctx.words[word_id]
            and m["archetypeHash"] == ctx.archetypes[key]
            for m in record["checked"]
        )
        pool = current if (current or marked) else decided
        slots: dict[str, dict[str, Any]] = {}
        for pair in pool:
            best = slots.get(pair["slot"])
            if best is None or (pair["review"]["reviewedAt"], pair["matchedAt"]) > (
                best["review"]["reviewedAt"],
                best["matchedAt"],
            ):
                slots[pair["slot"]] = pair
        for slot, winner in sorted(slots.items()):
            if winner["review"]["verdict"] == "accept" and winner["fit"] == "strong":
                served.append({"archetypeKey": key, "slot": slot, "reasonCode": winner["reasonCode"]})
    return served[:MAX_SERVED_MATCHES_PER_WORD]


# --- Coverage report (counts only) ----------------------------------------------------------------------------------
def coverage(store: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Counts only; no word, id or text. Pending, rejected and stale count stored pairs (a pair can be both
    stale and rejected). Words with 0 servable matches count the non-Draft words in the snapshot."""
    per_archetype = {key: 0 for key in sorted(ctx.archetypes)}
    zero = 0
    for word_id in ctx.words:
        matches = servable(word_id, store, ctx)
        zero += 0 if matches else 1
        for m in matches:
            per_archetype[m["archetypeKey"]] += 1
    pending = rejected = stale = 0
    for word_id, record in store["words"].items():
        for pair in record["pairs"]:
            verdict = pair["review"]["verdict"]
            pending += verdict == "pending"
            rejected += verdict == "reject"
            stale += not _is_current(pair, word_id, ctx)
    return {
        "words": len(ctx.words),
        "wordsWithZeroServable": zero,
        "servablePerArchetype": per_archetype,
        "pending": pending,
        "rejected": rejected,
        "stale": stale,
        "needsMatch": len(delta(store, ctx)),
        "maxServedPerWord": MAX_SERVED_MATCHES_PER_WORD,
    }


def delta_counts(store: dict[str, Any], ctx: Context) -> dict[str, int]:
    need = delta(store, ctx)
    return {
        "pairsToMatch": len(need),
        "wordsAffected": len({w for w, _ in need}),
        "archetypesAffected": len({a for _, a in need}),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="english_engine.word_matches", description="Word-match record reports (counts only, no model call)."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("coverage", help="counts of servable, pending, rejected and stale matches")
    diff = sub.add_parser("delta", help="counts of word x archetype pairs that need a (re)match")
    diff.add_argument(
        "--dry-run",
        action="store_true",
        required=True,
        help="print counts only; the store is not changed (the salt file is created on the first run)",
    )
    args = parser.parse_args(argv)

    from english_engine import vocab_bank

    try:
        store = load_store()
    except ValueError as err:
        print(f"error: {err}")
        return 2
    try:
        snapshot = vocab_bank.load_bank()
    except FileNotFoundError:
        print("error: no vocabulary snapshot yet; run `python -m english_engine.vocab_bank sync` first")
        return 2
    except ValueError:
        print("error: the vocabulary snapshot could not be read; it was not changed")
        return 2
    try:
        ctx = build_context(snapshot, load_archetypes(), get_salt())
    except ValueError as err:
        print(f"error: {err}")
        return 2
    report = coverage(store, ctx) if args.cmd == "coverage" else delta_counts(store, ctx)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
