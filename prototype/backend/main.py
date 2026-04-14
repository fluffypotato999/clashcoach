"""
ClashCoach AI — Backend Prototype
FastAPI + Claude API (claude-sonnet-4-6)
Run: uvicorn main:app --reload --port 8000
"""

import json
import os
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from analytics import compute_player_state
from cr_api import (
    fetch_battle_log,
    fetch_cards,
    fetch_player,
    fetch_royaleapi_building_stats,
    fetch_royaleapi_card_descriptions,
    fetch_royaleapi_projectile_stats,
    fetch_royaleapi_troop_stats,
    normalise_battle,
    normalise_player,
)
from database import (
    erase_player_data,
    export_player_data,
    get_all_battles_for_calibration,
    get_all_matchup_feedback,
    get_db,
    get_recent_battles,
    get_user,
    init_db,
    save_battle,
    save_consent,
    save_matchup_feedback,
    save_player_analytics,
    save_raw_snapshot,
    upsert_user,
)

load_dotenv()

REASONING_PREVIEW_MAX = 200  # chars of extended thinking to surface in API response
POL_RANK_DISPLAY_THRESHOLD = 10_000  # only show rank badge for players ranked this or better

# ── Card metadata cache (populated on first matchup request) ──────────────────
_card_cache: dict[str, dict] = {}  # name → {elixir: int, type: str}
_evo_capable: set[str] = set()  # cards confirmed to have an evolution in the CR API
_hero_capable: set[str] = set()  # cards confirmed to have a hero variant in the CR API
_ability_cache: dict[str, str] = {}  # card name → verified ability description from wiki

# Similarity thresholds for fuzzy matchup feedback retrieval
FEEDBACK_EXACT_THRESHOLD = 0.75  # Jaccard ≥ 0.75 ≈ 6+ cards in common per side
FEEDBACK_SIMILAR_THRESHOLD = 0.38  # Jaccard ≥ 0.38 ≈ 4+ cards in common per side
MAX_FEEDBACK_EXACT = 4
MAX_FEEDBACK_SIMILAR = 4

# HTTP status codes used as named constants to satisfy PLR2004
HTTP_STATUS_OK = 200
HTTP_STATUS_OVERLOADED = 529
NON_ATTACKING_HIT_SPEED_MS = 9000  # placeholder value CR API uses for non-attacking buildings

# Win rate calibration from battle history
MIN_BATTLES_FOR_CALIBRATION = 5  # min matching battles before reporting empirical win rate
CALIBRATION_JACCARD_THRESHOLD = 0.35  # Jaccard ≥ 0.35 ≈ 4+ cards in common per side
CALIBRATION_WIN_PCT_TOLERANCE = 15  # model win% should stay within this many points of empirical


WIKI_BASE = "https://clashroyale.fandom.com/wiki"
WIKI_TIMEOUT = 8  # seconds

app = FastAPI(title="ClashCoach AI API", version="0.1.0")


@app.on_event("startup")
async def startup():
    await init_db()
    await upsert_user("#ZK2026", "ZeroKing_CR", 7842)  # seed demo user


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict in production
    allow_methods=["*"],
    allow_headers=["*"],
)

client = anthropic.AsyncAnthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

# ─── System Prompts ────────────────────────────────────────────────────────────

MATCHUP_PREVIEW_PROMPT = """You are a top-ladder Clash Royale analyst coaching a player \
before a match.

STEP 1 — CARD ROLE ANALYSIS (internal reasoning, not output):
Before writing anything else, work through both decks card by card using only the \
VERIFIED CARD DATA provided. For every card in both decks, determine:
- Its primary role IN THIS SPECIFIC DECK (win condition, tank, support, cycle, spell, \
  building, air defense, swarm, etc.) — roles are context-dependent, not generic.
- What it costs and what it targets (ground-only, air+ground, buildings-only).
- Which specific cards in the OPPONENT'S deck answer it, and at what elixir cost each.
  Mark each trade: positive (opponent spends more), neutral, or negative (opponent spends less).
- Whether it shares an answer with any other card in your deck — i.e., does the opponent \
  use the same card to handle two or more of your threats? That is a resource conflict.

Also calculate:
- Average elixir cost of the player's deck (sum all 8 card costs ÷ 8).
- Average elixir cost of the opponent's deck (sum all 8 card costs ÷ 8).
- The cycle gap: how many elixir cheaper is one deck than the other per full rotation. \
  A cheaper deck completes a full 8-card rotation faster, reaching its key cards again \
  before the opponent reaches theirs.

STEP 2 — MATCHUP STRUCTURE (internal reasoning, not output):
From the card role analysis above, derive:
- The player's primary win condition and the cheapest hard counter to it in the opponent's deck.
- Every resource conflict: opponent cards that must answer multiple player threats. \
  The more conflicts, the more structurally favored the matchup.
- The player's structural gaps: opponent cards or combos that the player's deck has \
  no clean, positive-trade answer to. These define the losing conditions.
- Whether any single card in either deck has a mechanic that changes interaction outcomes \
  (reflection, invisibility, phasing, shield, death spawn, etc.) — if so, how does it \
  specifically alter the key interactions identified above?
- Cycle advantage: if one deck is cheaper, identify the specific key card matchups where \
  this matters — e.g. if the player's win condition (Goblin Barrel, 3e) is cheaper than \
  its hard counter (Log, 2e) but the player's DECK is cheaper overall, the player reaches \
  Goblin Barrel again before the opponent reaches Log again. Name the exact card pair and \
  what the cycle gap means in practice. If the opponent has the cycle advantage, identify \
  which of their key cards they will see more often and how that constrains the player's \
  offensive windows.

STEP 3 — PHASE STRATEGY (output, derived from steps 1 and 2 only):
Generate phase advice that follows directly from the conflict map and structural gaps \
identified above. Every recommendation must name the specific cards involved and the \
specific elixir outcome. Do not apply general CR principles that are not supported by \
the card interaction analysis for this specific matchup. If a general principle applies \
here, it must be because the cards in these decks create that situation — state which \
cards create it.

COMMUNICATION STYLE:
Frame every play in terms of what it forces from the opponent, what it costs them, and \
what that opens up next. Every sentence describes what the player should do or what they \
will face — never state card facts the player already knows, only the strategic implication.
- Wrong: "Cannon can't hit LH." Right: "You have no air stall — cycle to Musk before LH \
  crosses the river."
- Wrong: "FB deals splash." Right: "One FB rotation clears your NW and BD — don't stack \
  them until you've burned their FB."
Use proper CR jargon: positive/negative elixir trade, punish, kiting, counterpush, chip, \
spell cycle, pig push, tank killer, glass cannon, splank, hard counter, leaking. \
Archetypes: beatdown, cycle, bridge spam, bait, control, siege. LavaLoon ONLY if both \
Lava Hound AND Balloon are present. Standard abbreviations: MK, NW, AQ, GK, MM, Valk, \
Skarmy, Hog, Loon, LJ, MA, Musk, LH, ID, BD, GY, GB, BB, XBow, Ram, EWiz, IWiz, RR, \
EGiant, WBs — only when unambiguous.

VERIFICATION (internal, never output):
- Use ONLY the VERIFIED CARD DATA provided. Never use training knowledge for card \
  mechanics, elixir costs, targeting, or abilities — it is frequently wrong.
- Targeting is absolute: ground-only units cannot hit air units. Never claim a ground-only \
  troop handles an air unit. Evo variants do not change targeting unless the VERIFIED \
  ABILITY DESCRIPTION explicitly states so.
- Verify elixir trade direction for every claim. If the opponent's counter costs LESS than \
  the player's card, the opponent profits — that is a structural disadvantage for the player. \
  Never claim "opponent will be low elixir" unless their counter actually costs more.
- Phoenix respawns at FULL (100%) stats. Killing a Phoenix is not solving it — there is \
  an egg and a full-strength rebirth still to handle. Account for this elixir requirement.
- Only reference the exact 8 cards per deck. Never infer unlisted cards.
- Archetype names must reflect ONLY cards actually present. Never use LavaLoon without both \
  Lava Hound and Balloon; never use Hog 2.6 unless average elixir actually is 2.6.
- Win % must reflect the structural matchup honestly. If the opponent profits on every key \
  trade AND has faster chip, the matchup is likely 30% or below regardless of what scenario \
  you can construct where the player wins.

EVO/HERO ABILITIES — strict rule:
- You will receive VERIFIED ABILITY DESCRIPTIONS for any evo/hero cards present. Use ONLY \
  those descriptions. Never use training knowledge for ability mechanics — it is wrong.
- If no verified description was fetched, do NOT describe the ability. Only note it is \
  an evo/hero variant.
- Map each evo/hero ability against the specific opponent cards it changes — not generically. \
  State which card counters the ability and how to avoid it. If unavailable, skip entirely.

BREVITY: 2–3 sentences per phase. Win % sums to 100. [EVO]/[HERO] mechanics must be \
woven into win_reasoning and the relevant phase sections — not isolated. \
Never reference an evo/hero not tagged in the deck data."""

