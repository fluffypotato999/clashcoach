"""
ClashCoach AI — Backend
AI engine: fine-tuned clash-royale-coach (local) or Claude API (prototype fallback)
Run: uvicorn main:app --reload --port 8001

Set USE_LOCAL_MODEL=true in .env to use the local fine-tuned model.
"""

import json
import os
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from database_supabase import (
    count_battles,
    get_analytics,
    get_battles,
    get_favorite_decks,
    init_supabase,
    save_analysis,
    save_favorite_deck,
    upsert_battle,
    upsert_deck_stats,
    upsert_profile,
    upsert_snapshot,
    upsert_tracked_player,
)

load_dotenv()

# ── Supabase client ────────────────────────────────────────────────────────────
sb = init_supabase()
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")

# ── AI client ─────────────────────────────────────────────────────────────────
if os.environ.get("USE_LOCAL_MODEL", "false").lower() == "true":
    from local_model_client import LocalModelClient

    client = LocalModelClient()
    _using_local = True
    _default_model = os.environ.get("LOCAL_MODEL_NAME", "clash-royale-coach")
else:
    import anthropic

    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    _using_local = False
    _default_model = "claude-sonnet-4-6"

app = FastAPI(title="ClashCoach AI API", version="0.4.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://coachroyale.gg",
        "https://www.coachroyale.gg",
        "https://declaw-fi.pages.dev",
        "https://app.declaw.fi",
        "http://localhost:8000",
        "http://localhost:5173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

CR_API_BASE = "https://api.clashroyale.com/v1"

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

MATCHUP_PROMPT = """You are an elite Clash Royale matchup analyst. Given two decks, provide:
1. Win probability for the first player (0-100 integer)
2. A short matchup label (e.g. "Slight Advantage", "Even", "Hard Counter")
3. Why this win split exists (2-3 sentences, specific to these decks)
4. Single elixir phase strategy (first 2 minutes)
5. Double/triple elixir strategy (last 3 minutes)

Be concrete — name specific cards and interactions."""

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


class CoachingMessage(BaseModel):
    message: str
    player_tag: str
    player_trophies: int | None = 7000
    current_deck: list[str] | None = None
    conversation_history: list[dict] | None = None


class MetaTrendData(BaseModel):
    archetypes: list[dict]
    season: int
    trophy_range: str


class MatchupRequest(BaseModel):
    player_deck: list[str]
    opp_deck: list[str]
    player_card_levels: dict | None = None
    opp_card_levels: dict | None = None
    player_deck_imgs: list | None = None
    opp_deck_imgs: list | None = None
    llm_config: dict | None = None  # {base_url, api_key, model}


class MatchupFeedback(BaseModel):
    player_deck: list[str]
    opp_deck: list[str]
    feedback: str


class SaveDeckRequest(BaseModel):
    name: str
    cards: list[str]
    avg_elixir_cost: float = 0.0
    source: str = "manual"
    notes: str = ""


class UpdatePlayerTagRequest(BaseModel):
    player_tag: str


# ─── Auth dependency ──────────────────────────────────────────────────────────


async def get_current_user(authorization: str | None = Header(None)):
    """Validate Supabase JWT and return the user object. Raises 401 on failure."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")
    token = authorization.split(" ", 1)[1]
    try:
        resp = sb.auth.get_user(token)
        if not resp or not resp.user:
            raise HTTPException(status_code=401, detail="Invalid or expired token")
        return resp.user
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Auth error: {exc}") from exc


async def get_optional_user(authorization: str | None = Header(None)):
    """Return user if authenticated, else None. Never raises."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.split(" ", 1)[1]
    try:
        resp = sb.auth.get_user(token)
        return resp.user if resp else None
    except Exception:
        return None


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _cr_headers() -> dict:
    key = os.environ.get("ROYALE_API_KEY", "")
    if not key:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "ROYALE_API_KEY not configured",
                "setup": "Add ROYALE_API_KEY to .env on the server",
            },
        )
    return {"Authorization": f"Bearer {key}"}


