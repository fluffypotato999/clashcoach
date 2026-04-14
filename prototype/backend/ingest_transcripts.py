"""ClashCoach AI — Transcript Ingestion Pipeline (v2).

Reads Clash Royale YouTube commentary transcripts from ~/Documents/*.txt,
extracts structured tactical primitives and matchup doctrine using Claude
(default) or a local Ollama model (--local flag), and stores them in:
    tactical_primitives  — Layer 2: per-situation coaching rules
    matchup_doctrine     — Layer 1: per-archetype-pair strategic plan

Embeddings are computed locally (all-MiniLM-L6-v2) and stored as BLOBs
so the hybrid retrieval stack can use semantic similarity at query time.

Usage
-----
    python ingest_transcripts.py                          # all new *.txt, Claude
    python ingest_transcripts.py --force                  # re-ingest all, Claude
    python ingest_transcripts.py --dry-run                # print without writing
    python ingest_transcripts.py FILE ...                 # specific files only
    python ingest_transcripts.py --local                  # use local Ollama model
    python ingest_transcripts.py --local --ollama-host http://100.81.153.11:11434
    python ingest_transcripts.py --local --local-model qwen2.5:32b

Environment
-----------
    ANTHROPIC_API_KEY  required unless --local is set
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv

try:
    import ollama as _ollama_lib
except ImportError:
    _ollama_lib = None  # type: ignore[assignment]

from archetypes import archetype_pair_key, normalise_archetype
from retrieval import _pack_embedding, embed_text, primitive_embedding_text

load_dotenv()

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

TRANSCRIPTS_DIR = Path("~/Documents").expanduser()
DB_PATH = Path(__file__).parent / "clashcoach_dev.db"
INGESTED_LOG = Path(__file__).parent / "ingested_transcripts.json"

# ---------------------------------------------------------------------------
# Card name normalisation hints (speech-to-text errors)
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
- "fisherman" → "Fisherman"
- "Goblin Drill" → "Goblin Drill"
- "royal recruits" / "recruits" → "Royal Recruits"
- "zappies" → "Zappies"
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
# Canonical archetype list injected into extraction prompts
# ---------------------------------------------------------------------------

ARCHETYPE_LIST = """
CANONICAL ARCHETYPE NAMES — use ONLY these names for player_archetype and opp_archetype:
Hog Cycle, Miner Poison, Miner Wall Breakers, Miner Balloon, Wall Breakers Cycle,
Royal Ghost Cycle, Balloon Cycle, Goblin Drill Cycle, Log Bait, Goblin Drill Bait,
Mighty Miner Bait, Skeleton Barrel Bait, Mortar Bait, Graveyard Poison,
Graveyard Control, X-Bow Siege, Mortar Siege, Mortar Miner, P.E.K.K.A Bridge Spam,
Royal Giant, Goblin Giant, Ram Rider Bridge Spam, Giant Beatdown, Golem Beatdown,
Electro Giant, LavaLoon, Lava Hound Beatdown, Three Musketeers, Royal Recruits,
Goblin Giant Sparky, Suspicious Bush Cycle, Unknown
"""

# ---------------------------------------------------------------------------
# Claude tool schemas
# ---------------------------------------------------------------------------

IDENTIFY_DECKS_TOOL = {
    "name": "identify_player_decks",
    "description": (
        "List every distinct deck the PLAYER (not opponents) uses in this video, "
        "with normalised card names and canonical archetype name."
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
                            "description": "Canonical archetype name from the provided list",
                        },
                        "cards": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Up to 8 official in-game card names",
                        },
                    },
                    "required": ["archetype_name", "cards"],
                },
            },
        },
        "required": ["player_decks"],
    },
}

EXTRACT_KNOWLEDGE_TOOL = {
    "name": "extract_coaching_knowledge",
    "description": (
        "Extract structured tactical primitives and matchup doctrine from the transcript. "
        "Every primitive must be specific to a deck or matchup — no universal advice."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "primitives": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "player_archetype": {
                            "type": "string",
                            "description": "Canonical archetype name of the player's deck",
                        },
                        "opp_archetype": {
                            "type": "string",
                            "description": (
                                "Canonical archetype name of the opponent's deck. "
                                "Empty string if this tip applies regardless of opponent."
                            ),
                        },
                        "game_phase": {
                            "type": "string",
                            "enum": ["single", "double", "triple", "overtime", "any"],
                            "description": "Which elixir phase this applies to",
                        },
                        "tempo_state": {
                            "type": "string",
                            "enum": ["ahead", "even", "behind", "any"],
                            "description": "Elixir or tower-HP tempo state when this applies",
                        },
                        "mistake_type": {
                            "type": "string",
                            "description": (
                                "What players typically do wrong in this situation. "
                                "Null or empty if not applicable."
                            ),
                        },
                        "correct_principle": {
                            "type": "string",
                            "description": (
                                "The actionable coaching rule in 1-2 sentences. "
                                "Must be specific: include which card, which lane, "
                                "what it forces from the opponent, and why."
                            ),
                        },
                        "trigger_condition": {
                            "type": "string",
                            "description": (
                                "Exact game state that makes this principle apply: "
                                "elixir count, opponent's last card played, tower HP range, "
                                "card in hand, etc."
                            ),
                        },
                        "confidence": {
                            "type": "number",
                            "description": (
                                "0.0–1.0. How strongly the transcript supports this. "
                                "0.9+ = player stated it explicitly and repeatedly. "
                                "0.7 = stated once clearly. 0.5 = inferred from context."
                            ),
                        },
                    },
                    "required": [
                        "player_archetype",
                        "opp_archetype",
                        "game_phase",
                        "tempo_state",
                        "correct_principle",
                        "trigger_condition",
                        "confidence",
                    ],
                },
            },
            "doctrines": {
                "type": "array",
                "description": "One entry per distinct matchup (player_archetype vs opp_archetype pair) observed",
                "items": {
                    "type": "object",
                    "properties": {
                        "player_archetype": {"type": "string"},
                        "opp_archetype": {"type": "string"},
                        "favorability": {
                            "type": "string",
                            "enum": ["favored", "unfavored", "even", "skill_dependent"],
                        },
                        "must_save_cards": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Cards the player must never waste — save for key moments",
                        },
                        "punish_windows": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Specific situations where the player can commit hard",
                        },
                        "key_lose_conditions": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "How the player loses this matchup",
                        },
                        "single_elixir_plan": {
                            "type": "string",
                            "description": "Strategic goal in single elixir (0:00–2:00)",
                        },
                        "double_elixir_plan": {
                            "type": "string",
                            "description": "Strategic goal in double elixir (2:00–3:00)",
                        },
                        "triple_elixir_plan": {
                            "type": "string",
                            "description": "Strategic goal in triple elixir + overtime (3:00+)",
                        },
                        "confidence": {
                            "type": "number",
                            "description": "0.0–1.0 based on how much matchup data appears in transcript",
                        },
                    },
                    "required": [
                        "player_archetype",
                        "opp_archetype",
                        "favorability",
                        "single_elixir_plan",
                        "double_elixir_plan",
                        "triple_elixir_plan",
                        "confidence",
                    ],
                },
            },
        },
        "required": ["primitives", "doctrines"],
    },
}

# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

IDENTIFY_DECKS_SYSTEM = (
    "You are a Clash Royale expert. You will read a YouTube commentary transcript "
    "from a top player and identify every deck the PLAYER (not opponents) uses. "
    "Normalise card names to their official in-game names. "
    "Use ONLY the canonical archetype names from the list provided.\n\n"
    + CARD_NAME_HINTS
    + ARCHETYPE_LIST
)

EXTRACT_KNOWLEDGE_SYSTEM = (
    "You are a Clash Royale expert extracting structured coaching knowledge from a top "
    "player's live gameplay commentary.\n\n"
    "PRIMITIVES — extract every situation-specific coaching rule:\n"
    "- Must name the exact game state (trigger_condition): elixir count, opponent card "
    "  just played, tower HP range, card in hand\n"
    "- Must state the principle in terms of what it forces from the opponent\n"
    "- Must specify game_phase and tempo_state accurately\n"
    "- Confidence 0.9+ only when the player stated it explicitly\n\n"
    "DOCTRINES — extract one per matchup:\n"
    "- Synthesise the overall game plan from everything the player says about that matchup\n"
    "- must_save_cards: cards explicitly called out as 'don't waste this'\n"
    "- punish_windows: specific counter-push or commitment moments the player describes\n"
    "- key_lose_conditions: how the player says you lose this matchup\n\n"
    "DO NOT extract:\n"
    "- Universal strategy applicable to any deck\n"
    "- Card stat facts\n"
    "- Opponent mistakes\n"
    "- Tilt/joke commentary\n\n" + CARD_NAME_HINTS + ARCHETYPE_LIST
)

# ---------------------------------------------------------------------------
# Prompt builders
# ---------------------------------------------------------------------------


def _identify_decks_prompt(transcript: str) -> str:
    return (
        "Identify all decks the PLAYER is using (not opponents). "
        "List each distinct deck once with canonical archetype name.\n\n"
        f"TRANSCRIPT:\n{transcript}"
    )


def _extract_knowledge_prompt(transcript: str, decks: list[dict]) -> str:
    deck_lines = "\n".join(f"  - {d['archetype_name']}: {', '.join(d['cards'])}" for d in decks)
    return (
        f"The player in this video is using these deck(s):\n{deck_lines}\n\n"
        "Extract ALL tactical primitives and matchup doctrine entries. "
        "Include as many primitives as the transcript supports — more is better "
        "as long as each has clear evidence.\n\n"
        f"TRANSCRIPT:\n{transcript}"
    )


# ---------------------------------------------------------------------------
# Ingested-files log
# ---------------------------------------------------------------------------


def _load_log() -> dict[str, str]:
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
# Database writes (synchronous)
# ---------------------------------------------------------------------------


def _insert_primitives_sync(primitives: list[dict], source: str = "transcript") -> int:
    inserted = 0
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        for p in primitives:
            player_arch = normalise_archetype(p.get("player_archetype", ""))
            opp_arch = normalise_archetype(p.get("opp_archetype", "") or "")
            pair = archetype_pair_key(player_arch, opp_arch) if opp_arch else player_arch

            embed_input = primitive_embedding_text(
                {
                    "player_archetype": player_arch,
                    "opp_archetype": opp_arch,
                    "game_phase": p.get("game_phase", "any"),
                    "tempo_state": p.get("tempo_state", "any"),
                    "correct_principle": p.get("correct_principle", ""),
                    "trigger_condition": p.get("trigger_condition", ""),
                }
            )
            embedding_blob = _pack_embedding(embed_text(embed_input))

            conn.execute(
                """
                INSERT INTO tactical_primitives
                  (id, player_archetype, opp_archetype, archetype_pair,
                   game_phase, tempo_state, mistake_type,
                   correct_principle, trigger_condition,
                   confidence, source, embedding, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    str(uuid.uuid4()),
                    player_arch,
                    opp_arch,
                    pair,
                    p.get("game_phase", "any"),
                    p.get("tempo_state", "any"),
                    p.get("mistake_type", "") or "",
                    p["correct_principle"],
                    p["trigger_condition"],
                    float(p.get("confidence", 0.5)),
                    source,
                    embedding_blob,
                    now,
                ),
            )
            inserted += 1
        conn.commit()
    return inserted


