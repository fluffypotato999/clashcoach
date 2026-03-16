"""
ClashCoach AI — Backend Prototype
FastAPI + Claude API (claude-sonnet-4-6)
Run: uvicorn main:app --reload --port 8000
"""

import json
import os
import uuid
from collections.abc import AsyncGenerator
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from analytics import compute_player_state
from coaching_orchestrator import answer_coaching_question, generate_weekly_plan
from cr_api import fetch_battle_log, fetch_player, normalise_battle, normalise_player
from database import (
    erase_player_data,
    export_player_data,
    get_recent_battles,
    get_session_history,
    get_user,
    init_db,
    save_battle,
    save_coaching_report,
    save_consent,
    save_message,
    save_player_analytics,
    save_raw_snapshot,
    upsert_user,
)

load_dotenv()

REASONING_PREVIEW_MAX = 200  # chars of extended thinking to surface in API response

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

client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

# ─── System Prompts ────────────────────────────────────────────────────────────

CR_EXPERT_BASE = """You are ClashCoach AI, an elite Clash Royale coaching assistant backed by
world-class competitive expertise. You have deep knowledge of:

GAME KNOWLEDGE:
- All cards, their stats, synergies, and counters at every level
- Meta archetypes: Hog Cycle, Golem Beatdown, Lava Loon, Miner Control, Bridge Spam, Siege, 3M
- Elixir management: cycle speed, positive trades, negative trades, dead cards
- Defensive placements: kiting, compartmentalization, tower aggro
- Offensive timing: when to apply pressure, split lanes, counter-push
- Trophy ranges: ladder meta differs significantly from Grand Challenges
- Seasonal meta shifts and card balance patches

COACHING STYLE:
- Be specific and actionable — never vague
- Reference specific cards, timings, elixir counts
- Prioritize the player's BIGGEST mistake first
- Use encouragement alongside critique
- Adapt advice to the player's current deck and trophy range
- Be concise — competitive players want facts, not fluff

RESPONSE FORMAT:
- Lead with the key insight
- Use specific examples (card names, elixir counts, timestamps if available)
- Give a clear actionable next step
- Keep responses under 300 words unless doing a deep analysis"""

BATTLE_ANALYST_PROMPT = """You are an elite Clash Royale battle coach — world-class knowledge \
of every card, archetype, counter, elixir trade, and placement pattern.

PRIMARY ANALYSIS METHOD — deck matchup reasoning:
You receive both full decks with card levels. Your main job is to analyse the MATCHUP:
1. Identify each deck's archetype and win condition (e.g. "Hog 2.6 cycle — win condition \
is repeated cheap Hog pushes supported by Musketeer; must cycle cheap cards every ~7s")
2. Map the critical counters: which of the player's cards stop the opponent's win condition \
and vice versa (e.g. "Cannon + Ice Golem is the correct Hog answer — using Musketeer there \
leaks 4 elixir every cycle")
3. Identify timing windows specific to this matchup (e.g. "deploy Hog the moment they \
commit Golem to back — forces split attention"; "never push into their Tornado + Baby Dragon \
while at equal elixir")
4. Spot deck weaknesses the opponent can exploit and how to protect against them
5. If the player provided battle notes, use those as hard evidence of specific misplays

SECONDARY SIGNAL — post-battle stats (use to SUPPORT reasoning, not replace it):
- elixirLeaked > 1.5 = inefficient; > 3.0 = serious — flag which cards likely caused it
- Tower damage differential — confirms which player had more offensive pressure
- Crown score — 3-0 means overwhelming push was not stopped; 1-0 means defensive grind

Card level gaps (opponent 2+ levels higher) are a legitimate factor to mention.

NON-NEGOTIABLE RULES:
- Name specific cards in every sentence — never say "your win condition" without naming it
- Give timing cues: "at double elixir", "on their push", "when they have 3 elixir", "at bridge"
- Every correction must describe the EXACT card to play, WHERE (defence/bridge/back) and WHEN
- Identify 1-2 opponent errors and tell the player the exact card + timing to punish them
- Keep each field to 2-3 punchy sentences — no padding"""