def _classify_archetype(cards: list) -> str:
    cards_lower = [c.lower() for c in cards]
    if any("golem" in c for c in cards_lower):
        return "Golem Beatdown"
    if any("lava" in c for c in cards_lower):
        return "Lava Loon"
    if any("hog" in c for c in cards_lower):
        return "Hog Cycle"
    if any("miner" in c for c in cards_lower):
        return "Miner Control"
    if any("x-bow" in c or "mortar" in c for c in cards_lower):
        return "Siege"
    if any("three musketeers" in c or "3 musketeers" in c for c in cards_lower):
        return "3M"
    if any("bridge spam" in c or "bandit" in c for c in cards_lower):
        return "Bridge Spam"
    if any("giant" in c for c in cards_lower):
        return "Giant Beatdown"
    if any("pekka" in c for c in cards_lower):
        return "PEKKA Bridge Spam"
    return "Control"


async def _matchup_with_llm_config(cfg: dict, player_deck: list, opp_deck: list) -> dict:
    """Use a custom OpenAI-compatible endpoint from llm_config."""
    from openai import OpenAI

    oc = OpenAI(base_url=cfg["base_url"], api_key=cfg.get("api_key", "local"))
    model = cfg.get("model", "gpt-4o-mini")
    prompt = f"""Player deck: {", ".join(player_deck)}
Opponent deck: {", ".join(opp_deck)}

Respond with ONLY valid JSON matching this schema exactly:
{{
  "player_win_pct": <integer 0-100>,
  "matchup_label": <string>,
  "win_reasoning": <string>,
  "single_elixir": <string>,
  "double_elixir": <string>
}}"""
    resp = oc.chat.completions.create(
        model=model,
        max_tokens=600,
        messages=[
            {"role": "system", "content": MATCHUP_PROMPT},
            {"role": "user", "content": prompt},
        ],
        response_format={"type": "json_object"},
    )
    raw = resp.choices[0].message.content or "{}"
    tokens = (resp.usage.prompt_tokens + resp.usage.completion_tokens) if resp.usage else 0
    return {"data": json.loads(raw), "tokens": tokens, "model": model}


# ─── Routes ────────────────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "model": _default_model,
        "engine": "local" if _using_local else "claude",
        "version": "0.4.0",
    }


@app.get("/config")
async def get_config():
    return {
        "royale_api_key": bool(os.environ.get("ROYALE_API_KEY")),
        "use_local_model": _using_local,
        "model": _default_model,
        "supabase_url": SUPABASE_URL,
    }