def _upsert_doctrines_sync(doctrines: list[dict], source: str = "transcript") -> int:
    upserted = 0
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        for d in doctrines:
            player_arch = normalise_archetype(d.get("player_archetype", ""))
            opp_arch = normalise_archetype(d.get("opp_archetype", ""))
            if player_arch == "Unknown" or opp_arch == "Unknown":
                continue
            pair = archetype_pair_key(player_arch, opp_arch)
            conn.execute(
                """
                INSERT INTO matchup_doctrine
                  (id, player_archetype, opp_archetype, archetype_pair,
                   favorability, must_save_cards, punish_windows, key_lose_conditions,
                   single_elixir_plan, double_elixir_plan, triple_elixir_plan,
                   confidence, source, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(archetype_pair) DO UPDATE SET
                   favorability        = excluded.favorability,
                   must_save_cards     = excluded.must_save_cards,
                   punish_windows      = excluded.punish_windows,
                   key_lose_conditions = excluded.key_lose_conditions,
                   single_elixir_plan  = excluded.single_elixir_plan,
                   double_elixir_plan  = excluded.double_elixir_plan,
                   triple_elixir_plan  = excluded.triple_elixir_plan,
                   confidence          = MAX(matchup_doctrine.confidence, excluded.confidence),
                   updated_at          = excluded.updated_at
                """,
                (
                    str(uuid.uuid4()),
                    player_arch,
                    opp_arch,
                    pair,
                    d.get("favorability", "even"),
                    json.dumps(d.get("must_save_cards", [])),
                    json.dumps(d.get("punish_windows", [])),
                    json.dumps(d.get("key_lose_conditions", [])),
                    d.get("single_elixir_plan", ""),
                    d.get("double_elixir_plan", ""),
                    d.get("triple_elixir_plan", ""),
                    float(d.get("confidence", 0.5)),
                    source,
                    now,
                    now,
                ),
            )
            upserted += 1
        conn.commit()
    return upserted