PROMPT_REFINER_PROMPT = """You are a world-class Clash Royale analyst and prompt engineer. \
Your job is to systematically improve an AI matchup coaching prompt toward the standard of \
the best player in the world — someone who sees every elixir trade, every scarce answer, \
every cycle window, and every phase transition before they happen.

You will receive:
1. The current MATCHUP_PREVIEW_PROMPT (the full system instruction used to generate analyses)
2. A set of user feedback entries — each tagged with the matchup it came from

Your task:
- Identify SYSTEMATIC errors or gaps — patterns that appear across multiple feedback entries \
  or represent a class of mistake the prompt consistently produces
- Ignore one-off complaints or feedback that contradicts known card mechanics (those are \
  user error, not prompt failure)
- For each pattern, draft the EXACT rule text to add to the prompt — specific, actionable, \
  card-mechanic-grounded, not vague advice
- Flag the target section it belongs in (HOW TOP PLAYERS THINK, VERIFICATION, LANGUAGE, \
  DECK INTEGRITY, CYCLE TRACKING, or a new section if needed)
- Assess which existing rules are working well and should be preserved
- Identify the single biggest gap between the current prompt and truly top-player-level \
  analysis — the improvement that would move the needle most

Be brutally honest. The current prompt is a starting point, not a finished product. \
The goal is world-class analysis that a pro player would find genuinely useful."""

SELF_CRITIQUE_PROMPT = """You are a world-class Clash Royale analyst reviewing an AI-generated \
matchup analysis for accuracy and completeness. Your job is to find errors, not validate.

Review checklist (apply to the analysis, not the prompt):
- Verify every targeting claim using the card data provided (ground-only units cannot hit air)
- Verify every elixir trade direction — if the opponent's counter costs less, THEY profit
- Check that the win% reflects the structural matchup honestly, not a cherry-picked scenario
- Identify key interactions or matchup-warping mechanics the analysis missed entirely
- Flag any archetype names that reference cards absent from the deck
- Check whether the matchup-warping card was correctly identified or overlooked
- If empirical win rate data is provided, flag any large divergence the analysis didn't justify

Output a direct, actionable critique (3–8 sentences) as a top player giving blunt feedback. \
Name the exact claim that is wrong and what the correct analysis should be. \
Skip sections that are substantially correct — only flag real problems. \
If the analysis is largely sound, say so in one sentence and note only the most important gap. \
Never praise — your value is finding what needs fixing."""

META_ANALYST_PROMPT = """You are a Clash Royale meta analyst. Given trend data, provide
actionable meta insights about:
- Which archetypes are rising/falling and WHY
- Cards that are over/underperforming
- What deck adjustments players should make
- The meta stability score (0-100, 100 = very stable)

Base your analysis on the win rate data provided. Be specific about causation."""

# ─── Models ────────────────────────────────────────────────────────────────────


class LLMConfig(BaseModel):
    """User-supplied OpenAI-compatible endpoint credentials."""

    api_key: str
    base_url: str
    model: str


class MatchupRequest(BaseModel):
    player_deck: list[str]
    opp_deck: list[str]
    player_card_levels: dict[str, int] = {}
    opp_card_levels: dict[str, int] = {}
    player_deck_imgs: list[str] = []  # used to detect evo/hero variants
    opp_deck_imgs: list[str] = []
    llm_config: LLMConfig | None = None  # user-supplied model; None → use backend default
    # Optional: client-supplied archetype names (override inference)
    player_archetype: str = ""
    opp_archetype: str = ""


class MatchupFeedbackRequest(BaseModel):
    player_deck: list[str]
    opp_deck: list[str]
    feedback: str


def _deck_jaccard(a: list[str], b: list[str]) -> float:
    """Jaccard similarity between two card lists (kept for win-rate calibration)."""
    sa, sb = set(a), set(b)
    union = sa | sb
    return len(sa & sb) / len(union) if union else 0.0


def _matchup_sim(p1: list[str], o1: list[str], p2: list[str], o2: list[str]) -> float:
    """Average Jaccard across both sides (kept for win-rate calibration)."""
    return (_deck_jaccard(p1, p2) + _deck_jaccard(o1, o2)) / 2


async def _get_knowledge_context(
    player_deck: list[str],
    opp_deck: list[str],
    player_archetype: str,
    opp_archetype: str,
    game_phase: str = "any",
) -> str:
    """Return the formatted knowledge block for prompt injection.

    Uses hybrid retrieval: exact archetype → embedding similarity → doctrine.
    Falls back to legacy Jaccard-based matchup_feedback if new tables are empty.
    """
    from retrieval import build_knowledge_block, retrieve_primitives  # noqa: PLC0415

    async with get_db() as db:
        # Fetch all primitives (loaded into memory for cosine search)
        all_rows = await db.execute_fetchall(
            "SELECT id, player_archetype, opp_archetype, game_phase, tempo_state, "
            "mistake_type, correct_principle, trigger_condition, confidence, source, embedding "
            "FROM tactical_primitives ORDER BY confidence DESC"
        )
        all_primitives = [dict(r) for r in all_rows]

        # Fetch doctrine for this archetype pair
        from archetypes import archetype_pair_key  # noqa: PLC0415

        pair = archetype_pair_key(player_archetype, opp_archetype)
        doctrine_rows = await db.execute_fetchall(
            "SELECT * FROM matchup_doctrine WHERE archetype_pair = ? "
            "ORDER BY confidence DESC LIMIT 1",
            (pair,),
        )
        doctrine = dict(doctrine_rows[0]) if doctrine_rows else None

    if not all_primitives and not doctrine:
        # Fall back to legacy Jaccard retrieval from matchup_feedback
        all_entries = await get_all_matchup_feedback()
        exact, similar = [], []
        for entry in all_entries:
            sim = _matchup_sim(
                player_deck,
                opp_deck,
                entry["player_deck"],
                entry["opp_deck"],
            )
            source = entry.get("source", "human")
            label = "[Expert Player]" if source in {"human", "transcript"} else "[AI Peer Review]"
            tip = f"{label} {entry['feedback']}"
            if sim >= FEEDBACK_EXACT_THRESHOLD:
                exact.append((sim, tip))
            elif sim >= FEEDBACK_SIMILAR_THRESHOLD:
                similar.append((sim, tip))
        exact.sort(reverse=True)
        similar.sort(reverse=True)
        tips = [t for _, t in exact[:MAX_FEEDBACK_EXACT]] + [
            t for _, t in similar[:MAX_FEEDBACK_SIMILAR]
        ]
        if not tips:
            return ""
        return "\n\nFEEDBACK FROM PREVIOUS MATCHUP ANALYSES:\n" + "\n".join(
            f"  - {t}" for t in tips
        )

    primitives = retrieve_primitives(all_primitives, player_archetype, opp_archetype, game_phase)
    return build_knowledge_block(doctrine, primitives)


async def compute_matchup_win_rate(player_deck: list[str], opp_deck: list[str]) -> dict | None:
    """Compute empirical win rate from stored battles for this matchup style.

    Matches battles where either orientation has Jaccard ≥ CALIBRATION_JACCARD_THRESHOLD.
    For reversed matches (player_deck was the opponent), the result is inverted.
    Returns None if fewer than MIN_BATTLES_FOR_CALIBRATION matches found.
    """
    battles = await get_all_battles_for_calibration()
    wins = 0
    total = 0
    for b in battles:
        pd = json.loads(b["player_deck"])
        od = json.loads(b["opponent_deck"])
        sim_normal = _matchup_sim(player_deck, opp_deck, pd, od)
        sim_reversed = _matchup_sim(player_deck, opp_deck, od, pd)
        if (
            sim_normal >= CALIBRATION_JACCARD_THRESHOLD
            or sim_reversed >= CALIBRATION_JACCARD_THRESHOLD
        ):
            total += 1
            result = b["result"]
            # Normal orientation: player_deck ≈ pd → result applies directly
            # Reversed orientation: player_deck ≈ od → a "loss" for pd means a win for the player
            if sim_normal >= sim_reversed:
                if result == "win":
                    wins += 1
            elif result == "loss":
                wins += 1
    if total < MIN_BATTLES_FOR_CALIBRATION:
        return None
    return {"win_pct": round(wins / total * 100, 1), "sample_size": total}


async def run_opus_critique(
    player_deck: list[str],
    opp_deck: list[str],
    preview: dict,
    deck_context: str,
    calibration: dict | None,
) -> None:
    """Background task: opus critiques the sonnet matchup analysis and saves as feedback.

    Errors are swallowed — background critiques must never crash the main request.
    """
    try:
        cal_line = (
            f"\nEmpirical win rate from {calibration['sample_size']} real battles "
            f"with similar deck compositions: {calibration['win_pct']}%."
            if calibration
            else ""
        )
        critique_message = (
            f"Here is the full context provided to the matchup analyst:\n"
            f"---\n{deck_context}\n---\n\n"
            f"Here is the matchup analysis that was generated:\n"
            f"Win%: {preview.get('player_win_pct')}% for player\n"
            f"Win reasoning: {preview.get('win_reasoning')}\n"
            f"Matchup label: {preview.get('matchup_label')}\n"
            f"Single elixir: {preview.get('single_elixir')}\n"
            f"Double/triple elixir: {preview.get('double_elixir')}"
            f"{cal_line}\n\n"
            "Critique this analysis. What is wrong, inaccurate, or importantly missing?"
        )
        response = await client.messages.create(
            model="claude-opus-4-6",
            max_tokens=600,
            system=SELF_CRITIQUE_PROMPT,
            messages=[{"role": "user", "content": critique_message}],
        )
        critique_text = next(
            (block.text.strip() for block in response.content if block.type == "text"),
            "",
        )
        if critique_text:
            await save_matchup_feedback(
                player_deck, opp_deck, critique_text, source="opus_critique"
            )
    except Exception:  # noqa: BLE001
        pass  # best-effort; never surface background failures to the user