MATCHUP_PREVIEW_PROMPT = """You are an elite Clash Royale matchup theorist with encyclopedic \
knowledge of every card, archetype, and meta interaction.

Given two decks, produce a precise pre-battle matchup preview:
- Win percentage MUST reflect optimal play from both sides and sum to exactly 100
- Identify the archetype and win condition of each deck
- Name specific cards in every sentence — never use vague terms like "their win condition"
- Give concrete opening plays, elixir timings, and counter-placement cues
- Pay special attention to evolution cards (evo) and hero cards — they disproportionately \
swing matches and must be analysed in detail: what they enable, what they shut down, \
and the exact timing to deploy them
- Consider how elixir phases (1×, 2×, 3× / overtime) change the balance of power"""

META_ANALYST_PROMPT = """You are a Clash Royale meta analyst. Given trend data, provide
actionable meta insights about:
- Which archetypes are rising/falling and WHY
- Cards that are over/underperforming
- What deck adjustments players should make
- The meta stability score (0-100, 100 = very stable)

Base your analysis on the win rate data provided. Be specific about causation."""

# ─── Models ────────────────────────────────────────────────────────────────────


class BattleData(BaseModel):
    player_tag: str
    player_deck: list[str]
    opponent_deck: list[str]
    result: str  # "victory" or "defeat"
    crowns_earned: int
    crowns_lost: int
    duration_seconds: int
    trophy_change: int
    player_trophies: int
    # Performance metrics from the CR API
    elixir_leaked: float = 0.0
    opp_elixir_leaked: float = 0.0
    player_king_hp: int = 0
    player_princess_towers_remaining: int = 2
    player_tower_damage_taken: int = 0
    opp_king_hp: int = 0
    opp_princess_towers_remaining: int = 2
    opp_tower_damage_taken: int = 0
    player_card_levels: dict = {}
    opp_card_levels: dict = {}
    battle_notes: str = ""  # optional player description of key moments


class CoachingMessage(BaseModel):
    message: str
    player_tag: str
    player_trophies: int | None = 7000
    current_deck: list[str] | None = None
    conversation_history: list[dict] | None = None


class MatchupRequest(BaseModel):
    player_deck: list[str]
    opp_deck: list[str]


class MetaTrendData(BaseModel):
    archetypes: list[dict]  # [{"name": str, "win_rate": float, "usage": float, "trend": float}]
    season: int
    trophy_range: str


# ─── Routes ────────────────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    return {"status": "healthy", "model": "claude-sonnet-4-6", "version": "0.1.0"}