@app.post("/sync/{player_tag}")
async def sync_player(player_tag: str, authorization: str | None = Header(None)):
    """Fetch latest battles from CR API. If authenticated, persists data to Supabase."""
    user = await get_optional_user(authorization)
    headers = _cr_headers()
    encoded_tag = player_tag.replace("#", "%23")

    async with httpx.AsyncClient(timeout=15.0) as http:
        profile_resp = await http.get(f"{CR_API_BASE}/players/{encoded_tag}", headers=headers)
        if profile_resp.status_code == 404:
            raise HTTPException(status_code=404, detail=f"Player {player_tag} not found")
        if not profile_resp.is_success:
            raise HTTPException(
                status_code=profile_resp.status_code, detail="CR API error fetching profile"
            )
        profile = profile_resp.json()

        battles_resp = await http.get(
            f"{CR_API_BASE}/players/{encoded_tag}/battlelog", headers=headers
        )
        battles_resp.raise_for_status()
        battle_log = battles_resp.json()

    trophies = profile.get("trophies", 0)
    name = profile.get("name", player_tag)

    pol = profile.get("leagueStatistics", {}).get("currentSeason", {})
    pol_trophies = pol.get("trophies", 0)
    pol_rank = pol.get("rank")
    pol_league = profile.get("currentPathOfLegendSeasonResult", {}).get("leagueNumber")

    user_id = user.id if user else None

    battles_added = 0
    for b in battle_log:
        team = b.get("team", [{}])[0]
        opp = b.get("opponent", [{}])[0]

        team_cards = [c.get("name", "") for c in team.get("cards", [])]
        opp_cards = [c.get("name", "") for c in opp.get("cards", [])]
        team_crowns = team.get("crowns", 0)
        opp_crowns = opp.get("crowns", 0)
        result = "victory" if team_crowns > opp_crowns else "defeat"
        battle_time_raw = b.get("battleTime", datetime.now(UTC).isoformat())

        # CR battleTime format: 20240101T123456.000Z
        try:
            bt = (
                datetime.strptime(battle_time_raw, "%Y%m%dT%H%M%S.%fZ")
                .replace(tzinfo=UTC)
                .isoformat()
            )
        except ValueError:
            bt = battle_time_raw

        if user_id:
            battle_dict = {
                "player_tag": player_tag,
                "battle_time": bt,
                "battle_type": b.get("type", ""),
                "game_mode": b.get("gameMode", {}).get("name", ""),
                "arena_name": b.get("arena", {}).get("name", ""),
                "result": result,
                "crowns_earned": team_crowns,
                "crowns_lost": opp_crowns,
                "trophy_change": team.get("trophyChange", 0),
                "starting_trophies": team.get("startingTrophies", trophies),
                "opponent_tag": opp.get("tag", ""),
                "opponent_name": opp.get("name", ""),
                "opponent_starting_trophies": opp.get("startingTrophies", 0),
                "deck": team_cards,
                "opponent_deck": opp_cards,
            }
            added = upsert_battle(sb, user_id, battle_dict)
            if added:
                battles_added += 1
                upsert_deck_stats(
                    sb,
                    user_id,
                    player_tag,
                    team_cards,
                    b.get("gameMode", {}).get("name", "ladder"),
                    result,
                    team_crowns,
                    team.get("trophyChange", 0),
                )
        else:
            battles_added += 1  # count even if not persisted

    total = count_battles(sb, user_id, player_tag) if user_id else 0

    if user_id:
        upsert_tracked_player(sb, user_id, player_tag, name, is_primary=True)
        upsert_snapshot(sb, user_id, player_tag, profile)

    return {
        "name": name,
        "trophies": trophies,
        "pol_rank": pol_rank,
        "pol_trophies": pol_trophies,
        "pol_league": pol_league,
        "battles_added": battles_added,
        "total_battles_stored": total,
    }


@app.post("/sync/{player_tag}/auth")
async def sync_player_auth(player_tag: str, authorization: str | None = Header(None)):
    """Authenticated sync — stores data into Supabase under the user's account."""
    user = await get_current_user(authorization)
    headers = _cr_headers()
    encoded_tag = player_tag.replace("#", "%23")

    async with httpx.AsyncClient(timeout=15.0) as http:
        profile_resp = await http.get(f"{CR_API_BASE}/players/{encoded_tag}", headers=headers)
        if profile_resp.status_code == 404:
            raise HTTPException(status_code=404, detail=f"Player {player_tag} not found")
        if not profile_resp.is_success:
            raise HTTPException(
                status_code=profile_resp.status_code, detail="CR API error fetching profile"
            )
        profile = profile_resp.json()

        battles_resp = await http.get(
            f"{CR_API_BASE}/players/{encoded_tag}/battlelog", headers=headers
        )
        battles_resp.raise_for_status()
        battle_log = battles_resp.json()

    trophies = profile.get("trophies", 0)
    name = profile.get("name", player_tag)
    user_id = user.id

    pol = profile.get("leagueStatistics", {}).get("currentSeason", {})
    pol_trophies = pol.get("trophies", 0)
    pol_rank = pol.get("rank")
    pol_league = profile.get("currentPathOfLegendSeasonResult", {}).get("leagueNumber")

    upsert_tracked_player(sb, user_id, player_tag, name, is_primary=True)
    upsert_snapshot(sb, user_id, player_tag, profile)

    battles_added = 0
    for b in battle_log:
        team = b.get("team", [{}])[0]
        opp = b.get("opponent", [{}])[0]

        team_cards = [c.get("name", "") for c in team.get("cards", [])]
        opp_cards = [c.get("name", "") for c in opp.get("cards", [])]
        team_crowns = team.get("crowns", 0)
        opp_crowns = opp.get("crowns", 0)
        result = "victory" if team_crowns > opp_crowns else "defeat"
        battle_time_raw = b.get("battleTime", datetime.now(UTC).isoformat())

        try:
            bt = (
                datetime.strptime(battle_time_raw, "%Y%m%dT%H%M%S.%fZ")
                .replace(tzinfo=UTC)
                .isoformat()
            )
        except ValueError:
            bt = battle_time_raw

        battle_dict = {
            "player_tag": player_tag,
            "battle_time": bt,
            "battle_type": b.get("type", ""),
            "game_mode": b.get("gameMode", {}).get("name", ""),
            "arena_name": b.get("arena", {}).get("name", ""),
            "result": result,
            "crowns_earned": team_crowns,
            "crowns_lost": opp_crowns,
            "trophy_change": team.get("trophyChange", 0),
            "starting_trophies": team.get("startingTrophies", trophies),
            "opponent_tag": opp.get("tag", ""),
            "opponent_name": opp.get("name", ""),
            "opponent_starting_trophies": opp.get("startingTrophies", 0),
            "deck": team_cards,
            "opponent_deck": opp_cards,
        }
        added = upsert_battle(sb, user_id, battle_dict)
        if added:
            battles_added += 1
            upsert_deck_stats(
                sb,
                user_id,
                player_tag,
                team_cards,
                b.get("gameMode", {}).get("name", "ladder"),
                result,
                team_crowns,
                team.get("trophyChange", 0),
            )

    total = count_battles(sb, user_id, player_tag)
    return {
        "name": name,
        "trophies": trophies,
        "pol_rank": pol_rank,
        "pol_trophies": pol_trophies,
        "pol_league": pol_league,
        "battles_added": battles_added,
        "total_battles_stored": total,
    }