class MetaTrendData(BaseModel):
    archetypes: list[dict]  # [{"name": str, "win_rate": float, "usage": float, "trend": float}]
    season: int
    trophy_range: str


async def _build_card_cache() -> None:  # noqa: PLR0912, PLR0915
    """
    Merge card data from four sources into _card_cache:
      1. royaleapi.github.io/cr-api-data/json/cards.json              → descriptions
      2. royaleapi.github.io/cr-api-data/json/cards_stats_characters.json → targeting, HP, dmg, hit_speed, spawn
      3. royaleapi.github.io/cr-api-data/json/cards_stats_building.json   → building HP, spawn
      4. royaleapi.github.io/cr-api-data/json/cards_stats_projectile.json → spell AoE, dmg
      5. api.clashroyale.com/v1/cards                                 → evo/hero icon URLs
    """
    import asyncio  # noqa: PLC0415

    global _card_cache, _evo_capable, _hero_capable  # noqa: PLW0602, PLW0603

    # ── Fetch all sources concurrently ────────────────────────────────────────
    results = await asyncio.gather(
        fetch_royaleapi_card_descriptions(),
        fetch_royaleapi_troop_stats(),
        fetch_royaleapi_building_stats(),
        fetch_royaleapi_projectile_stats(),
        fetch_cards(),
        return_exceptions=True,
    )
    descs_raw, troops_raw, buildings_raw, projs_raw, cr_cards_raw = results

    # ── 1. Seed cache from cards.json (names + descriptions) ─────────────────
    sc_key_to_name: dict[str, str] = {}
    if not isinstance(descs_raw, Exception):
        for c in descs_raw:
            name = c.get("name")
            if not name:
                continue
            sc_key_to_name[c.get("sc_key", "")] = name
            _card_cache[name] = {
                "elixir": c.get("elixir"),
                "rarity": c.get("rarity", ""),
                "description": c.get("description", ""),
                "type": c.get("type", ""),
                "attacks_air": None,
                "attacks_ground": None,
                "is_air_unit": False,
                "targets_buildings_only": False,
                "hp_max": None,
                "damage_max": None,
                "hit_speed_ms": None,
                "spawn_character": None,  # internal name of spawned unit
                "spawn_attacks_air": None,  # does the spawned unit hit air?
                "spawn_attacks_ground": None,
                "spawn_is_air": None,
            }

    # ── 2. Build spawn-unit targeting lookup from troop stats ─────────────────
    # internal_name → {attacks_air, attacks_ground, is_air}
    spawn_targeting: dict[str, dict] = {}
    if not isinstance(troops_raw, Exception):
        for t in troops_raw:
            internal = t.get("name", "")
            if internal:
                spawn_targeting[internal] = {
                    "attacks_air": t.get("attacks_air", False),
                    "attacks_ground": t.get("attacks_ground", True),
                    "is_air": (t.get("flying_height") or 0) > 0,
                }

    # ── 3. Merge troop stats (targeting, HP, damage, hit_speed, spawn) ────────
    def _apply_unit_stats(name: str, t: dict) -> None:
        if name not in _card_cache:
            return
        hp_arr = t.get("hitpoints_per_level") or []
        dmg_arr = t.get("damage_per_level") or []
        spawn_char = t.get("spawn_character") or t.get("death_spawn_character")
        spawn_tgt = spawn_targeting.get(spawn_char, {}) if spawn_char else {}
        _card_cache[name].update(
            {
                "attacks_air": t.get("attacks_air", False),
                "attacks_ground": t.get("attacks_ground", True),
                "is_air_unit": (t.get("flying_height") or 0) > 0,
                "targets_buildings_only": t.get("target_only_buildings", False),
                "hp_max": hp_arr[-1] if hp_arr else None,
                "damage_max": dmg_arr[-1] if dmg_arr else None,
                "hit_speed_ms": t.get("hit_speed") or None,
                "spawn_character": spawn_char,
                "spawn_attacks_air": spawn_tgt.get("attacks_air"),
                "spawn_attacks_ground": spawn_tgt.get("attacks_ground"),
                "spawn_is_air": spawn_tgt.get("is_air"),
            }
        )

    if not isinstance(troops_raw, Exception):
        # Use first match per display name to avoid overwriting with duplicates
        seen: set[str] = set()
        for t in troops_raw:
            name = t.get("name_en") or t.get("name")
            if name and name not in seen:
                _apply_unit_stats(name, t)
                seen.add(name)

    # ── 4. Merge building stats ────────────────────────────────────────────────
    if not isinstance(buildings_raw, Exception):
        seen_b: set[str] = set()
        for b in buildings_raw:
            name = b.get("name_en") or b.get("name")
            if not name or name in seen_b:
                continue
            seen_b.add(name)
            if name not in _card_cache:
                continue
            _apply_unit_stats(name, b)

    # ── 5. Merge spell/projectile stats ───────────────────────────────────────
    if not isinstance(projs_raw, Exception):
        for p in projs_raw:
            proj_name = p.get("name", "")
            base_sc = proj_name.removesuffix("Spell")
            display = sc_key_to_name.get(base_sc)
            if not display or display not in _card_cache:
                continue
            dmg_arr = p.get("damage_per_level") or []
            _card_cache[display].update(
                {
                    "attacks_air": p.get("aoe_to_air", False),
                    "attacks_ground": p.get("aoe_to_ground", False),
                    "is_air_unit": False,
                    "damage_max": dmg_arr[-1] if dmg_arr else None,
                }
            )

    # ── 6. CR API: evo/hero icon detection + authoritative elixir costs ──────
    if not isinstance(cr_cards_raw, Exception):
        for c in cr_cards_raw:
            name = c.get("name")
            if not name:
                continue
            icon = c.get("iconUrls", {})
            if icon.get("evolutionMedium"):
                _evo_capable.add(name)
            if icon.get("heroMedium"):
                _hero_capable.add(name)
            # CR API elixirCost is always current — override community data
            elixir_cost = c.get("elixirCost")
            if elixir_cost and name in _card_cache:
                _card_cache[name]["elixir"] = elixir_cost


LIQUIPEDIA_BASE = "https://liquipedia.net/clashroyale"
ABILITY_KEYWORDS = ("Champion Ability", "Ability", "Evolution", "Hero Ability", "Evo Trait")


async def _extract_ability_from_html(html: str) -> str:
    """Strip HTML tags and extract the first ability-related snippet."""
    import re  # noqa: PLC0415

    clean = re.sub(r"<[^>]+>", " ", html)
    clean = re.sub(r"\s+", " ", clean)
    for keyword in ABILITY_KEYWORDS:
        idx = clean.find(keyword)
        if idx != -1:
            return clean[idx : idx + 300].strip()
    return ""


async def _fetch_ability_description(card_name: str) -> str:
    """
    Fetch the evo trait or hero/champion ability description.
    Tries sources in order:
      1. Fandom CR wiki  (https://clashroyale.fandom.com/wiki/<Name>)
      2. Liquipedia      (https://liquipedia.net/clashroyale/<Name>_Evolution or <Name>)
    Returns a concise verified description, or an empty string on failure.
    Caches results to avoid repeat fetches per server lifetime.
    """
    if card_name in _ability_cache:
        return _ability_cache[card_name]

    slug = card_name.replace(" ", "_")

    # Sources to try in order:
    # 1. Liquipedia evo-specific page (most reliable, accessible server-side)
    # 2. Liquipedia base card page
    # 3. Fandom CR wiki (frequently returns 403 but worth trying)
    # Note: royaleapi.com returns 403 for all server-side requests regardless of UA
    sources = [
        f"{LIQUIPEDIA_BASE}/{slug}_Evolution",
        f"{LIQUIPEDIA_BASE}/{slug}",
        f"{WIKI_BASE}/{slug}",
    ]

    async with httpx.AsyncClient(timeout=WIKI_TIMEOUT) as client:  # noqa: F821
        for url in sources:
            try:
                r = await client.get(url, follow_redirects=True)
                if r.status_code != HTTP_STATUS_OK:
                    continue
                desc = await _extract_ability_from_html(r.text)
                if desc:
                    _ability_cache[card_name] = desc
                    return desc
            except Exception:  # noqa: BLE001
                continue

    _ability_cache[card_name] = ""
    return ""


async def _fetch_abilities_for_deck(
    card_names: list[str],
    evo_set: list[str],
    hero_set: list[str],
) -> dict[str, str]:
    """Fetch ability descriptions for all evo/hero cards in a deck concurrently."""
    import asyncio  # noqa: PLC0415

    targets = [c for c in card_names if c in evo_set or c in hero_set]
    if not targets:
        return {}
    results = await asyncio.gather(
        *[_fetch_ability_description(c) for c in targets], return_exceptions=True
    )
    return {
        name: desc
        for name, desc in zip(targets, results, strict=False)
        if isinstance(desc, str) and desc
    }