def _delete_source_sync(source: str) -> tuple[int, int]:
    with sqlite3.connect(DB_PATH) as conn:
        p = conn.execute("DELETE FROM tactical_primitives WHERE source = ?", (source,)).rowcount
        d = conn.execute("DELETE FROM matchup_doctrine WHERE source = ?", (source,)).rowcount
        conn.commit()
    return p, d


# ---------------------------------------------------------------------------
# Tool schema conversion
# ---------------------------------------------------------------------------

DEFAULT_OLLAMA_HOST = "https://fluffy.tailcf4505.ts.net:11434"
DEFAULT_LOCAL_MODEL = "qwen3.5-35b:latest"
HIGH_CONFIDENCE_THRESHOLD = 0.8
PREVIEW_PRIMITIVE_LIMIT = 5


def _to_ollama_tool(claude_tool: dict) -> dict:
    """Convert Claude tool schema (input_schema) to Ollama/OpenAI function format."""
    return {
        "type": "function",
        "function": {
            "name": claude_tool["name"],
            "description": claude_tool["description"],
            "parameters": claude_tool["input_schema"],
        },
    }


def _parse_tool_args(tool_calls, tool_name: str) -> dict | None:
    """Extract arguments dict from an Ollama tool_calls list."""
    for tc in tool_calls or []:
        fn = getattr(tc, "function", None)
        if fn and getattr(fn, "name", None) == tool_name:
            args = getattr(fn, "arguments", {})
            if isinstance(args, str):
                args = json.loads(args)
            return args
    return None