@app.post("/battles/analyze")
async def analyze_battle(battle: BattleData):
    """Analyze a single battle using real CR API performance metrics."""
    result_text = "VICTORY" if battle.result == "victory" else "DEFEAT"

    # ── Deck summary with elixir costs (derived from card knowledge) ──────────
    def _fmt_deck(cards: list[str], levels: dict) -> str:
        parts = []
        for c in cards:
            lvl = levels.get(c)
            parts.append(f"{c} (Lv{lvl})" if lvl else c)
        return ", ".join(parts)

    player_deck_str = _fmt_deck(battle.player_deck, battle.player_card_levels)
    opp_deck_str = _fmt_deck(battle.opponent_deck, battle.opp_card_levels)

    # ── Supporting stats (secondary signal) ──────────────────────────────────
    stats_lines = [
        f"Result: {result_text} — {battle.crowns_earned}–{battle.crowns_lost} crowns",
        f"Trophy range: {battle.player_trophies:,}",
    ]
    if battle.elixir_leaked > 0 or battle.opp_elixir_leaked > 0:
        stats_lines.append(
            f"Elixir leaked — player: {battle.elixir_leaked:.2f}"
            f" | opponent: {battle.opp_elixir_leaked:.2f}"
        )
    if battle.player_tower_damage_taken or battle.opp_tower_damage_taken:
        stats_lines.append(
            f"Tower damage taken — player: {battle.player_tower_damage_taken}"
            f" ({battle.player_princess_towers_remaining}/2 towers standing)"
            f" | opponent: {battle.opp_tower_damage_taken}"
            f" ({battle.opp_princess_towers_remaining}/2 towers standing)"
        )

    notes_section = f"\nPlayer's battle notes: {battle.battle_notes}" if battle.battle_notes else ""

    battle_context = (
        "\n".join(stats_lines)
        + "\n\n"
        + f"Player deck:   {player_deck_str}\n"
        + f"Opponent deck: {opp_deck_str}"
        + notes_section
        + "\n\nAnalyse this matchup: identify each deck's win condition, the critical "
        "card counters, the timing windows that decide the game, and what the player "
        "should do differently. Use the stats as supporting evidence."
    )

    tools = [
        {
            "name": "generate_coaching_report",
            "description": "Generate a structured coaching report based on deck matchup analysis",
            "input_schema": {
                "type": "object",
                "properties": {
                    "matchup_summary": {
                        "type": "string",
                        "description": (
                            "1-2 sentences: each deck's archetype/win-condition "
                            "and the fundamental tension of this matchup "
                            "(e.g. 'You run Hog 2.6 cycle vs their Golem beatdown — "
                            "your win condition is cycling cheap Hog pushes before "
                            "they build a lethal Golem push in double elixir')"
                        ),
                    },
                    "player_mistakes": {
                        "type": "string",
                        "description": (
                            "1-2 specific misplays: name the exact card, "
                            "what was played instead of the correct counter, "
                            "and the elixir/pressure cost of that error"
                        ),
                    },
                    "player_corrections": {
                        "type": "string",
                        "description": (
                            "Exact corrections: card name + where to place it "
                            "(bridge/back/defence) + when (at what elixir/game-state). "
                            "Must be directly actionable next game."
                        ),
                    },
                    "opponent_mistakes": {
                        "type": "string",
                        "description": (
                            "1-2 mistakes the opponent made: sub-optimal card choices, "
                            "bad timing, or misread counters — name the specific cards"
                        ),
                    },
                    "how_to_capitalize": {
                        "type": "string",
                        "description": (
                            "Exact card + timing window to punish each opponent error "
                            "next time you face this matchup"
                        ),
                    },
                    "key_tip": {
                        "type": "string",
                        "description": (
                            "The single most important placement or timing rule "
                            "specific to this matchup — one sentence, names a card"
                        ),
                    },
                    "performance_score": {
                        "type": "integer",
                        "description": "Overall performance 0-100",
                    },
                    "elixir_efficiency_rating": {
                        "type": "string",
                        "enum": ["poor", "average", "good", "excellent"],
                    },
                },
                "required": [
                    "matchup_summary",
                    "player_mistakes",
                    "player_corrections",
                    "opponent_mistakes",
                    "how_to_capitalize",
                    "key_tip",
                    "performance_score",
                    "elixir_efficiency_rating",
                ],
            },
        }
    ]

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1200,
        system=BATTLE_ANALYST_PROMPT,
        tools=tools,
        tool_choice={"type": "tool", "name": "generate_coaching_report"},
        messages=[{"role": "user", "content": battle_context}],
    )

    for block in response.content:
        if block.type == "tool_use":
            battle_id = f"{battle.player_tag}-{int(datetime.now(UTC).timestamp())}"
            report_id = str(uuid.uuid4())
            tokens = response.usage.input_tokens + response.usage.output_tokens

            await save_battle(battle_id, battle.model_dump())
            await save_coaching_report(
                report_id, battle_id, battle.player_tag, block.input, response.model, tokens
            )

            return {
                "status": "success",
                "battle_id": battle_id,
                "report": block.input,
                "tokens_used": tokens,
                "model": response.model,
            }

    raise HTTPException(status_code=500, detail="Failed to generate coaching report")