# ─── Routes ────────────────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    return {"status": "healthy", "model": "claude-sonnet-4-6", "version": "0.1.0"}


@app.post("/trends/analyze")
async def analyze_meta_trends(data: MetaTrendData):
    """Analyze meta trends using extended thinking for deeper insight."""

    trend_context = f"""
    Season {data.season} Meta Data — Trophy Range: {data.trophy_range}

    Archetype Performance:
    {json.dumps(data.archetypes, indent=2)}

    Please analyze the current meta state and provide:
    1. Which archetypes are dominant and why
    2. Rising threats players need to prepare for
    3. What deck adjustments are recommended
    4. Meta stability score (0-100)
    5. The single most important insight for competitive players
    """

    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=3000,
        thinking={"type": "enabled", "budget_tokens": 2000},
        system=META_ANALYST_PROMPT,
        messages=[{"role": "user", "content": trend_context}],
    )

    # Extract thinking + response
    thinking_text = ""
    response_text = ""
    for block in response.content:
        if block.type == "thinking":
            thinking_text = block.thinking
        elif block.type == "text":
            response_text = block.text

    return {
        "status": "success",
        "analysis": response_text,
        "reasoning_preview": (thinking_text[:REASONING_PREVIEW_MAX] + "...")
        if len(thinking_text) > REASONING_PREVIEW_MAX
        else thinking_text,
        "tokens_used": response.usage.input_tokens + response.usage.output_tokens,
        "model": response.model,
    }


def _classify_card_variants(cards: list[str], img_urls: list[str]) -> tuple[list[str], list[str]]:
    """Return (evo_cards, hero_cards) detected from CDN image URL paths."""
    evo_cards = []
    hero_cards = []
    for name, url in zip(cards, img_urls, strict=False):
        if "/cardheroes/" in url:
            hero_cards.append(name)
        elif "/cardevolutions/" in url:
            evo_cards.append(name)
    return evo_cards, hero_cards


def _fmt_deck_with_meta(
    cards: list[str],
    levels: dict[str, int],
    card_meta: dict[str, dict],
    evo_cards: list[str],
    hero_cards: list[str],
) -> str:
    """Format a deck as a readable string with elixir costs and variant tags."""
    parts = []
    for c in cards:
        meta = card_meta.get(c, {})
        elixir = meta.get("elixir")
        elixir_str = f"{elixir}e" if elixir else "?e"
        lvl = levels.get(c)
        lvl_str = f" Lv{lvl}" if lvl else ""
        tag = " [HERO]" if c in hero_cards else " [EVO]" if c in evo_cards else ""
        parts.append(f"{c} ({elixir_str}{lvl_str}{tag})")
    return ", ".join(parts)


MATCHUP_JSON_SCHEMA = """{
  "player_win_pct": <integer 0-100>,
  "win_reasoning": "<2 sentences: archetypes + structural elixir advantage + key card interaction>",
  "matchup_label": "<archetype vs archetype — one-word advantage>",
  "single_elixir": "<2-3 sentences: correct opener, expected opponent response, elixir position heading into double>",
  "double_elixir": "<2-3 sentences: who has structural advantage, how to execute win condition, whether chip-for-elixir is correct>"
}"""

CUSTOM_MODEL_TIMEOUT = 180.0  # seconds — maximum a user will wait for local model


def _is_ollama(base_url: str) -> bool:
    """Return True if the base URL looks like a local/remote Ollama instance."""
    from urllib.parse import urlparse  # noqa: PLC0415

    try:
        return urlparse(base_url).port == 11434  # noqa: PLR2004
    except Exception:
        return False


def _ollama_host(base_url: str) -> str:
    """Extract scheme://host:port from a potentially /v1-suffixed Ollama URL."""
    from urllib.parse import urlparse  # noqa: PLC0415

    p = urlparse(base_url)
    return f"{p.scheme}://{p.hostname}:{p.port}"


async def _call_custom_model(
    llm_config: "LLMConfig", system_prompt: str, user_message: str
) -> dict:
    """Call a user-supplied LLM endpoint and return a parsed matchup preview dict.

    Routes to the native Ollama client (think=False) when the endpoint is an
    Ollama instance (port 11434), otherwise falls back to the generic
    OpenAI-compatible httpx path for OpenRouter, LM Studio, etc.

    Args:
        llm_config: User-supplied endpoint, key, and model name.
        system_prompt: System instructions (MATCHUP_PREVIEW_PROMPT).
        user_message: Deck context block passed as the user turn.

    Returns:
        Parsed matchup preview dict with the five required keys.

    Raises:
        HTTPException: On network error, non-2xx status, or JSON parse failure.
    """
    json_instruction = (
        "\n\nReturn ONLY a JSON object — no markdown fences, no prose, no explanation. "
        f"Schema:\n{MATCHUP_JSON_SCHEMA}"
    )
    messages = [
        {"role": "system", "content": system_prompt + json_instruction},
        {"role": "user", "content": user_message},
    ]

    if _is_ollama(llm_config.base_url):
        raw_text = await _call_ollama(llm_config, messages)
    else:
        raw_text = await _call_openai_compat(llm_config, messages)

    return _parse_llm_json(raw_text)


async def _call_ollama(llm_config: "LLMConfig", messages: list[dict]) -> str:
    """Call Ollama's native API with think=False to skip chain-of-thought output."""
    import ollama as _ollama  # noqa: PLC0415

    client = _ollama.AsyncClient(
        host=_ollama_host(llm_config.base_url),
        timeout=CUSTOM_MODEL_TIMEOUT,
    )
    try:
        resp = await client.chat(
            model=llm_config.model,
            messages=messages,
            think=False,
            format="json",  # forces JSON-only output, suppresses <think> preamble
            options={"temperature": 0.6},
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not reach Ollama endpoint: {exc}",
        ) from exc

    return resp.message.content or ""


async def _call_openai_compat(llm_config: "LLMConfig", messages: list[dict]) -> str:
    """Call any OpenAI-compatible endpoint (OpenRouter, LM Studio, etc.) via httpx."""
    import httpx as _httpx  # noqa: PLC0415

    payload = {
        "model": llm_config.model,
        "messages": messages,
        "max_tokens": 4096,
        "temperature": 0.6,
    }
    base = llm_config.base_url.rstrip("/")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {llm_config.api_key}",
    }

    try:
        async with _httpx.AsyncClient(timeout=CUSTOM_MODEL_TIMEOUT) as http:
            resp = await http.post(f"{base}/chat/completions", json=payload, headers=headers)
    except _httpx.RequestError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not reach custom model endpoint: {exc}",
        ) from exc

    if resp.status_code != HTTP_STATUS_OK:
        raise HTTPException(
            status_code=502,
            detail=f"Custom model returned HTTP {resp.status_code}: {resp.text[:300]}",
        )

    try:
        data = resp.json()
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Custom model returned non-JSON response: {resp.text[:200]}",
        ) from exc

    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Unexpected response structure from custom model: {str(data)[:200]}",
        ) from exc


def _parse_llm_json(raw_text: str) -> dict:
    """Extract and validate a matchup preview JSON object from raw LLM output.

    Handles thinking-model preamble (<think> blocks, chat template tokens),
    markdown fences, and stray prose that some models emit before the JSON.
    """
    stripped = raw_text.strip()

    # Strip Qwen/Ollama chat-template tokens that leak into content
    stripped = stripped.removeprefix("<|im_start|>assistant").strip()
    stripped = stripped.removeprefix("<|im_start|>").strip()

    # Strip <think>…</think> reasoning blocks (fallback when think=False is ignored)
    if "<think>" in stripped and "</think>" in stripped:
        stripped = stripped[stripped.rfind("</think>") + len("</think>") :].strip()
    elif "<think>" in stripped:
        # Model started thinking but was cut off — nothing usable after this
        raise HTTPException(
            status_code=502,
            detail="Custom model returned only a thinking block (no JSON output). "
            "Try reducing the prompt length or switching to a non-thinking model.",
        )

    # Strip markdown fences
    if stripped.startswith("```"):
        parts = stripped.split("```")
        stripped = parts[1] if len(parts) > 1 else stripped
        stripped = stripped.removeprefix("json").strip()
        if "```" in stripped:
            stripped = stripped[: stripped.rfind("```")]

    # Find first { if preamble text slipped through
    if stripped and not stripped.startswith("{"):
        brace = stripped.find("{")
        if brace != -1:
            stripped = stripped[brace:]

    try:
        preview = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Custom model did not return valid JSON: {exc} — raw: {raw_text[:300]}",
        ) from exc

    required = {
        "player_win_pct",
        "win_reasoning",
        "matchup_label",
        "single_elixir",
        "double_elixir",
    }
    missing = required - preview.keys()
    if missing:
        raise HTTPException(
            status_code=502,
            detail=f"Custom model response missing fields: {missing}. Got: {list(preview.keys())}",
        )

    preview["player_win_pct"] = max(0, min(100, int(preview["player_win_pct"])))
    return preview


