"""
ClashCoach AI — Coaching Orchestrator
Manages Claude calls with:
  - Pre-computed player_state (not raw logs)
  - Cached weekly plans (only regenerate on sync or user request)
  - Prompt caching for stable system instructions
  - Structured JSON output for UI rendering
  - Versioned storage of all outputs
"""

import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

import anthropic

from analytics import compute_player_state
from database import get_cached_coaching, get_recent_battles, save_coaching_output

# ── Prompt pack (stable — eligible for Anthropic prompt caching) ───────────────

COACHING_SYSTEM_PROMPT = """You are ClashCoach AI, an elite Clash Royale coach powered by deterministic analytics.

CRITICAL RULES:
1. You ONLY reference data provided in the player_state JSON. Never invent stats.
2. Always cite evidence: mention sample sizes, confidence levels, specific metrics.
3. Prioritize ruthlessly — identify the ONE thing that will move the needle most.
4. Be specific: card names, elixir counts, trophy ranges, matchup names.
5. If a metric has "low" confidence, say so and weight it less.

CLASH ROYALE EXPERTISE:
- Deep knowledge of all archetypes: Hog Cycle, Golem Beatdown, Lava Loon, Miner Control,
  X-Bow Siege, Bridge Spam, Spell Bait, 3 Musketeers, Giant Double Prince, Mortar
- Elixir management principles: positive trades, cycling, double elixir discipline
- Tilt: mental fatigue degrades decision-making — loss streaks compound
- Deck stability: switching decks too often prevents mastery
- Time-of-day effects: cognitive performance peaks vary by person

OUTPUT FORMAT: Always return strict JSON matching the schema provided.
Never add fields not in the schema. Never return prose outside JSON."""

WEEKLY_PLAN_SCHEMA = {
    "coaching_summary": "string — 2-3 sentence overview of the player's current state",
    "performance_verdict": "string — one of: improving | plateau | declining",
    "confidence": "string — low | medium | high",
    "top_priority": {
        "title": "string — short label",
        "description": "string — specific, actionable explanation with evidence",
        "evidence": "string — cite the metric that proves this",
        "expected_impact": "string — what improvement to expect",
    },
    "weekly_goals": [{"goal": "string", "metric": "string", "how": "string"}],
    "drills": [{"name": "string", "description": "string", "sessions_per_day": "number"}],
    "deck_recommendation": {
        "verdict": "string — keep | switch | adjust",
        "reasoning": "string",
        "suggested_swap": "string or null",
    },
    "matchup_alerts": [{"archetype": "string", "win_rate": "number", "tip": "string"}],
    "tilt_note": "string or null — only if tilt_impact is significant",
    "confidence_builders": ["string"],
}

PROMPT_VERSION = "v1.2"


# ── Cache helpers ──────────────────────────────────────────────────────────────


def _cache_key(player_tag: str, window_days: int) -> str:
    """Cache key: player + weekly window (Mon-Sun)."""
    today = datetime.now(UTC).date()
    week_start = today - timedelta(days=today.weekday())
    raw = f"{player_tag}:{window_days}:{week_start}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# ── Main orchestration ─────────────────────────────────────────────────────────


async def generate_weekly_plan(
    player_tag: str,
    trophies: int,
    client: anthropic.Anthropic,
    force_regenerate: bool = False,
    window_days: int = 7,
) -> dict:
    """
    Generate (or return cached) weekly coaching plan.
    Only calls Claude when:
      - No cache exists for this week's window, OR
      - force_regenerate=True (user explicitly requested refresh)
    """
    cache_key = _cache_key(player_tag, window_days)

    if not force_regenerate:
        cached = await get_cached_coaching(player_tag, cache_key)
        if cached:
            cached["from_cache"] = True
            return cached

    # 1. Fetch battles from SQLite
    battles = await get_recent_battles(player_tag, limit=100)

    # 2. Compute player state deterministically — no Claude involvement
    player_state = compute_player_state(player_tag, trophies, battles)

    # 3. Build prompt with pre-computed signals
    user_prompt = f"""Generate a weekly coaching plan for this Clash Royale player.

PLAYER STATE (pre-computed analytics — use this as ground truth):
{player_state.to_claude_prompt()}

OUTPUT SCHEMA (return strict JSON matching exactly):
{json.dumps(WEEKLY_PLAN_SCHEMA, indent=2)}"""

    # 4. Call Claude with prompt caching on system prompt
    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1500,
        system=[
            {
                "type": "text",
                "text": COACHING_SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},  # Anthropic prompt caching
            }
        ],
        messages=[{"role": "user", "content": user_prompt}],
    )

    raw_text = response.content[0].text.strip()

    # 5. Parse and validate JSON output
    try:
        # Strip markdown code fences if present
        if raw_text.startswith("```"):
            raw_text = raw_text.split("```")[1]
            raw_text = raw_text.removeprefix("json")
        plan = json.loads(raw_text)
    except json.JSONDecodeError:
        plan = {"error": "JSON parse failed", "raw": raw_text[:500]}

    # 6. Store with versioning
    output = {
        "player_tag": player_tag,
        "cache_key": cache_key,
        "plan": plan,
        "player_state_snapshot": asdict(player_state),
        "prompt_version": PROMPT_VERSION,
        "model": response.model,
        "tokens_used": response.usage.input_tokens + response.usage.output_tokens,
        "cache_read_tokens": getattr(response.usage, "cache_read_input_tokens", 0),
        "cache_created_tokens": getattr(response.usage, "cache_creation_input_tokens", 0),
        "generated_at": datetime.now(UTC).isoformat(),
        "from_cache": False,
    }

    await save_coaching_output(player_tag, cache_key, output)
    return output


async def answer_coaching_question(
    player_tag: str,
    trophies: int,
    question: str,
    client: anthropic.Anthropic,
    conversation_history: list[dict] | None = None,
):
    """
    Q&A coaching: stream a response grounded in the player's analytics.
    Uses the same player_state context — never invents data.
    """
    battles = await get_recent_battles(player_tag, limit=100)
    player_state = compute_player_state(player_tag, trophies, battles)

    context_prompt = f"""PLAYER STATE (use ONLY this data to answer questions):
{player_state.to_claude_prompt()}

Answer the player's question below. Be specific, cite metrics, acknowledge low-confidence signals."""

    messages = conversation_history[-8:] if conversation_history else []
    messages.append({"role": "user", "content": question})

    with client.messages.stream(
        model="claude-sonnet-4-6",
        max_tokens=600,
        system=[
            {
                "type": "text",
                "text": COACHING_SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            },
            {
                "type": "text",
                "text": context_prompt,
            },
        ],
        messages=messages,
    ) as stream:
        for text in stream.text_stream:
            yield text

        final = stream.get_final_message()
        yield f"\n\n__DONE__{json.dumps({'tokens': final.usage.input_tokens + final.usage.output_tokens, 'model': final.model})}"