@app.post("/coach/chat")
async def coaching_chat(req: CoachingMessage):
    """Streaming conversational coaching session with Claude."""

    # Build conversation context
    system = CR_EXPERT_BASE
    if req.current_deck:
        system += f"\n\nPlayer's current deck: {', '.join(req.current_deck)}"
    if req.player_trophies:
        system += f"\nPlayer's trophy count: {req.player_trophies}"

    messages = req.conversation_history or []
    messages.append({"role": "user", "content": req.message})

    # Save user message to SQLite
    await save_message(req.player_tag, "user", req.message)

    async def stream_response() -> AsyncGenerator[str]:
        full_response = ""
        with client.messages.stream(
            model="claude-sonnet-4-6",
            max_tokens=800,
            system=system,
            messages=messages,
        ) as stream:
            for text in stream.text_stream:
                full_response += text
                data = json.dumps({"type": "text", "content": text})
                yield f"data: {data}\n\n"

            final = stream.get_final_message()
            tokens = final.usage.input_tokens + final.usage.output_tokens

            # Persist assistant reply
            await save_message(req.player_tag, "assistant", full_response, tokens, final.model)

            done_data = json.dumps({"type": "done", "tokens": tokens, "model": final.model})
            yield f"data: {done_data}\n\n"

    return StreamingResponse(
        stream_response(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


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

    response = client.messages.create(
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


@app.post("/matchup/preview")
async def preview_matchup(req: MatchupRequest):
    """Pre-battle matchup analysis: win probability, game plans, elixir phase shifts."""
    deck_context = (
        f"Player deck: {', '.join(req.player_deck)}\nOpponent deck: {', '.join(req.opp_deck)}"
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
                            "Opponent win % = 100 minus this value."
                        ),
                    },
                    "matchup_label": {
                        "type": "string",
                        "description": (
                            "Short phrase: both archetype names + advantage summary, "
                            "e.g. 'Hog 2.6 Cycle vs Golem Night Witch — slight cycle advantage'"
                        ),
                    },
                    "player_game_plan": {
                        "type": "string",
                        "description": (
                            "2–3 sentences: opening card to play, early tempo goal, "
                            "what win condition to cycle toward and when to commit — name every card"
                        ),
                    },
                    "opp_game_plan": {
                        "type": "string",
                        "description": (
                            "2–3 sentences: how the opponent's deck should approach this matchup "
                            "— opening, tempo, key timing windows — name every card"
                        ),
                    },
                    "player_threats": {
                        "type": "string",
                        "description": (
                            "2–3 cards in the opponent's deck that most threaten the player: "
                            "name the card, why it's dangerous in this matchup, correct counter"
                        ),
                    },
                    "opp_threats": {
                        "type": "string",
                        "description": (
                            "2–3 cards in the player's deck that most threaten the opponent: "
                            "name each card and why it's a problem for their deck"
                        ),
                    },
                    "double_elixir": {
                        "type": "string",
                        "description": (
                            "How the matchup shifts at 2× elixir — which deck benefits more "
                            "from faster cycling, what new pressure becomes available, key cards"
                        ),
                    },
                    "triple_elixir": {
                        "type": "string",
                        "description": (
                            "How the matchup plays out at 3× elixir / overtime — who wins the "
                            "attrition battle, what win condition dominates, key cards to deploy"
                        ),
                    },
                    "evo_hero_impact": {
                        "type": "string",
                        "description": (
                            "Detailed analysis of any evolution (evo) or hero cards in either deck. "
                            "Explain exactly how each changes this matchup: what they enable, "
                            "what they shut down, and the precise timing to deploy them. "
                            "If neither deck contains evo or hero cards, state that clearly."
                        ),
                    },
                },
                "required": [
                    "player_win_pct",
                    "matchup_label",
                    "player_game_plan",
                    "opp_game_plan",
                    "player_threats",
                    "opp_threats",
                    "double_elixir",
                    "triple_elixir",
                    "evo_hero_impact",
                ],
            },
        }
    ]

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1600,
            system=MATCHUP_PREVIEW_PROMPT,
            tools=tools,
            tool_choice={"type": "tool", "name": "generate_matchup_preview"},
            messages=[{"role": "user", "content": deck_context}],
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc

    for block in response.content:
        if block.type == "tool_use":
            preview = block.input
            preview["player_win_pct"] = max(0, min(100, int(preview["player_win_pct"])))
            tokens = response.usage.input_tokens + response.usage.output_tokens
            return {
                "status": "success",
                "preview": preview,
                "tokens_used": tokens,
                "model": response.model,
            }

    raise HTTPException(status_code=500, detail="Failed to generate matchup preview")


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
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1200,
            system=DECK_ANALYST_PROMPT,
            tools=[DECK_ANALYSIS_TOOL],
            tool_choice={"type": "tool", "name": "generate_deck_report"},
            messages=[{"role": "user", "content": prompt}],
        )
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
        "note": "All personal data deleted from local SQLite (battles, coaching, sessions, consent, account).",
    }