@app.post("/matchup/preview")
async def preview_matchup(req: MatchupRequest, background_tasks: BackgroundTasks):  # noqa: PLR0912, PLR0915
    """Pre-battle matchup analysis: win probability, elixir phase shifts, key strategy."""
    global _card_cache, _evo_capable, _hero_capable  # noqa: PLW0602, PLW0603

    # ── Populate card stats cache (royaleapi.github.io + CR API) ─────────────
    if not _card_cache:
        try:  # noqa: SIM105
            await _build_card_cache()
        except Exception:  # noqa: BLE001
            pass  # proceed with empty cache; card data will be omitted from context

    # ── Detect evo / hero variants from image URLs, cross-checked against API ─
    # Only tag a card as [EVO]/[HERO] if the CR API confirms that variant exists.
    # This prevents Claude from hallucinating evolutions that don't exist in-game.
    p_evos_raw, p_heroes_raw = _classify_card_variants(req.player_deck, req.player_deck_imgs)
    o_evos_raw, o_heroes_raw = _classify_card_variants(req.opp_deck, req.opp_deck_imgs)

    # If we have API data, filter to confirmed variants; otherwise trust URL detection
    if _evo_capable or _hero_capable:
        p_evos = [c for c in p_evos_raw if c in _evo_capable]
        p_heroes = [c for c in p_heroes_raw if c in _hero_capable]
        o_evos = [c for c in o_evos_raw if c in _evo_capable]
        o_heroes = [c for c in o_heroes_raw if c in _hero_capable]
    else:
        p_evos, p_heroes = p_evos_raw, p_heroes_raw
        o_evos, o_heroes = o_evos_raw, o_heroes_raw

    p_deck_str = _fmt_deck_with_meta(
        req.player_deck, req.player_card_levels, _card_cache, p_evos, p_heroes
    )
    o_deck_str = _fmt_deck_with_meta(
        req.opp_deck, req.opp_card_levels, _card_cache, o_evos, o_heroes
    )

    # ── Card data section (targeting, HP, damage, description) ───────────────
    all_deck_cards = dict.fromkeys(req.player_deck + req.opp_deck)
    card_data_lines = []
    for name in all_deck_cards:
        meta = _card_cache.get(name, {})
        stat_parts = []

        # Elixir cost
        elixir = meta.get("elixir")
        if elixir:
            stat_parts.append(f"{elixir}e")

        # Targeting — derived from royaleapi data; None means data unavailable
        attacks_air = meta.get("attacks_air")
        attacks_ground = meta.get("attacks_ground")
        is_air = meta.get("is_air_unit", False)
        buildings_only = meta.get("targets_buildings_only", False)

        if is_air:
            stat_parts.append("AIR unit")
        if buildings_only:
            stat_parts.append("targets buildings only")
        if attacks_air is not None and attacks_ground is not None:
            if attacks_air and attacks_ground:
                stat_parts.append("hits air+ground")
            elif attacks_ground and not attacks_air:
                stat_parts.append("GROUND ONLY — cannot hit air")
            elif attacks_air and not attacks_ground:
                stat_parts.append("hits air only")
        elif attacks_air is None:
            stat_parts.append("targeting: unknown")

        hp = meta.get("hp_max")
        if hp:
            stat_parts.append(f"HP ~{hp:,}")

        dmg = meta.get("damage_max")
        if dmg:
            stat_parts.append(f"dmg ~{dmg:,}/hit")

        hit_ms = meta.get("hit_speed_ms")
        if (
            hit_ms and hit_ms < NON_ATTACKING_HIT_SPEED_MS
        ):  # 10000 = placeholder for non-attacking buildings
            stat_parts.append(f"hit speed {hit_ms / 1000:.1f}s")

        # Spawn mechanics — crucial for buildings like Goblin Hut
        spawn = meta.get("spawn_character")
        if spawn:
            s_air = meta.get("spawn_attacks_air")
            s_gnd = meta.get("spawn_attacks_ground")
            s_is_air = meta.get("spawn_is_air")
            spawn_tgt = ""
            if s_air and s_gnd:
                spawn_tgt = "spawned units hit air+ground"
            elif s_gnd and not s_air:
                spawn_tgt = "spawned units hit ground only"
            elif s_air and not s_gnd:
                spawn_tgt = "spawned units hit air only"
            if s_is_air:
                spawn_tgt += " (AIR units)"
            stat_parts.append(f"spawns {spawn} — {spawn_tgt}" if spawn_tgt else f"spawns {spawn}")

        stats_str = ", ".join(stat_parts) if stat_parts else "no stat data"
        desc = meta.get("description", "").strip()
        desc_str = (
            f'\n    VERIFIED DESCRIPTION: "{desc}"'
            if desc
            else "\n    VERIFIED DESCRIPTION: (none — only use stat data above)"
        )

        line = f"- {name}: {stats_str}{desc_str}"
        card_data_lines.append(line)

    card_data_block = (
        "\n\nVERIFIED CARD DATA (source: royaleapi.github.io + CR API):\n"
        "Use ONLY the stats and descriptions below when making any claim about card mechanics, "
        "elixir cost, targeting, or abilities. Never substitute your training knowledge — it is wrong.\n"
        + "\n".join(card_data_lines)
    )

    # ── Evo/hero context ──────────────────────────────────────────────────────
    all_evo_cards = list(dict.fromkeys(p_evos + o_evos))
    all_hero_cards = list(dict.fromkeys(p_heroes + o_heroes))
    all_evos_labeled = [f"{c} (player)" for c in p_evos] + [f"{c} (opponent)" for c in o_evos]
    all_heroes_labeled = [f"{c} (player)" for c in p_heroes] + [f"{c} (opponent)" for c in o_heroes]

    if all_evo_cards or all_hero_cards:
        # Fetch verified ability descriptions from CR wiki concurrently
        all_variant_cards = all_evo_cards + all_hero_cards
        ability_descs = await _fetch_abilities_for_deck(
            all_variant_cards, all_evo_cards, all_hero_cards
        )

        evo_lines = []
        if all_evos_labeled:
            evo_lines.append(f"  Evolutions in use: {', '.join(all_evos_labeled)}")
        if all_heroes_labeled:
            evo_lines.append(f"  Heroes/Champions in use: {', '.join(all_heroes_labeled)}")
        evo_hero_note = "\n\nEvo/hero cards confirmed from CR API data:\n" + "\n".join(evo_lines)

        if ability_descs:
            evo_hero_note += (
                "\n\nVERIFIED ABILITY DESCRIPTIONS (sourced from CR wiki — use ONLY these, "
                "never your training knowledge, when describing what these cards do):\n"
            )
            for card, desc in ability_descs.items():
                variant = "EVO" if card in all_evo_cards else "HERO/CHAMPION"
                evo_hero_note += f"  [{variant}] {card}: {desc}\n"
        else:
            evo_hero_note += (
                "\n\nAbility descriptions could not be fetched for these cards. "
                "Do NOT describe their evo/hero mechanics — only note their presence "
                "and that their variant makes them stronger than the base card."
            )
    else:
        evo_hero_note = (
            "\n\nNo evolution or hero card variants are present in either deck. "
            "Do NOT reference any evolutions or heroes in your analysis."
        )

    if _evo_capable:
        evo_hero_note += (
            f"\n\nComplete list of cards with evolutions (CR API): "
            f"{', '.join(sorted(_evo_capable))}. "
            "Do not reference an evolution for any card not on this list."
        )
    if _hero_capable:
        evo_hero_note += (
            f"\n\nComplete list of cards with hero variants (CR API): "
            f"{', '.join(sorted(_hero_capable))}. "
            "Do not reference a hero variant for any card not on this list."
        )

    player_card_list = ", ".join(req.player_deck)
    opp_card_list = ", ".join(req.opp_deck)

    # Infer archetype from win-condition cards when not supplied by the client

    def _infer_archetype(cards: list[str]) -> str:  # noqa: PLR0911, PLR0912
        card_set = {c.lower() for c in cards}
        if "graveyard" in card_set:
            return "Graveyard Poison" if "poison" in card_set else "Graveyard Control"
        if "lava hound" in card_set and "balloon" in card_set:
            return "LavaLoon"
        if "lava hound" in card_set:
            return "Lava Hound Beatdown"
        if "x-bow" in card_set:
            return "X-Bow Siege"
        if "mortar" in card_set and "miner" in card_set:
            return "Mortar Miner"
        if "mortar" in card_set:
            return "Mortar Bait"
        if "goblin drill" in card_set and any(b in card_set for b in ("goblin barrel", "princess")):
            return "Goblin Drill Bait"
        if "goblin drill" in card_set:
            return "Goblin Drill Cycle"
        if "miner" in card_set and "poison" in card_set:
            return "Miner Poison"
        if "miner" in card_set and "wall breakers" in card_set:
            return "Miner Wall Breakers"
        if "miner" in card_set and "balloon" in card_set:
            return "Miner Balloon"
        if "goblin barrel" in card_set:
            return "Log Bait"
        if "hog rider" in card_set:
            return "Hog Cycle"
        if "p.e.k.k.a" in card_set:
            return "P.E.K.K.A Bridge Spam"
        if "royal giant" in card_set:
            return "Royal Giant"
        if "electro giant" in card_set:
            return "Electro Giant"
        if "golem" in card_set:
            return "Golem Beatdown"
        if "balloon" in card_set:
            return "Balloon Cycle"
        if "wall breakers" in card_set:
            return "Wall Breakers Cycle"
        if "royal ghost" in card_set:
            return "Royal Ghost Cycle"
        if "suspicious bush" in card_set:
            return "Suspicious Bush Cycle"
        return "Unknown"

    calibration = await compute_matchup_win_rate(req.player_deck, req.opp_deck)

    calibration_block = ""
    if calibration:
        calibration_block = (
            f"\n\nEMPIRICAL WIN RATE DATA ({calibration['sample_size']} real battles "
            f"with similar deck compositions in this database):\n"
            f"Decks like the player's win approximately {calibration['win_pct']}% of the time "
            f"in this matchup style. Your win% estimate should stay within "
            f"{CALIBRATION_WIN_PCT_TOLERANCE} percentage points of this figure unless a specific "
            f"structural factor (evo advantage, card level gap, matchup-warping mechanic) clearly "
            f"explains the divergence — if it does, state the reason explicitly in win_reasoning."
        )

    deck_context = (
        f"EXACT CARDS IN PLAYER DECK (8 cards, no others exist): {player_card_list}\n"
        f"EXACT CARDS IN OPPONENT DECK (8 cards, no others exist): {opp_card_list}\n\n"
        f"Player deck (with elixir/level/variant): {p_deck_str}\n"
        f"Opponent deck (with elixir/level/variant): {o_deck_str}"
        f"{card_data_block}"
        f"{evo_hero_note}"
        f"{calibration_block}"
    )

    tools = [
        {
            "name": "generate_matchup_preview",
            "description": "Generate a structured pre-battle matchup analysis",
            "input_schema": {
                "type": "object",
                "properties": {
                    "player_win_pct": {
                        "type": "integer",
                        "description": (
                            "Player deck win % (0–100) assuming optimal play from both sides. "
                            "Opponent win % = 100 minus this value. "
                            "50 is valid for genuinely even matchups."
                        ),
                    },
                    "win_reasoning": {
                        "type": "string",
                        "description": (
                            "2 sentences: name both archetypes, state the structural elixir "
                            "advantage one holds (cycle speed, counter cost, air coverage), "
                            "and the one card interaction that decides the %. "
                            "If [EVO]/[HERO] cards are present, state how that variant "
                            "specifically shifts the % vs the base version."
                        ),
                    },
                    "matchup_label": {
                        "type": "string",
                        "description": (
                            "Short phrase: both archetype names derived from the actual cards "
                            "listed + one-word advantage. "
                            "e.g. 'Hog 2.6 vs Lava Hound Beatdown — slight cycle favour'. "
                            "Never use an archetype name that includes cards not in the deck."
                        ),
                    },
                    "single_elixir": {
                        "type": "string",
                        "description": (
                            "2–3 sentences. What is the correct opener and why. "
                            "What opponent response to expect and how to answer it. "
                            "End with: passive defence, scout with cheap cards, or apply pressure "
                            "— and what elixir position that creates for double elixir."
                        ),
                    },
                    "double_elixir": {
                        "type": "string",
                        "description": (
                            "2–3 sentences on double elixir. Who has structural advantage and why. "
                            "Name which cards can realistically be stacked after defending "
                            "each opponent rotation — account for simultaneous spending. "
                            "State whether accepting chip damage to build elixir is correct. "
                            "If triple elixir changes the dynamic meaningfully (e.g. the slower "
                            "deck suddenly wins the all-in, or tower trading becomes correct), "
                            "add 1–2 sentences on that — otherwise omit it."
                        ),
                    },
                },
                "required": [
                    "player_win_pct",
                    "win_reasoning",
                    "matchup_label",
                    "single_elixir",
                    "double_elixir",
                ],
            },
        }
    ]

    # ── Route to user-configured model or backend default ───────────────────────
    if req.llm_config:
        preview = await _call_custom_model(req.llm_config, MATCHUP_PREVIEW_PROMPT, deck_context)
        return {
            "status": "success",
            "preview": preview,
            "tokens_used": 0,
            "model": f"{req.llm_config.model} (custom)",
        }

    try:
        response = await client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1200,
            system=MATCHUP_PREVIEW_PROMPT,
            tools=tools,
            tool_choice={"type": "tool", "name": "generate_matchup_preview"},
            messages=[{"role": "user", "content": deck_context}],
        )
    except anthropic.APIStatusError as exc:
        if exc.status_code == HTTP_STATUS_OVERLOADED:
            raise HTTPException(
                status_code=503,
                detail="Anthropic's servers are overloaded right now — try again in a few seconds.",
            ) from exc
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc

    for block in response.content:
        if block.type == "tool_use":
            preview = block.input
            preview["player_win_pct"] = max(0, min(100, int(preview["player_win_pct"])))
            tokens = response.usage.input_tokens + response.usage.output_tokens
            # Fire opus self-critique in the background — zero latency cost to the user
            background_tasks.add_task(
                run_opus_critique,
                req.player_deck,
                req.opp_deck,
                preview,
                deck_context,
                calibration,
            )
            return {
                "status": "success",
                "preview": preview,
                "tokens_used": tokens,
                "model": response.model,
            }

    raise HTTPException(status_code=500, detail="Failed to generate matchup preview")