# ---------------------------------------------------------------------------
# Claude API calls
# ---------------------------------------------------------------------------


async def identify_decks(client: anthropic.AsyncAnthropic, transcript: str) -> list[dict]:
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


async def extract_knowledge(
    client: anthropic.AsyncAnthropic,
    transcript: str,
    decks: list[dict],
) -> tuple[list[dict], list[dict]]:
    """Return (primitives, doctrines)."""
    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=8192,
        system=EXTRACT_KNOWLEDGE_SYSTEM,
        messages=[{"role": "user", "content": _extract_knowledge_prompt(transcript, decks)}],
        tools=[EXTRACT_KNOWLEDGE_TOOL],
        tool_choice={"type": "tool", "name": "extract_coaching_knowledge"},
    )
    for block in response.content:
        if getattr(block, "type", None) == "tool_use":
            return (
                block.input.get("primitives", []),
                block.input.get("doctrines", []),
            )
    return [], []


# ---------------------------------------------------------------------------
# Local Ollama API calls
# ---------------------------------------------------------------------------


async def identify_decks_local(client, model: str, transcript: str) -> list[dict]:
    """Identify player decks using a local Ollama model."""
    response = await client.chat(
        model=model,
        messages=[
            {"role": "system", "content": IDENTIFY_DECKS_SYSTEM},
            {"role": "user", "content": _identify_decks_prompt(transcript)},
        ],
        tools=[_to_ollama_tool(IDENTIFY_DECKS_TOOL)],
        think=False,
    )
    args = _parse_tool_args(
        getattr(response.message, "tool_calls", None),
        "identify_player_decks",
    )
    return (args or {}).get("player_decks", [])