@app.post("/gdpr/consent/{player_tag}")
async def gdpr_consent(
    player_tag: str, analytics: bool = False, ai_coaching: bool = True, marketing: bool = False
):
    """Record GDPR consent."""
    await save_consent(player_tag, analytics, ai_coaching, marketing)
    return {"status": "saved", "player_tag": player_tag}


@app.get("/battles/{player_tag}")
async def list_battles(player_tag: str, limit: int = 20):
    """Fetch recent battles for a player from SQLite."""
    battles = await get_recent_battles(player_tag, limit)
    return {"player_tag": player_tag, "battles": battles, "count": len(battles)}


@app.get("/coach/history/{player_tag}")
async def coaching_history(player_tag: str, limit: int = 20):
    """Fetch coaching session history from SQLite."""
    history = await get_session_history(player_tag, limit)
    return {"player_tag": player_tag, "messages": history, "count": len(history)}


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


# ─── Weekly coaching plan (cached, AI-orchestrated) ────────────────────────────


@app.post("/coach/weekly-plan/{player_tag}")
async def get_weekly_plan(
    player_tag: str,
    force_regenerate: bool = Query(default=False),
):
    """
    Generate (or return cached) weekly coaching plan.
    Claude receives pre-computed player_state — never raw logs.
    Only regenerates when force_regenerate=True or no cache exists for this week.
    """
    user = await get_user(player_tag)
    trophies = user["trophies"] if user else 0

    return await generate_weekly_plan(
        player_tag=player_tag,
        trophies=trophies,
        client=client,
        force_regenerate=force_regenerate,
    )


@app.post("/coach/question/{player_tag}")
async def coaching_question(player_tag: str, question: str = Query(...)):
    """
    Streaming Q&A coaching grounded in player analytics.
    Claude only sees pre-computed player_state, never raw battle logs.
    """
    user = await get_user(player_tag)
    trophies = user["trophies"] if user else 0

    await save_message(player_tag, "user", question)

    async def stream():
        full = ""
        async for chunk in answer_coaching_question(player_tag, trophies, question, client):
            if chunk.startswith("__DONE__"):
                meta = json.loads(chunk[8:])
                await save_message(
                    player_tag, "assistant", full, meta.get("tokens", 0), meta.get("model", "")
                )
                yield f"data: {json.dumps({'type': 'done', **meta})}\n\n"
            else:
                full += chunk
                yield f"data: {json.dumps({'type': 'text', 'content': chunk})}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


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
    battles_added = 0
    battles_skipped = 0
    for raw in raw_battles:
        normalised = normalise_battle(raw, tag)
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