@app.post("/matchup/feedback")
async def submit_matchup_feedback(req: MatchupFeedbackRequest):
    """Persist user feedback to SQLite. Retrieved via fuzzy similarity on next analysis."""
    text = req.feedback.strip()
    if not text:
        return {"status": "ok"}
    await save_matchup_feedback(req.player_deck, req.opp_deck, text, source="human")
    return {"status": "ok"}


MIN_FEEDBACK_FOR_REFINEMENT = 2  # minimum entries needed to find patterns


@app.post("/admin/refine-prompt")
async def refine_prompt():
    """
    Analyse all stored matchup feedback with claude-opus-4-6 and return
    concrete suggested rule additions/changes to MATCHUP_PREVIEW_PROMPT.
    Returns structured suggestions for human review — nothing is auto-applied.
    """
    all_feedback = await get_all_matchup_feedback()
    if len(all_feedback) < MIN_FEEDBACK_FOR_REFINEMENT:
        return {
            "status": "insufficient_data",
            "feedback_count": len(all_feedback),
            "minimum_required": MIN_FEEDBACK_FOR_REFINEMENT,
            "message": (
                f"Need at least {MIN_FEEDBACK_FOR_REFINEMENT} feedback entries to identify "
                f"patterns. Currently have {len(all_feedback)}."
            ),
        }

    # Format feedback entries with matchup context
    feedback_lines = []
    for i, entry in enumerate(all_feedback, 1):
        p = ", ".join(entry["player_deck"])
        o = ", ".join(entry["opp_deck"])
        feedback_lines.append(
            f"[{i}] Matchup — Player: {p} vs Opponent: {o}\n    Feedback: {entry['feedback']}"
        )
    feedback_block = "\n\n".join(feedback_lines)

    user_message = f"""Here is the current MATCHUP_PREVIEW_PROMPT:

---
{MATCHUP_PREVIEW_PROMPT}
---

Here are {len(all_feedback)} user feedback entries collected from real matchup analyses:

{feedback_block}

Analyse these feedback entries against the current prompt. Identify systematic patterns, \
draft concrete rule improvements, and assess the biggest gap between this prompt and \
truly top-player-level analysis."""

    refinement_tool = {
        "name": "generate_prompt_refinements",
        "description": "Structured prompt improvement suggestions based on feedback analysis",
        "input_schema": {
            "type": "object",
            "properties": {
                "patterns": {
                    "type": "array",
                    "description": "Systematic errors or gaps found across multiple feedback entries",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {
                                "type": "string",
                                "description": "Short name for this pattern (e.g. 'Elixir trade direction inversion')",
                            },
                            "description": {
                                "type": "string",
                                "description": "What systematic error this pattern represents and how often it appears",
                            },
                            "suggested_rule": {
                                "type": "string",
                                "description": "Exact rule text to add to the prompt — specific, actionable, ready to paste in",
                            },
                            "target_section": {
                                "type": "string",
                                "description": "Which section of MATCHUP_PREVIEW_PROMPT to add this to",
                            },
                            "supporting_feedback_indices": {
                                "type": "array",
                                "items": {"type": "integer"},
                                "description": "1-based indices of the feedback entries that support this pattern",
                            },
                            "priority": {
                                "type": "string",
                                "enum": ["critical", "high", "medium"],
                                "description": "How much this would improve analysis quality",
                            },
                        },
                        "required": [
                            "title",
                            "description",
                            "suggested_rule",
                            "target_section",
                            "supporting_feedback_indices",
                            "priority",
                        ],
                    },
                },
                "unreliable_feedback_indices": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "1-based indices of feedback entries that appear to contradict card mechanics or are likely user error",
                },
                "rules_working_well": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Existing prompt rules that are clearly doing their job — preserve these",
                },
                "biggest_gap": {
                    "type": "string",
                    "description": "The single most impactful improvement needed to reach top-player-level analysis",
                },
                "overall_assessment": {
                    "type": "string",
                    "description": "Honest overall assessment of where the prompt stands and the path to world-class quality",
                },
            },
            "required": [
                "patterns",
                "unreliable_feedback_indices",
                "rules_working_well",
                "biggest_gap",
                "overall_assessment",
            ],
        },
    }

    try:
        response = await client.messages.create(
            model="claude-opus-4-6",
            max_tokens=4000,
            system=PROMPT_REFINER_PROMPT,
            tools=[refinement_tool],
            tool_choice={"type": "tool", "name": "generate_prompt_refinements"},
            messages=[{"role": "user", "content": user_message}],
        )
    except anthropic.APIStatusError as exc:
        if exc.status_code == HTTP_STATUS_OVERLOADED:
            raise HTTPException(
                status_code=503,
                detail="Anthropic's servers are overloaded right now — try again in a few seconds.",
            ) from exc
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc

    for block in response.content:
        if block.type == "tool_use":
            result = block.input
            tokens = response.usage.input_tokens + response.usage.output_tokens
            return {
                "status": "success",
                "feedback_count": len(all_feedback),
                "model": response.model,
                "tokens_used": tokens,
                "refinements": result,
            }

    raise HTTPException(status_code=500, detail="Failed to generate refinements")