async def extract_knowledge_local(
    client,
    model: str,
    transcript: str,
    decks: list[dict],
) -> tuple[list[dict], list[dict]]:
    """Extract primitives + doctrines using a local Ollama model."""
    response = await client.chat(
        model=model,
        messages=[
            {"role": "system", "content": EXTRACT_KNOWLEDGE_SYSTEM},
            {"role": "user", "content": _extract_knowledge_prompt(transcript, decks)},
        ],
        tools=[_to_ollama_tool(EXTRACT_KNOWLEDGE_TOOL)],
        think=False,
    )
    args = _parse_tool_args(
        getattr(response.message, "tool_calls", None),
        "extract_coaching_knowledge",
    )
    if not args:
        return [], []
    return args.get("primitives", []), args.get("doctrines", [])


# ---------------------------------------------------------------------------
# File processor
# ---------------------------------------------------------------------------


async def process_file(  # noqa: PLR0912
    client: anthropic.AsyncAnthropic,
    path: Path,
    dry_run: bool,
    local_client=None,
    local_model: str = DEFAULT_LOCAL_MODEL,
) -> tuple[int, int]:
    """Process one transcript. Returns (primitives_stored, doctrines_stored)."""
    print(f"\n📄 {path.name}")
    try:
        transcript = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError as exc:
        print(f"   ⚠ Could not read file: {exc}")
        return 0, 0

    if not transcript:
        print("   ⚠ Empty file — skipping.")
        return 0, 0

    # Phase 1 — identify decks
    print("   Phase 1: identifying decks…", end=" ", flush=True)
    if local_client is not None:
        decks = await identify_decks_local(local_client, local_model, transcript)
    else:
        decks = await identify_decks(client, transcript)
    if not decks:
        print("no decks found — skipping.")
        return 0, 0
    for d in decks:
        canon = normalise_archetype(d["archetype_name"])
        print(f"\n     🃏 {canon} ({d['archetype_name']}): {', '.join(d['cards'])}")

    # Phase 2 — extract structured knowledge
    print(f"\n   Phase 2: extracting knowledge for {len(decks)} deck(s)…", end=" ", flush=True)
    if local_client is not None:
        primitives, doctrines = await extract_knowledge_local(
            local_client, local_model, transcript, decks
        )
    else:
        primitives, doctrines = await extract_knowledge(client, transcript, decks)
    print(f"{len(primitives)} primitives, {len(doctrines)} doctrines.")

    if not primitives and not doctrines:
        return 0, 0

    # Phase breakdown
    phase_counts: dict[str, int] = {}
    for p in primitives:
        phase_counts[p.get("game_phase", "any")] = (
            phase_counts.get(p.get("game_phase", "any"), 0) + 1
        )
    phase_str = "  ".join(f"{ph}={cnt}" for ph, cnt in sorted(phase_counts.items()))
    high_conf = sum(1 for p in primitives if p.get("confidence", 0) >= HIGH_CONFIDENCE_THRESHOLD)
    print(f"   → phases: {phase_str}  |  high-confidence: {high_conf}/{len(primitives)}")

    if dry_run:
        for i, p in enumerate(primitives[:PREVIEW_PRIMITIVE_LIMIT], 1):
            opp = f" vs {p.get('opp_archetype', '')}" if p.get("opp_archetype") else ""
            print(
                f"\n   [{i}] {p.get('player_archetype', '?')}{opp} [{p.get('game_phase')}|{p.get('tempo_state')}] conf={p.get('confidence'):.1f}"
            )
            print(f"       When: {p.get('trigger_condition', '')[:100]}")
            print(f"       Rule: {p.get('correct_principle', '')[:120]}")
        if len(primitives) > PREVIEW_PRIMITIVE_LIMIT:
            print(f"   … and {len(primitives) - PREVIEW_PRIMITIVE_LIMIT} more primitives")
        for d in doctrines:
            print(
                f"\n   [Doctrine] {d.get('player_archetype')} vs {d.get('opp_archetype')} — {d.get('favorability')}"
            )
        return 0, 0

    n_prims = _insert_primitives_sync(primitives)
    n_docs = _upsert_doctrines_sync(doctrines)
    print(f"   ✅ {n_prims} primitives + {n_docs} doctrines written to DB.")
    return n_prims, n_docs


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


