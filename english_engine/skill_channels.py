"""Skill channel (how a format is tested) for English format cards.

``skillChannel`` is listening|speaking|reading|writing. The deprecated v1 card field ``skill``
(reading|writing|vocab|grammar) mixed content with channel. The explicit table in
``format_channels.json`` is the only source for the migration; nothing is inferred from a
response type or an id prefix. Phase 1b removes ``skill`` and the ``legacySkill`` column.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CHANNELS_PATH = Path(__file__).with_name("format_channels.json")
CHANNELS = ("listening", "speaking", "reading", "writing")
LEGACY_SKILLS = ("reading", "writing", "vocab", "grammar")
CARD_SCHEMA_VERSION = 2


def load_channel_table(path: Path = CHANNELS_PATH) -> dict[str, dict[str, str]]:
    """Load and structurally check the committed formatId -> channel table."""
    data = json.loads(path.read_text(encoding="utf-8"))
    table = data["channels"]
    for fid, row in table.items():
        if set(row) != {"skillChannel", "legacySkill", "reason"}:
            raise ValueError(f"Channel table row '{fid}' must have exactly skillChannel, legacySkill, reason")
        if row["skillChannel"] not in CHANNELS:
            raise ValueError(f"Channel table row '{fid}' has unknown skillChannel '{row['skillChannel']}'")
        if row["legacySkill"] not in LEGACY_SKILLS:
            raise ValueError(f"Channel table row '{fid}' has unknown legacySkill '{row['legacySkill']}'")
        if not row["reason"].strip():
            raise ValueError(f"Channel table row '{fid}' needs a reason")
    return table


def _row(table: dict[str, dict[str, str]], fid: str) -> dict[str, str]:
    if fid not in table:
        raise ValueError(f"Format '{fid}' is missing from the channel table")
    return table[fid]


def normalise_card(card: dict[str, Any], table: dict[str, dict[str, str]] | None = None) -> dict[str, Any]:
    """Return a v2 card. A v1 card is migrated through the table; a v2 card is checked against it."""
    table = load_channel_table() if table is None else table
    version = card.get("schemaVersion")
    row = _row(table, card.get("formatId", ""))
    if version == 1:
        if "skillChannel" in card:
            raise ValueError("A v1 card must not carry skillChannel")
        if card.get("skill") != row["legacySkill"]:
            raise ValueError(f"Card '{card['formatId']}': legacy skill disagrees with the channel table")
        result: dict[str, Any] = {}
        for key, value in card.items():
            result[key] = CARD_SCHEMA_VERSION if key == "schemaVersion" else value
            if key == "skill":
                result["skillChannel"] = row["skillChannel"]
        return result
    if version != CARD_SCHEMA_VERSION:
        raise ValueError(f"Unsupported format card schemaVersion {version!r}")
    if "skillChannel" not in card:
        raise ValueError(f"Card '{card['formatId']}': skillChannel is required in a v2 card")
    if card["skillChannel"] != row["skillChannel"]:
        raise ValueError(f"Card '{card['formatId']}': skillChannel conflicts with the channel table")
    if "skill" in card and card["skill"] != row["legacySkill"]:
        raise ValueError(f"Card '{card['formatId']}': skill conflicts with the channel table")
    return dict(card)


def channel_card_counts(known_formats: dict[str, dict[str, str]]) -> dict[str, int]:
    """Cards per channel for every channel in the enum, zero included."""
    counts = dict.fromkeys(CHANNELS, 0)
    for fid, contract in known_formats.items():
        channel = contract.get("skillChannel")
        if channel not in counts:
            raise ValueError(f"Format '{fid}' has no valid skillChannel")
        counts[channel] += 1
    return counts


def selectable_channels(known_formats: dict[str, dict[str, str]]) -> list[str]:
    """Channels a drill builder may offer: only those with at least one card."""
    return [channel for channel, count in channel_card_counts(known_formats).items() if count > 0]


def require_selectable_channel(channel: str, known_formats: dict[str, dict[str, str]]) -> str:
    """Refuse a channel that is unknown or has zero cards, so no empty session can start."""
    if channel not in CHANNELS:
        raise ValueError(f"Unknown skillChannel '{channel}'")
    if channel not in selectable_channels(known_formats):
        raise ValueError(f"skillChannel '{channel}' has no format cards and cannot be selected")
    return channel


def check_channel_table_consistency(known_formats: dict[str, dict[str, str]], table: dict[str, dict[str, str]]) -> None:
    """The committed snapshot and the channel table must cover exactly the same formats and agree."""
    missing = sorted(set(known_formats) - set(table))
    extra = sorted(set(table) - set(known_formats))
    if missing:
        raise ValueError(f"Formats missing from the channel table: {missing}")
    if extra:
        raise ValueError(f"Channel table has rows for unknown formats: {extra}")
    for fid, contract in known_formats.items():
        if contract.get("skillChannel") != table[fid]["skillChannel"]:
            raise ValueError(f"Snapshot skillChannel for '{fid}' disagrees with the channel table")