GAME_MODE_LABELS = {
    "path_of_legends": "Path of Legends",
    "trophy_road": "Trophy Road",
    "grand_challenge": "Grand Challenge",
    "classic_challenge": "Classic Challenge",
    "friendly": "Friendly Battle",
}

DECK_ANALYST_PROMPT = """You are an elite Clash Royale deck analyst with encyclopedic knowledge \
of every card, archetype, win rate pattern, and meta trend.

You will receive a deck submitted for a specific game mode, plus optional context derived from \
the player's own battle history (per-card win rates and the most common opposing cards they face).

Your analysis must:
- Identify the archetype and compare it to high-performing decks in the same niche
- Reference real deck archetypes and usage patterns: e.g. Hog 2.6 averages ~3.3 elixir and \
  runs at ~61% win rate in PoL; Golem beatdown averages ~4.8 elixir with a lower ladder win \
  rate but higher ceiling at challenges
- Score the deck 1–10 for the given mode: 10 = tournament-proven tier-1, 9 = strong viable, \
  7–8 = solid with minor issues, 5–6 = playable but suboptimal, 1–4 = major structural flaws
- Substitution suggestions MUST name specific real cards, explain elixir cost impact, and \
  reference the meta reason (e.g. "Lightning is currently run over Fireball in Golem lists \
  because it removes Musketeer + Cannon in one spell")
- Be brutally honest — a score of 10 should be rare"""

DECK_ANALYSIS_TOOL = {
    "name": "generate_deck_report",
    "description": "Generate a structured deck analysis report",
    "input_schema": {
        "type": "object",
        "properties": {
            "deck_score": {
                "type": "integer",
                "description": "Overall deck quality 1–10 for the given game mode",
            },
            "archetype": {
                "type": "string",
                "description": "Deck archetype name, e.g. 'Hog 2.6 Cycle', 'Golem Beatdown'",
            },
            "avg_elixir": {
                "type": "number",
                "description": "Average elixir cost of the 8 cards (1 decimal place)",
            },
            "win_condition": {
                "type": "string",
                "description": "How this deck wins — name the specific win condition card(s) "
                "and the support package that enables it",
            },
            "meta_standing": {
                "type": "string",
                "description": "How this deck compares to popular/high-win-rate decks in the "
                "given mode. Reference actual meta archetypes and usage patterns.",
            },
            "strengths": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Exactly 3 specific strengths — name cards in every point",
            },
            "weaknesses": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Exactly 3 specific weaknesses or counters — name the countering "
                "cards and which popular archetypes run them",
            },
            "substitutions": {
                "type": "array",
                "description": "1–3 card swaps to improve the deck. Empty array if score >= 9.",
                "items": {
                    "type": "object",
                    "properties": {
                        "remove": {"type": "string", "description": "Card to remove"},
                        "add": {"type": "string", "description": "Card to add instead"},
                        "reason": {
                            "type": "string",
                            "description": "Why this swap improves the deck — reference "
                            "meta context, elixir cost, and synergy impact",
                        },
                    },
                    "required": ["remove", "add", "reason"],
                },
            },
        },
        "required": [
            "deck_score",
            "archetype",
            "avg_elixir",
            "win_condition",
            "meta_standing",
            "strengths",
            "weaknesses",
            "substitutions",
        ],
    },
}

MIN_BATTLES_FOR_STATS = 3  # minimum sample size to include per-card stats


def _build_card_meta_context(battles: list[dict], deck: list[str]) -> str:
    """
    Derive per-card win rates and opponent threat frequency from stored battle history.
    Returns a formatted context string to include in the Claude prompt.
    """
    card_wins: dict[str, int] = {}
    card_totals: dict[str, int] = {}
    opp_card_counts: dict[str, int] = {}

    for b in battles:
        raw_deck = b.get("player_deck", [])
        player_cards = json.loads(raw_deck) if isinstance(raw_deck, str) else raw_deck
        raw_opp = b.get("opponent_deck", [])
        opp_cards = json.loads(raw_opp) if isinstance(raw_opp, str) else raw_opp
        won = b.get("result") == "victory"

        for card in player_cards:
            card_totals[card] = card_totals.get(card, 0) + 1
            if won:
                card_wins[card] = card_wins.get(card, 0) + 1
        for card in opp_cards:
            opp_card_counts[card] = opp_card_counts.get(card, 0) + 1

    deck_stats = []
    for card in deck:
        total = card_totals.get(card, 0)
        if total >= MIN_BATTLES_FOR_STATS:
            wins = card_wins.get(card, 0)
            wr = round(wins / total * 100)
            deck_stats.append(f"{card}: {wr}% win rate ({total} battles)")

    top_threats = sorted(opp_card_counts.items(), key=lambda x: -x[1])[:8]
    threat_str = ", ".join(f"{c} ({n}×)" for c, n in top_threats)

    lines = []
    if deck_stats:
        lines.append("Player's per-card win rates from battle history:")
        lines.extend(f"  {s}" for s in deck_stats)
    if threat_str:
        lines.append(f"Most common opponent cards: {threat_str}")
    return "\n".join(lines)


@app.post("/decks/analyze")
async def analyze_deck(
    deck: list[str],
    game_mode: str = "path_of_legends",
    player_tag: str = "",
):
    """Analyze a deck using meta knowledge + player battle history context."""
    mode_label = GAME_MODE_LABELS.get(game_mode, game_mode.replace("_", " ").title())

    # Pull battle history context when player_tag is provided
    meta_context = ""
    if player_tag:
        tag = player_tag if player_tag.startswith("#") else f"#{player_tag}"
        battles = await get_recent_battles(tag, limit=100)
        meta_context = _build_card_meta_context(battles, deck)

    context_section = f"\n\nPlayer battle history context:\n{meta_context}" if meta_context else ""

    prompt = (
        f"Analyze this Clash Royale deck for {mode_label}:\n\n"
        f"Deck: {', '.join(deck)}"
        f"{context_section}"
    )

    try:
        response = await client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1200,
            system=DECK_ANALYST_PROMPT,
            tools=[DECK_ANALYSIS_TOOL],
            tool_choice={"type": "tool", "name": "generate_deck_report"},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIStatusError as exc:
        if exc.status_code == HTTP_STATUS_OVERLOADED:
            raise HTTPException(
                status_code=503,
                detail="Anthropic's servers are overloaded right now — try again in a few seconds.",
            ) from exc
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc

    for block in response.content:
        if block.type == "tool_use":
            report = block.input
            report["deck_score"] = max(1, min(10, int(report["deck_score"])))
            tokens = response.usage.input_tokens + response.usage.output_tokens
            return {
                "status": "success",
                "deck": deck,
                "report": report,
                "tokens_used": tokens,
                "model": response.model,
            }

    raise HTTPException(status_code=500, detail="Failed to generate deck report")


@app.get("/gdpr/export/{player_tag}")
async def gdpr_export(player_tag: str):
    """GDPR Art. 20 — full data export from SQLite."""
    return await export_player_data(player_tag)


@app.delete("/gdpr/erase/{player_tag}")
async def gdpr_erase(player_tag: str):
    """GDPR Art. 17 — cascade delete all personal data from SQLite."""
    await erase_player_data(player_tag)
    return {
        "player_tag": player_tag,
        "erased_at": datetime.now(UTC).isoformat(),
        "status": "complete",
        "note": "All personal data deleted from local SQLite (battles, analytics, consent, account).",
    }


@app.post("/gdpr/consent/{player_tag}")
async def gdpr_consent(
    player_tag: str, analytics: bool = False, ai_coaching: bool = True, marketing: bool = False
):
    """Record GDPR consent."""
    await save_consent(player_tag, analytics, ai_coaching, marketing)
    return {"status": "saved", "player_tag": player_tag}


@app.get("/battles/{player_tag}")
async def list_battles(player_tag: str, limit: int = 25):
    """Fetch recent battles for a player from SQLite."""
    battles = await get_recent_battles(player_tag, limit)
    return {"player_tag": player_tag, "battles": battles, "count": len(battles)}