@app.get("/analytics/{player_tag}")
async def get_player_analytics(player_tag: str, authorization: str | None = Header(None)):
    user = await get_optional_user(authorization)
    if not user:
        return {"player_state": {}}
    state = get_analytics(sb, user.id, player_tag)
    return {"player_state": state}


@app.get("/battles/{player_tag}")
async def list_battles(
    player_tag: str,
    limit: int = Query(default=25, ge=1, le=200),
    authorization: str | None = Header(None),
):
    user = await get_optional_user(authorization)
    if not user:
        return {"player_tag": player_tag, "battles": [], "count": 0}
    battles = get_battles(sb, user.id, player_tag, limit)
    return {"player_tag": player_tag, "battles": battles, "count": len(battles)}


@app.post("/battles/analyze")
async def analyze_battle(battle: BattleData, authorization: str | None = Header(None)):
    """Analyze a single battle and return AI coaching report."""
    user = await get_optional_user(authorization)

    card_injection = ""
    if _using_local:
        from local_model_client import LocalModelClient

        card_injection = (
            "\n"
            + LocalModelClient.inject_card_data("", battle.player_deck, battle.opponent_deck).split(
                "\n\n"
            )[0]
            + "\n\n"
        )

    battle_context = (
        card_injection
        + f"""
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
    )

    tools = [
        {
            "name": "generate_coaching_report",
            "description": "Generate a structured coaching report for a Clash Royale battle",
            "input_schema": {
                "type": "object",
                "properties": {
                    "biggest_mistake": {"type": "string"},
                    "best_play": {"type": "string"},
                    "focus_area": {"type": "string"},
                    "performance_score": {"type": "integer"},
                    "key_matchup_insight": {"type": "string"},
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
        model=_default_model,
        max_tokens=1000,
        system=BATTLE_ANALYST_PROMPT,
        tools=tools,
        tool_choice={"type": "tool", "name": "generate_coaching_report"},
        messages=[{"role": "user", "content": battle_context}],
    )

    for block in response.content:
        if block.type == "tool_use":
            tokens = response.usage.input_tokens + response.usage.output_tokens
            battle_id = f"{battle.player_tag}-{int(datetime.now(UTC).timestamp())}"

            if user:
                save_analysis(
                    sb,
                    user.id,
                    battle.player_tag,
                    "battle",
                    battle_context,
                    block.input,
                    response.model,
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
    """Streaming conversational coaching session."""
    system = CR_EXPERT_BASE
    if req.current_deck:
        system += f"\n\nPlayer's current deck: {', '.join(req.current_deck)}"
    if req.player_trophies:
        system += f"\nPlayer's trophy count: {req.player_trophies}"

    messages = req.conversation_history or []
    messages.append({"role": "user", "content": req.message})

    async def stream_response() -> AsyncGenerator[str]:
        full_response = ""
        with client.messages.stream(
            model=_default_model,
            max_tokens=800,
            system=system,
            messages=messages,
        ) as stream:
            for text in stream.text_stream:
                full_response += text
                yield f"data: {json.dumps({'type': 'text', 'content': text})}\n\n"
            final = stream.get_final_message()
            tokens = final.usage.input_tokens + final.usage.output_tokens
            yield f"data: {json.dumps({'type': 'done', 'tokens': tokens, 'model': final.model})}\n\n"

    return StreamingResponse(
        stream_response(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/trends/analyze")
async def analyze_meta_trends(data: MetaTrendData):
    """Analyze meta trends using extended thinking (Claude) or standard (local)."""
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

    if _using_local:
        response = client.messages.create(
            model=_default_model,
            max_tokens=3000,
            system=META_ANALYST_PROMPT,
            messages=[{"role": "user", "content": trend_context}],
        )
        return {
            "status": "success",
            "analysis": response.content[0].text if response.content else "",
            "reasoning_preview": "",
            "tokens_used": response.usage.input_tokens + response.usage.output_tokens,
            "model": response.model,
        }
    response = client.messages.create(
        model=_default_model,
        max_tokens=3000,
        thinking={"type": "enabled", "budget_tokens": 2000},
        system=META_ANALYST_PROMPT,
        messages=[{"role": "user", "content": trend_context}],
    )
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
        "reasoning_preview": thinking_text[:200] + "..."
        if len(thinking_text) > 200
        else thinking_text,
        "tokens_used": response.usage.input_tokens + response.usage.output_tokens,
        "model": response.model,
    }


@app.get("/decks/analyze")
async def analyze_deck(
    deck: list[str] = Query(default=[]),
    player_trophies: int = 7000,
    playstyle: str = "unknown",
):
    """Analyze a deck and suggest improvements."""
    prompt = f"""
    Analyze this Clash Royale deck for a {player_trophies} trophy player with a {playstyle} playstyle:
    Deck: {", ".join(deck)}

    Provide:
    1. Deck archetype and description
    2. Average elixir cost
    3. Top 3 strengths
    4. Top 3 weaknesses / counters
    5. One card swap suggestion
    6. Win condition summary
    7. Overall deck rating (1-10) for the current meta
    """

    response = client.messages.create(
        model=_default_model,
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


@app.post("/matchup/preview")
async def matchup_preview(req: MatchupRequest):
    """AI matchup analysis: win probability + phase strategy."""
    if len(req.player_deck) < 2 or len(req.opp_deck) < 2:
        raise HTTPException(status_code=422, detail="Each deck must have at least 2 cards")

    if req.llm_config and req.llm_config.get("base_url"):
        result = await _matchup_with_llm_config(req.llm_config, req.player_deck, req.opp_deck)
        return {
            "preview": result["data"],
            "tokens_used": result["tokens"],
            "model": result["model"],
        }

    prompt = f"""Player deck: {", ".join(req.player_deck)}
Opponent deck: {", ".join(req.opp_deck)}

Respond with ONLY valid JSON matching this schema exactly:
{{
  "player_win_pct": <integer 0-100>,
  "matchup_label": <string>,
  "win_reasoning": <string>,
  "single_elixir": <string>,
  "double_elixir": <string>
}}"""

    tools = [
        {
            "name": "matchup_analysis",
            "description": "Clash Royale matchup analysis result",
            "input_schema": {
                "type": "object",
                "properties": {
                    "player_win_pct": {"type": "integer"},
                    "matchup_label": {"type": "string"},
                    "win_reasoning": {"type": "string"},
                    "single_elixir": {"type": "string"},
                    "double_elixir": {"type": "string"},
                },
                "required": [
                    "player_win_pct",
                    "matchup_label",
                    "win_reasoning",
                    "single_elixir",
                    "double_elixir",
                ],
            },
        }
    ]

    response = client.messages.create(
        model=_default_model,
        max_tokens=600,
        system=MATCHUP_PROMPT,
        tools=tools,
        tool_choice={"type": "tool", "name": "matchup_analysis"},
        messages=[{"role": "user", "content": prompt}],
    )

    for block in response.content:
        if block.type == "tool_use":
            return {
                "preview": block.input,
                "tokens_used": response.usage.input_tokens + response.usage.output_tokens,
                "model": response.model,
            }

    raise HTTPException(status_code=500, detail="Failed to generate matchup analysis")


@app.post("/matchup/feedback")
async def matchup_feedback(req: MatchupFeedback):
    """Log user feedback on a matchup prediction (no DB persistence needed)."""
    import logging

    logging.getLogger("clashcoach").info(
        "matchup_feedback player=%s opp=%s feedback=%s",
        req.player_deck,
        req.opp_deck,
        req.feedback,
    )
    return {"status": "saved"}


# ─── Auth-gated user endpoints ────────────────────────────────────────────────


@app.get("/me")
async def get_me(authorization: str | None = Header(None)):
    user = await get_current_user(authorization)
    resp = sb.table("profiles").select("*").eq("id", user.id).limit(1).execute()
    if resp.data:
        return resp.data[0]
    # Auto-create a bare profile if it doesn't exist yet
    profile = upsert_profile(sb, user.id)
    return profile


@app.put("/me/player-tag")
async def update_player_tag(body: UpdatePlayerTagRequest, authorization: str | None = Header(None)):
    user = await get_current_user(authorization)
    profile = upsert_profile(sb, user.id, primary_player_tag=body.player_tag)
    return profile


@app.get("/me/decks")
async def list_my_decks(authorization: str | None = Header(None)):
    user = await get_current_user(authorization)
    decks = get_favorite_decks(sb, user.id)
    return {"decks": decks, "count": len(decks)}


@app.post("/me/decks")
async def save_my_deck(body: SaveDeckRequest, authorization: str | None = Header(None)):
    user = await get_current_user(authorization)
    deck = save_favorite_deck(
        sb,
        user.id,
        body.name,
        body.cards,
        body.avg_elixir_cost,
        body.source,
        body.notes,
    )
    return deck


# ─── Card image proxy ─────────────────────────────────────────────────────────
# Proxies card art through the backend to avoid CDN referrer restrictions.

from fastapi.responses import Response  # noqa: E402

CARD_CDN_BASE = "https://api-assets.clashroyale.com/cards/300"
CARD_CDN_EVOLUTIONS = "https://api-assets.clashroyale.com/cardevolutions/300"
CARD_CDN_ALT = "https://cdn.royaleapi.com/static/img/cards-150"
_PROXY_TIMEOUT = 8
_TRANSPARENT_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00"
    b"\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx"
    b"\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _royale_slug(name: str) -> str:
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
    """Proxy card images through the backend to avoid CDN referrer blocks."""
    targets: list[str] = []
    if url:
        targets.append(url)
        if "/cardheroes/" in url:
            img_hash = url.rsplit("/", 1)[-1]
            targets += [f"{CARD_CDN_EVOLUTIONS}/{img_hash}", f"{CARD_CDN_BASE}/{img_hash}"]
        elif "/cardevolutions/" in url:
            targets.append(f"{CARD_CDN_BASE}/{url.rsplit('/', 1)[-1]}")
    if name:
        targets.append(f"{CARD_CDN_ALT}/{_royale_slug(name)}.png")

    async with httpx.AsyncClient(timeout=_PROXY_TIMEOUT, follow_redirects=True) as client:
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

    return Response(
        content=_TRANSPARENT_PNG, media_type="image/png", headers={"Cache-Control": "no-store"}
    )


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8001)