async def main(argv: list[str] | None = None) -> None:  # noqa: PLR0915
    parser = argparse.ArgumentParser(description="Ingest CR transcripts into coaching DB (v2)")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-ingest all files (deletes existing transcript knowledge first)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Extract and print without writing to DB"
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Use local Ollama model instead of Claude (no API key needed)",
    )
    parser.add_argument(
        "--ollama-host",
        default=DEFAULT_OLLAMA_HOST,
        help=f"Ollama base URL (default: {DEFAULT_OLLAMA_HOST})",
    )
    parser.add_argument(
        "--local-model",
        default=DEFAULT_LOCAL_MODEL,
        help=f"Ollama model name (default: {DEFAULT_LOCAL_MODEL})",
    )
    parser.add_argument(
        "files", nargs="*", help="Specific .txt files to process (default: ~/Documents/*.txt)"
    )
    args = parser.parse_args(argv)

    # Build clients
    local_client = None
    if args.local:
        if _ollama_lib is None:
            print("❌ ollama package not installed. Run: pip install ollama")
            sys.exit(1)
        local_client = _ollama_lib.AsyncClient(host=args.ollama_host)
        print(f"🖥  Local mode: {args.local_model} @ {args.ollama_host}")
        client = None  # type: ignore[assignment]
    else:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            print("❌ ANTHROPIC_API_KEY not set. Use --local to run without it.")
            sys.exit(1)
        client = anthropic.AsyncAnthropic(api_key=api_key)

    if args.files:
        paths = [Path(f).expanduser().resolve() for f in args.files]
    else:
        paths = sorted(TRANSCRIPTS_DIR.glob("*.txt"))

    if not paths:
        print(f"No .txt files found in {TRANSCRIPTS_DIR}")
        return

    log = _load_log()
    if args.force and not args.dry_run:
        p_del, d_del = _delete_source_sync("transcript")
        log = {}
        print(f"🗑  Deleted {p_del} primitives + {d_del} doctrines (transcript source).")

    total_prims = 0
    total_docs = 0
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

        n_p, n_d = await process_file(
            client,
            path,
            dry_run=args.dry_run,
            local_client=local_client,
            local_model=args.local_model,
        )
        total_prims += n_p
        total_docs += n_d
        processed += 1

        if not args.dry_run:
            log[path.name] = file_hash
            _save_log(log)

    print(
        f"\n{'=' * 60}\n"
        f"Done. Processed: {processed}  Skipped: {skipped}\n"
        f"Primitives added: {total_prims}  Doctrines upserted: {total_docs}"
    )


if __name__ == "__main__":
    asyncio.run(main())
