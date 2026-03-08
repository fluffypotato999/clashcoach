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

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from analytics import compute_player_state
from coaching_orchestrator import answer_coaching_question, generate_weekly_plan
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

BATTLE_ANALYST_PROMPT = """You are a Clash Royale battle analyst. Given battle data, provide
a structured coaching report identifying:
1. The player's biggest mistake (with elixir context)
2. Their best play of the match
3. One specific focus area to practice
4. An overall performance score from 0-100

Be precise: reference specific cards, timing windows, and elixir states.
Format your response as a structured JSON coaching report."""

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
    player_deck: list[str]  # Card names
    opponent_deck: list[str]
    result: str  # "victory" or "defeat"
    crowns_earned: int
    crowns_lost: int
    duration_seconds: int
    trophy_change: int
    player_trophies: int


class CoachingMessage(BaseModel):
    message: str
    player_tag: str
    player_trophies: int | None = 7000
    current_deck: list[str] | None = None
    conversation_history: list[dict] | None = None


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
    """Analyze a single battle and return AI coaching report."""

    battle_context = f"""
    Player: {battle.player_tag} ({battle.player_trophies} trophies)
    Result: {battle.result.upper()}
    Duration: {battle.duration_seconds}s
    Trophy change: {battle.trophy_change:+d}

    Player's Deck: {", ".join(battle.player_deck)}
    Opponent's Deck: {", ".join(battle.opponent_deck)}

    Crowns: Player earned {battle.crowns_earned}, opponent earned {battle.crowns_lost}

    Please analyze this battle and provide a coaching report as JSON with:
    - biggest_mistake: string (specific mistake with context)
    - best_play: string (best decision made)
    - focus_area: string (one thing to practice)
    - performance_score: integer 0-100
    - key_matchup_insight: string (insight about this specific matchup)
    """

    tools = [
        {
            "name": "generate_coaching_report",
            "description": "Generate a structured coaching report for a Clash Royale battle",
            "input_schema": {
                "type": "object",
                "properties": {
                    "biggest_mistake": {
                        "type": "string",
                        "description": "The player's biggest mistake with specific context",
                    },
                    "best_play": {
                        "type": "string",
                        "description": "The player's best decision in the match",
                    },
                    "focus_area": {
                        "type": "string",
                        "description": "One specific skill to practice",
                    },
                    "performance_score": {
                        "type": "integer",
                        "description": "Overall performance 0-100",
                    },
                    "key_matchup_insight": {
                        "type": "string",
                        "description": "Insight about this specific matchup",
                    },
                    "elixir_efficiency_rating": {
                        "type": "string",
                        "enum": ["poor", "average", "good", "excellent"],
                    },
                },
                "required": [
                    "biggest_mistake",
                    "best_play",
                    "focus_area",
                    "performance_score",
                    "key_matchup_insight",
                    "elixir_efficiency_rating",
                ],
            },
        }
    ]

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1000,
        system=BATTLE_ANALYST_PROMPT,
        tools=tools,
        tool_choice={"type": "tool", "name": "generate_coaching_report"},
        messages=[{"role": "user", "content": battle_context}],
    )

    # Extract tool use result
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


@app.post("/decks/analyze")
async def analyze_deck(deck: list[str], player_trophies: int = 7000, playstyle: str = "unknown"):
    """Analyze a deck and suggest improvements."""

    prompt = f"""
    Analyze this Clash Royale deck for a {player_trophies} trophy player with a {playstyle} playstyle:

    Deck: {", ".join(deck)}

    Provide:
    1. Deck archetype and description
    2. Average elixir cost
    3. Top 3 strengths of this deck
    4. Top 3 weaknesses / cards that counter this deck
    5. One card swap suggestion that would improve the deck
    6. Win condition summary
    7. Overall deck rating (1-10) for the current meta
    """

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=600,
        system=CR_EXPERT_BASE,
        messages=[{"role": "user", "content": prompt}],
    )

    return {
        "status": "success",
        "deck": deck,
        "analysis": response.content[0].text,
        "tokens_used": response.usage.input_tokens + response.usage.output_tokens,
    }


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


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