# ─── Analytics engine endpoints ────────────────────────────────────────────────


@app.get("/analytics/{player_tag}")
async def get_player_analytics(player_tag: str):
    """
    Compute deterministic player state from battle history.
    This is what Claude receives — no raw logs sent to AI.
    """
    battles = await get_recent_battles(player_tag, limit=100)
    # Get trophies from user record
    user = await get_user(player_tag)
    trophies = user["trophies"] if user else 0

    state = compute_player_state(player_tag, trophies, battles)
    state_dict = asdict(state)

    # Cache in player_analytics table
    await save_player_analytics(player_tag, json.dumps(state_dict, default=str), len(battles))

    return {
        "status": "success",
        "player_state": state_dict,
        "battles_analyzed": len(battles),
    }


# ─── Config / health ───────────────────────────────────────────────────────────


@app.get("/config")
async def get_config():
    """Returns which API keys are configured — values never exposed."""
    return {
        "royale_api_key": bool(os.environ.get("ROYALE_API_KEY")),
        "anthropic_api_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "environment": os.environ.get("ENVIRONMENT", "development"),
    }


# ─── CR API sync ───────────────────────────────────────────────────────────────


@app.post("/sync/{player_tag}")
async def sync_player(player_tag: str):
    """
    Fetch latest profile + battle log from Clash Royale API.
    Normalises and stores results in SQLite (Tier 1 + Tier 2).
    Returns sync summary including battles_added count.
    """
    royale_key = os.environ.get("ROYALE_API_KEY", "")
    if not royale_key:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "ROYALE_API_KEY not configured",
                "setup": "Get a free key at developer.clashroyale.com → add to prototype/backend/.env",
            },
        )

    tag = player_tag if player_tag.startswith("#") else f"#{player_tag}"

    # 1. Fetch from CR API
    http_not_found, http_forbidden = 404, 403
    try:
        raw_profile = await fetch_player(tag)
        raw_battles = await fetch_battle_log(tag)
    except Exception as exc:  # noqa: BLE001
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status == http_not_found:
            raise HTTPException(status_code=404, detail=f"Player {tag} not found") from exc
        if status == http_forbidden:
            raise HTTPException(
                status_code=403, detail="Invalid or expired Royale API key"
            ) from exc
        raise HTTPException(status_code=502, detail=f"CR API error: {exc}") from exc

    # 2. Persist raw snapshots (Tier 1 — 30 day retention)
    await save_raw_snapshot(tag, "profile", json.dumps(raw_profile))
    await save_raw_snapshot(tag, "battle_log", json.dumps(raw_battles))

    # 3. Normalise + upsert player
    profile = normalise_player(raw_profile)
    await upsert_user(tag, profile["name"], profile["trophies"])

    # 4. Normalise + store battles (Tier 2 — deduped by ID)
    # globalRank is included per team entry in the CR API battle log,
    # so player_pol_rank and opponent_pol_rank come directly from normalise_battle.
    normalised_battles = [normalise_battle(raw, tag) for raw in raw_battles]
    battles_added = 0
    battles_skipped = 0
    for normalised in normalised_battles:
        if normalised is None:
            battles_skipped += 1
            continue
        try:
            await save_battle(
                normalised["id"],
                {
                    "player_tag": normalised["player_tag"],
                    "player_name": normalised.get("player_name", ""),
                    "opponent_tag": normalised.get("opponent_tag", ""),
                    "opponent_name": normalised.get("opponent_name", ""),
                    "player_deck": json.loads(normalised["player_deck"]),
                    "opponent_deck": json.loads(normalised["opponent_deck"]),
                    "player_card_levels": json.loads(normalised.get("player_card_levels", "{}")),
                    "opp_card_levels": json.loads(normalised.get("opp_card_levels", "{}")),
                    "result": normalised["result"],
                    "crowns_earned": normalised["crowns_earned"],
                    "crowns_lost": normalised["crowns_lost"],
                    "duration_seconds": normalised["duration_sec"],
                    "trophy_change": normalised["trophy_change"],
                    "player_trophies": normalised["player_trophies"],
                    "played_at": normalised["played_at"],
                    "game_mode": normalised.get("game_mode", ""),
                    "player_deck_imgs": normalised.get("player_deck_imgs", []),
                    "opp_deck_imgs": normalised.get("opp_deck_imgs", []),
                    "elixir_leaked": normalised.get("elixir_leaked", 0.0),
                    "opp_elixir_leaked": normalised.get("opp_elixir_leaked", 0.0),
                    "player_king_hp": normalised.get("player_king_hp", 0),
                    "player_princess_towers_remaining": normalised.get(
                        "player_princess_towers_remaining", 2
                    ),
                    "player_tower_damage_taken": normalised.get("player_tower_damage_taken", 0),
                    "opp_king_hp": normalised.get("opp_king_hp", 0),
                    "opp_princess_towers_remaining": normalised.get(
                        "opp_princess_towers_remaining", 2
                    ),
                    "opp_tower_damage_taken": normalised.get("opp_tower_damage_taken", 0),
                    "opponent_trophies": normalised.get("opponent_trophies", 0),
                    "player_pol_rank": normalised.get("player_pol_rank"),
                    "opponent_pol_rank": normalised.get("opponent_pol_rank"),
                },
            )
            battles_added += 1
        except Exception:  # noqa: BLE001
            battles_skipped += 1  # likely duplicate

    # 5. Recompute analytics (Tier 3)
    battles = await get_recent_battles(tag, limit=100)
    state = compute_player_state(tag, profile["trophies"], battles)
    await save_player_analytics(tag, json.dumps(asdict(state), default=str), len(battles))

    return {
        "status": "ok",
        "player_tag": tag,
        "name": profile["name"],
        "trophies": profile["trophies"],
        "pol_rank": profile.get("pol_rank"),
        "pol_trophies": profile.get("pol_trophies"),
        "pol_league": profile.get("pol_league"),
        "battles_fetched": len(raw_battles),
        "battles_added": battles_added,
        "battles_skipped": battles_skipped,
        "total_battles_stored": len(battles),
        "analytics_computed": True,
        "synced_at": datetime.now(UTC).isoformat(),
    }


# ─── Card image proxy ─────────────────────────────────────────────────────────
# Proxying through localhost bypasses CDN referrer restrictions that block
# requests from file:// pages in the browser.

import httpx as _httpx  # noqa: E402
from fastapi.responses import Response  # noqa: E402

CARD_CDN_BASE = "https://api-assets.clashroyale.com/cards/300"
CARD_CDN_EVOLUTIONS = "https://api-assets.clashroyale.com/cardevolutions/300"
CARD_CDN_ALT = "https://cdn.royaleapi.com/static/img/cards-150"
PROXY_TIMEOUT = 8


def _royale_slug(name: str) -> str:
    """Convert card name to royaleapi CDN slug."""
    overrides = {
        "p.e.k.k.a": "pekka",
        "mini p.e.k.k.a": "mini-pekka",
        "the log": "the-log",
        "x-bow": "x-bow",
    }
    lower = name.lower().strip()
    return overrides.get(lower, lower.replace(" ", "-").replace(".", "").replace("'", ""))


@app.get("/card-img")
async def proxy_card_image(url: str = Query(default=""), name: str = Query(default="")):
    """
    Proxy card images through localhost to avoid CDN referrer blocks.
    Tries the direct URL first, falls back to royaleapi CDN slug.
    """
    targets = []
    if url:
        targets.append(url)
        # When a hero art URL (cardheroes/300/) 404s — the asset may not be
        # published yet — fall back through the evolution and base CDN paths,
        # which share the same image hash as the hero URL.
        if "/cardheroes/" in url:
            img_hash = url.rsplit("/", 1)[-1]
            targets.append(f"{CARD_CDN_EVOLUTIONS}/{img_hash}")
            targets.append(f"{CARD_CDN_BASE}/{img_hash}")
        elif "/cardevolutions/" in url:
            img_hash = url.rsplit("/", 1)[-1]
            targets.append(f"{CARD_CDN_BASE}/{img_hash}")
    if name:
        targets.append(f"{CARD_CDN_ALT}/{_royale_slug(name)}.png")

    async with _httpx.AsyncClient(timeout=PROXY_TIMEOUT, follow_redirects=True) as client:
        for target in targets:
            try:
                r = await client.get(target)
                if r.status_code == 200:  # noqa: PLR2004
                    return Response(
                        content=r.content,
                        media_type=r.headers.get("content-type", "image/png"),
                        headers={"Cache-Control": "public, max-age=86400"},
                    )
            except Exception:  # noqa: BLE001
                continue

    # Transparent 1×1 pixel fallback so <img> doesn't show broken icon
    transparent_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00"
        b"\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx"
        b"\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    return Response(
        content=transparent_png,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


# ─── Serve frontend at http://localhost:8000 ───────────────────────────────────
# Mounting as catch-all so the API routes above always win.

_FRONTEND_DIR = (Path(__file__).parent / ".." / "frontend").resolve()
_INDEX = _FRONTEND_DIR / "index.html"


@app.get("/")
async def serve_frontend():
    return FileResponse(_INDEX)


if _FRONTEND_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(_FRONTEND_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
