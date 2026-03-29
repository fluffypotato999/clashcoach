"""ClashCoach AI — Transcript Ingestion Pipeline.

Reads Clash Royale YouTube commentary transcripts from ~/Documents/*.txt,
extracts deck-specific and matchup-specific coaching tips using Claude,
and stores them in the matchup_feedback SQLite table (source='transcript').

Tips are retrieved at analysis-time by Jaccard deck similarity, so each
tip surfaces only when a relevant deck/matchup is being analyzed.

Usage
-----
    cd prototype/backend
    python ingest_transcripts.py              # process all new *.txt files
    python ingest_transcripts.py --force      # re-ingest everything
    python ingest_transcripts.py --dry-run    # print tips without writing
    python ingest_transcripts.py FILE ...     # specific files only

Environment
-----------
    ANTHROPIC_API_KEY  required
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

import anthropic
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

TRANSCRIPTS_DIR = Path("~/Documents").expanduser()
DB_PATH = Path(__file__).parent / "clashcoach_dev.db"
INGESTED_LOG = Path(__file__).parent / "ingested_transcripts.json"

# ---------------------------------------------------------------------------
# Card name normalisation hints embedded in every prompt.
# The transcripts are YouTube auto-transcriptions and contain many phonetic
# misspellings.  Claude uses these hints to map spoken names → official names.
# ---------------------------------------------------------------------------

CARD_NAME_HINTS = """
CARD NAME NORMALISATION (speech-to-text errors in these transcripts):
- "Galbons" / "Gaublins" / "Galb" → "Goblins" or "Goblin Gang" (context-dependent)
- "Galbon Hut" / "Gob Hut" → "Goblin Hut"
- "Galbon Gang" → "Goblin Gang"
- "spear Galbons" / "spear Gobs" → "Spear Goblins"
- "ice school" / "ice skull" / "ice golem" (all same) → "Ice Golem"
- "Skellybarrow" / "Skelly Barrel" → "Skeleton Barrel"
- "Skarmy" / "Skelly Army" → "Skeleton Army"
- "wallbreakers" / "wall breakers" / "WBs" → "Wall Breakers"
- "mighty minor" / "Mighty Minor" → "Mighty Miner"
- "minor" / "miner" (context) → "Miner"
- "poison" → "Poison"
- "evo ghost" → "Royal Ghost" (with evolution)
- "ghost" → "Royal Ghost"
- "evo pigs" / "evo piggies" → "Wall Breakers" (with evolution)
- "piggies" / "pigs" → "Wall Breakers"
- "evo bats" → "Bats" (with evolution)
- "Galbon Barrel" / "Goblin Barrel" → "Goblin Barrel"
- "Goblin Jold" / "Goblin Giant" → "Goblin Giant"
- "pecket" / "pekka" → "P.E.K.K.A"
- "EWiz" / "evo wiz" → "Electro Wizard"
- "lumberjack" → "Lumberjack"
- "evo mega knight" → "Mega Knight" (with evolution)
- "evo knight" → "Knight" (with evolution)
- "evo cannon" → "Cannon" (with evolution)
- "evo skellybarrow" / "evo skelly barrel" → "Skeleton Barrel" (with evolution)
- "fisherman" → "Fisherman"
- "Goblin Drill" → "Goblin Drill"
- "royal recruits" / "recruits" → "Royal Recruits"
- "zappies" → "Zappies"
- "evo bomber" → "Bomber" (with evolution)
- "evo princess" → "Princess" (with evolution)
- "inferno dragon" / "ID" → "Inferno Dragon"
- "night witch" / "NW" → "Night Witch"
- "baby dragon" / "BD" → "Baby Dragon"
- "archer queen" / "AQ" → "Archer Queen"
- "Grand King" / "GK" / "Golden King" → "Golden Knight"
- "Monk" → "Monk"
- "chaos league" → not a card; refers to Chaos League game mode
Use standard Clash Royale card names as they appear in-game.
"""

# ---------------------------------------------------------------------------
# Claude tool schemas
# ---------------------------------------------------------------------------

IDENTIFY_DECKS_TOOL = {
    "name": "identify_player_decks",
    "description": (
        "List every distinct deck the PLAYER (not opponents) uses in this video, "
        "with normalised card names."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "player_decks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "archetype_name": {
                            "type": "string",
                            "description": "Short name, e.g. 'Miner Poison', 'Goblin Drill Bait'",
                        },
                        "cards": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Up to 8 card names using official in-game names",
                        },
                    },
                    "required": ["archetype_name", "cards"],
                },
                "description": "All distinct decks the player uses (may be 1 or several)",
            },
        },
        "required": ["player_decks"],
    },
}

EXTRACT_TIPS_TOOL = {
    "name": "extract_coaching_tips",
    "description": (
        "Extract every actionable coaching tip from the transcript that is specific to "
        "the player's deck or a specific matchup — NOT universal advice."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "tips": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "player_deck": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Cards from the player's deck this tip applies to "
                                "(match one of the identified decks as closely as possible)"
                            ),
                        },
                        "opp_deck": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Cards from the OPPONENT's deck that make this tip matchup-specific. "
                                "Leave empty [] if the tip applies to the player's deck in general "
                                "regardless of the opponent."
                            ),
                        },
                        "tip": {
                            "type": "string",
                            "description": (
                                "The coaching tip in 1-3 sentences, written in 2nd person "
                                "('When you face X, use Y because Z'). Include the specific "
                                "decision context: when to make the play, what elixir situation, "
                                "what it forces from the opponent."
                            ),
                        },
                        "matchup_type": {
                            "type": "string",
                            "enum": ["matchup_specific", "deck_general"],
                            "description": (
                                "'matchup_specific' when opp_deck is populated; "
                                "'deck_general' when the tip applies to the deck regardless of opponent"
                            ),
                        },
                    },
                    "required": ["player_deck", "opp_deck", "tip", "matchup_type"],
                },
            },
        },
        "required": ["tips"],
    },
}

# ---------------------------------------------------------------------------
# Prompt builders
# ---------------------------------------------------------------------------

IDENTIFY_DECKS_SYSTEM = (
    "You are a Clash Royale expert. You will read a YouTube commentary transcript "
    "from a top player and identify every deck the PLAYER (not opponents) uses. "
    "Normalise card names to their official in-game names.\n\n" + CARD_NAME_HINTS
)

EXTRACT_TIPS_SYSTEM = (
    "You are a Clash Royale expert extracting coaching knowledge from a top player's "
    "commentary. Focus on tips that are specific to a deck or matchup — the kind of "
    "contextual knowledge that separates a great player from a mediocre one.\n\n"
    "DO extract:\n"
    "- When to use a specific card in a specific situation with that deck\n"
    "- How to handle a specific threat or matchup with that deck\n"
    "- Elixir sequencing decisions unique to the deck's cycle\n"
    "- Placement tactics that only apply when running this deck\n"
    "- Mindset shifts for a specific matchup (e.g. 'play passive in single elixir vs X')\n\n"
    "DO NOT extract:\n"
    "- Universal strategy that applies to any deck (e.g. 'cycle to double elixir')\n"
    "- Card stat facts the player would already know\n"
    "- Commentary about the opponent's mistakes\n"
    "- Anything the player says while clearly tilted or joking\n\n" + CARD_NAME_HINTS
)


def _identify_decks_prompt(transcript: str) -> str:
    return (
        "Here is the transcript. Identify all decks the PLAYER is using "
        "(not opponents). There may be one deck used across many games, or "
        "multiple different decks. List each distinct deck once.\n\n"
        f"TRANSCRIPT:\n{transcript}"
    )


def _extract_tips_prompt(transcript: str, decks: list[dict]) -> str:
    deck_lines = "\n".join(f"  - {d['archetype_name']}: {', '.join(d['cards'])}" for d in decks)
    return (
        f"The player in this video is using these deck(s):\n{deck_lines}\n\n"
        "Extract every coaching tip from the transcript that is specific to "
        "one of these decks or a specific matchup encountered in the video. "
        "Include as many tips as are supported by the commentary — more is better "
        "as long as each tip has clear evidence in the transcript.\n\n"
        f"TRANSCRIPT:\n{transcript}"
    )


# ---------------------------------------------------------------------------
# Ingested-files log helpers
# ---------------------------------------------------------------------------


def _load_log() -> dict[str, str]:
    """Return {filename: sha256} for already-ingested files."""
    if not INGESTED_LOG.exists():
        return {}
    try:
        return json.loads(INGESTED_LOG.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def _save_log(log: dict[str, str]) -> None:
    INGESTED_LOG.write_text(json.dumps(log, indent=2))


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Database helpers (synchronous wrappers — script-only)
# ---------------------------------------------------------------------------


def _insert_tips_sync(tips: list[dict]) -> int:
    """Write tips to matchup_feedback.  Returns count inserted."""
    import sqlite3  # noqa: PLC0415
    import uuid  # noqa: PLC0415
    from datetime import UTC, datetime  # noqa: PLC0415

    inserted = 0
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        for t in tips:
            conn.execute(
                "INSERT INTO matchup_feedback "
                "(id, player_deck, opp_deck, feedback, source, created_at) "
                "VALUES (?, ?, ?, ?, 'transcript', ?)",
                (
                    str(uuid.uuid4()),
                    json.dumps(sorted(t["player_deck"])),
                    json.dumps(sorted(t["opp_deck"])),
                    t["tip"],
                    now,
                ),
            )
            inserted += 1
        conn.commit()
    return inserted


def _delete_transcript_tips_sync() -> int:
    """Delete all existing transcript-sourced tips (used by --force)."""
    import sqlite3  # noqa: PLC0415

    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute("DELETE FROM matchup_feedback WHERE source = 'transcript'")
        conn.commit()
        return cur.rowcount


# ---------------------------------------------------------------------------
# Core extraction logic
# ---------------------------------------------------------------------------


async def identify_decks(client: anthropic.AsyncAnthropic, transcript: str) -> list[dict]:
    """Phase 1: extract normalised player deck(s) from the transcript.

    Returns a list of dicts with keys 'archetype_name' and 'cards'.
    """
    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=800,
        system=IDENTIFY_DECKS_SYSTEM,
        messages=[{"role": "user", "content": _identify_decks_prompt(transcript)}],
        tools=[IDENTIFY_DECKS_TOOL],
        tool_choice={"type": "tool", "name": "identify_player_decks"},
    )
    for block in response.content:
        if getattr(block, "type", None) == "tool_use":
            return block.input.get("player_decks", [])
    return []


async def extract_tips(
    client: anthropic.AsyncAnthropic,
    transcript: str,
    decks: list[dict],
) -> list[dict]:
    """Phase 2: extract structured coaching tips from the transcript.

    Returns a list of dicts with keys:
        player_deck, opp_deck, tip, matchup_type
    """
    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        system=EXTRACT_TIPS_SYSTEM,
        messages=[{"role": "user", "content": _extract_tips_prompt(transcript, decks)}],
        tools=[EXTRACT_TIPS_TOOL],
        tool_choice={"type": "tool", "name": "extract_coaching_tips"},
    )
    for block in response.content:
        if getattr(block, "type", None) == "tool_use":
            return block.input.get("tips", [])
    return []


async def process_file(
    client: anthropic.AsyncAnthropic,
    path: Path,
    dry_run: bool,
) -> int:
    """Process a single transcript file.  Returns number of tips stored."""
    print(f"\n📄 {path.name}")
    transcript = path.read_text(encoding="utf-8", errors="replace").strip()
    if not transcript:
        print("   ⚠ Empty file — skipping.")
        return 0

    # Phase 1 — identify decks
    print("   Phase 1: identifying decks…", end=" ", flush=True)
    decks = await identify_decks(client, transcript)
    if not decks:
        print("no decks found — skipping.")
        return 0
    for d in decks:
        print(f"\n     🃏 {d['archetype_name']}: {', '.join(d['cards'])}")

    # Phase 2 — extract tips
    print(f"\n   Phase 2: extracting tips for {len(decks)} deck(s)…", end=" ", flush=True)
    tips = await extract_tips(client, transcript, decks)
    print(f"{len(tips)} tips found.")

    if not tips:
        return 0

    matchup_count = sum(1 for t in tips if t.get("matchup_type") == "matchup_specific")
    general_count = len(tips) - matchup_count
    print(f"   → {matchup_count} matchup-specific  |  {general_count} deck-general")

    if dry_run:
        for i, t in enumerate(tips, 1):
            opp = f" vs [{', '.join(t['opp_deck'])}]" if t.get("opp_deck") else ""
            print(f"\n   [{i}] [{', '.join(t['player_deck'][:3])}…]{opp}")
            print(f"       {t['tip']}")
        return 0

    count = _insert_tips_sync(tips)
    print(f"   ✅ {count} tips written to DB.")
    return count


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


async def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Ingest CR transcripts into coaching DB")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-ingest all files (deletes existing transcript tips first)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Extract and print tips without writing to DB",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Specific .txt files to process (default: all *.txt in ~/Documents/)",
    )
    args = parser.parse_args(argv)

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("❌ ANTHROPIC_API_KEY not set.")
        sys.exit(1)

    # Collect files to process
    if args.files:
        paths = [Path(f).expanduser().resolve() for f in args.files]
    else:
        paths = sorted(TRANSCRIPTS_DIR.glob("*.txt"))

    if not paths:
        print(f"No .txt files found in {TRANSCRIPTS_DIR}")
        return

    # Handle --force: wipe existing transcript tips + clear log
    log = _load_log()
    if args.force and not args.dry_run:
        deleted = _delete_transcript_tips_sync()
        log = {}
        print(f"🗑  Deleted {deleted} existing transcript tips.")

    client = anthropic.AsyncAnthropic(api_key=api_key)
    total_tips = 0
    processed = 0
    skipped = 0

    for path in paths:
        if not path.exists():
            print(f"⚠ File not found: {path}")
            continue

        file_hash = _file_hash(path)
        if not args.force and log.get(path.name) == file_hash:
            print(f"⏭  {path.name} — already ingested (use --force to re-process)")
            skipped += 1
            continue

        n = await process_file(client, path, dry_run=args.dry_run)
        total_tips += n
        processed += 1

        if not args.dry_run:
            log[path.name] = file_hash
            _save_log(log)

    print(
        f"\n{'=' * 50}\nDone.  Processed: {processed}  Skipped: {skipped}  Tips added: {total_tips}"
    )


if __name__ == "__main__":
    asyncio.run(main())
