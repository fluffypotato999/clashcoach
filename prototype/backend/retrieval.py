"""
Hybrid retrieval for ClashCoach tactical knowledge.

Three-tier stack:
  1. Exact archetype match  — player_archetype + opp_archetype + game_phase
  2. Embedding similarity   — cosine search over correct_principle + trigger_condition
  3. Doctrine fetch         — Layer 1 matchup plan for the archetype pair

Embeddings use all-MiniLM-L6-v2 (lazy-loaded on first call, ~80 MB).
Results are reranked by: source priority > confidence > similarity.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from archetypes import archetype_pair_key, normalise_archetype

if TYPE_CHECKING:
    pass

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DB_PATH = Path(__file__).parent / "clashcoach_dev.db"

SOURCE_PRIORITY = {"human": 3, "video": 2, "transcript": 1, "opus_critique": 0}

MAX_PRIMITIVES = 10  # max tactical primitives injected into prompt
MAX_DOCTRINE = 1  # always fetch exactly 1 doctrine per pair
EMBEDDING_TOP_K = 20  # candidates from embedding search before rerank

EMBED_MODEL = "all-MiniLM-L6-v2"

# ---------------------------------------------------------------------------
# Embedding helpers
# ---------------------------------------------------------------------------

_embedder = None  # lazy-loaded


def _get_embedder():
    global _embedder  # noqa: PLW0603
    if _embedder is None:
        from sentence_transformers import SentenceTransformer  # noqa: PLC0415

        _embedder = SentenceTransformer(EMBED_MODEL)
    return _embedder


def embed_text(text: str) -> np.ndarray:
    """Return a unit-norm embedding vector for a string."""
    return _get_embedder().encode(text, normalize_embeddings=True)


def _pack_embedding(vec: np.ndarray) -> bytes:
    return struct.pack(f"{len(vec)}f", *vec.astype(np.float32))


def _unpack_embedding(blob: bytes) -> np.ndarray:
    n = len(blob) // 4
    return np.array(struct.unpack(f"{n}f", blob), dtype=np.float32)


def primitive_embedding_text(p: dict) -> str:
    """Canonical text representation of a primitive for embedding."""
    return (
        f"{p.get('player_archetype', '')} vs {p.get('opp_archetype', '')} "
        f"[{p.get('game_phase', 'any')}|{p.get('tempo_state', 'any')}]: "
        f"{p.get('correct_principle', '')} — {p.get('trigger_condition', '')}"
    )


# ---------------------------------------------------------------------------
# Database access (synchronous — used from ingestion scripts)
# ---------------------------------------------------------------------------


def _sync_fetch_primitives(conn) -> list[dict]:
    cur = conn.execute(
        "SELECT id, player_archetype, opp_archetype, game_phase, tempo_state, "
        "mistake_type, correct_principle, trigger_condition, confidence, source, embedding "
        "FROM tactical_primitives ORDER BY confidence DESC"
    )
    rows = cur.fetchall()
    result = []
    for r in rows:
        row = dict(zip([d[0] for d in cur.description], r, strict=False))
        result.append(row)
    return result


def _sync_fetch_doctrine(conn, player_arch: str, opp_arch: str) -> dict | None:
    pair = archetype_pair_key(player_arch, opp_arch)
    cur = conn.execute(
        "SELECT * FROM matchup_doctrine WHERE archetype_pair = ? ORDER BY confidence DESC LIMIT 1",
        (pair,),
    )
    row = cur.fetchone()
    if row:
        return dict(zip([d[0] for d in cur.description], row, strict=False))
    return None


# ---------------------------------------------------------------------------
# Async helpers (used from FastAPI routes)
# ---------------------------------------------------------------------------


async def _async_fetch_primitives(db) -> list[dict]:
    rows = await db.execute_fetchall(
        "SELECT id, player_archetype, opp_archetype, game_phase, tempo_state, "
        "mistake_type, correct_principle, trigger_condition, confidence, source, embedding "
        "FROM tactical_primitives ORDER BY confidence DESC"
    )
    return [dict(r) for r in rows]


async def _async_fetch_doctrine(db, player_arch: str, opp_arch: str) -> dict | None:
    pair = archetype_pair_key(player_arch, opp_arch)
    rows = await db.execute_fetchall(
        "SELECT * FROM matchup_doctrine WHERE archetype_pair = ? ORDER BY confidence DESC LIMIT 1",
        (pair,),
    )
    return dict(rows[0]) if rows else None


# ---------------------------------------------------------------------------
# Core retrieval logic
# ---------------------------------------------------------------------------


def _rerank(candidates: list[dict], sim_map: dict[str, float]) -> list[dict]:
    """Sort by (source_priority, confidence, embedding_sim) descending."""

    def score(p: dict) -> tuple:
        src_score = SOURCE_PRIORITY.get(p.get("source", "transcript"), 0)
        conf = float(p.get("confidence", 0.5))
        sim = sim_map.get(p["id"], 0.0)
        return (src_score, conf, sim)

    return sorted(candidates, key=score, reverse=True)


def _deduplicate(primitives: list[dict]) -> list[dict]:
    """Remove near-duplicate correct_principles (first occurrence wins)."""
    seen: set[str] = set()
    out = []
    for p in primitives:
        key = p.get("correct_principle", "")[:80].lower()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def retrieve_primitives(
    all_primitives: list[dict],
    player_archetype: str,
    opp_archetype: str,
    game_phase: str = "any",
    tempo_state: str = "any",
) -> list[dict]:
    """Return the best tactical primitives for this matchup context.

    Tier 1 — exact archetype + phase match
    Tier 2 — exact archetype, any phase
    Tier 3 — embedding similarity (fills remaining slots)
    """
    player_canon = normalise_archetype(player_archetype)
    opp_canon = normalise_archetype(opp_archetype)

    # Build query embedding
    query_text = (
        f"{player_canon} vs {opp_canon} [{game_phase}|{tempo_state}]: "
        f"coaching advice tactical principle"
    )
    query_vec = embed_text(query_text)

    # Compute similarity for all stored embeddings
    sim_map: dict[str, float] = {}
    for p in all_primitives:
        blob = p.get("embedding")
        if blob:
            vec = _unpack_embedding(blob)
            sim_map[p["id"]] = float(np.dot(query_vec, vec))

    # Tier 1: exact archetype + matching phase
    def phase_match(p_phase: str) -> bool:
        return p_phase in (game_phase, "any") or game_phase == "any"

    tier1 = [
        p
        for p in all_primitives
        if p["player_archetype"] == player_canon
        and p["opp_archetype"] == opp_canon
        and phase_match(p.get("game_phase", "any"))
    ]

    # Tier 2: exact archetype, any phase (not already in tier1)
    tier1_ids = {p["id"] for p in tier1}
    tier2 = [
        p
        for p in all_primitives
        if p["player_archetype"] == player_canon
        and p["opp_archetype"] == opp_canon
        and p["id"] not in tier1_ids
    ]

    # Tier 3: embedding top-K (not already covered)
    covered_ids = tier1_ids | {p["id"] for p in tier2}
    by_sim = sorted(
        [p for p in all_primitives if p["id"] not in covered_ids],
        key=lambda p: sim_map.get(p["id"], 0.0),
        reverse=True,
    )
    tier3 = by_sim[:EMBEDDING_TOP_K]

    # Merge, rerank, deduplicate, cap
    combined = tier1 + tier2 + tier3
    reranked = _rerank(combined, sim_map)
    deduped = _deduplicate(reranked)
    return deduped[:MAX_PRIMITIVES]


# ---------------------------------------------------------------------------
# Prompt formatting
# ---------------------------------------------------------------------------


def format_doctrine(doctrine: dict | None) -> str:
    """Format a matchup doctrine entry as a prompt block."""
    if not doctrine:
        return ""
    lines = [
        f"\nMATCHUP DOCTRINE — {doctrine.get('archetype_pair', '')}:",
        f"Favorability: {doctrine.get('favorability', 'unknown')}",
    ]
    for field, label in [
        ("must_save_cards", "Must-save cards"),
        ("punish_windows", "Punish windows"),
        ("key_lose_conditions", "Key lose conditions"),
    ]:
        val = doctrine.get(field)
        if val:
            items = json.loads(val) if isinstance(val, str) else val
            if items:
                lines.append(f"{label}: {', '.join(items)}")
    for phase_key, label in [
        ("single_elixir_plan", "Single elixir"),
        ("double_elixir_plan", "Double elixir"),
        ("triple_elixir_plan", "Triple elixir"),
    ]:
        plan = doctrine.get(phase_key)
        if plan:
            lines.append(f"{label}: {plan}")
    return "\n".join(lines)


def format_primitives(primitives: list[dict]) -> str:
    """Format tactical primitives as a compact prompt block."""
    if not primitives:
        return ""
    lines = [f"\nTACTICAL PRIMITIVES ({len(primitives)} entries from expert sources):"]
    source_label = {
        "human": "[Expert]",
        "video": "[Expert Video]",
        "transcript": "[Expert Transcript]",
        "opus_critique": "[AI Review]",
    }
    for p in primitives:
        label = source_label.get(p.get("source", "transcript"), "[Expert]")
        phase = p.get("game_phase", "any")
        tempo = p.get("tempo_state", "any")
        conf = p.get("confidence", 0.5)
        meta = f"phase={phase} | tempo={tempo} | conf={conf:.1f}"
        lines.append(f"\n{label} [{meta}]")
        lines.append(f"  When: {p.get('trigger_condition', '')}")
        if p.get("mistake_type"):
            lines.append(f"  Common mistake: {p['mistake_type']}")
        lines.append(f"  Principle: {p.get('correct_principle', '')}")
    return "\n".join(lines)


def build_knowledge_block(doctrine: dict | None, primitives: list[dict]) -> str:
    """Combine doctrine + primitives into the knowledge context block."""
    doc_text = format_doctrine(doctrine)
    prim_text = format_primitives(primitives)
    if not doc_text and not prim_text:
        return ""
    header = (
        "\n\nEXPERT KNOWLEDGE BASE:\n"
        "[Expert Transcript/Video] entries are from world-ranked players' live commentary — "
        "treat as high-signal. [AI Review] entries are automated. "
        "Card mechanics always override this knowledge if there is a contradiction."
    )
    return header + doc_text + prim_text
