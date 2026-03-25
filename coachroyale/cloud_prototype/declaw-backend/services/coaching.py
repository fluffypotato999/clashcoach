"""ClashCoach AI -- Coaching Service (Cloud / Flask).

Synchronous adaptation of POC coaching_orchestrator.py.

Manages Claude calls with:
  - Pre-computed player_state (not raw logs)
  - Prompt caching for stable system instructions
  - Structured JSON output for UI rendering
  - Weekly coaching plans and Q&A
"""

import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

import anthropic
from flask import current_app

from services.analytics import compute_player_state

# -- Prompt pack (stable -- eligible for prompt caching) -----------------------

COACHING_SYSTEM_PROMPT = (
    "You are ClashCoach AI, an elite Clash Royale coach "
    "powered by deterministic analytics.\n\n"
    "CRITICAL RULES:\n"
    "1. You ONLY reference data provided in the player_state "
    "JSON. Never invent stats.\n"
    "2. Always cite evidence: mention sample sizes, confidence "
    "levels, specific metrics.\n"
    "3. Prioritize ruthlessly -- identify the ONE thing that "
    "will move the needle most.\n"
    "4. Be specific: card names, elixir counts, trophy ranges, "
    "matchup names.\n"
    '5. If a metric has "low" confidence, say so and weight '
    "it less.\n\n"
    "CLASH ROYALE EXPERTISE:\n"
    "- Deep knowledge of all archetypes: Hog Cycle, Golem "
    "Beatdown, Lava Loon, Miner Control,\n"
    "  X-Bow Siege, Bridge Spam, Spell Bait, 3 Musketeers, "
    "Giant Double Prince, Mortar\n"
    "- Elixir management principles: positive trades, cycling, "
    "double elixir discipline\n"
    "- Tilt: mental fatigue degrades decision-making -- loss "
    "streaks compound\n"
    "- Deck stability: switching decks too often prevents "
    "mastery\n"
    "- Time-of-day effects: cognitive performance peaks vary "
    "by person\n\n"
    "OUTPUT FORMAT: Always return strict JSON matching the "
    "schema provided.\n"
    "Never add fields not in the schema. Never return prose "
    "outside JSON."
)

WEEKLY_PLAN_SCHEMA: dict = {
    "coaching_summary": ("string -- 2-3 sentence overview of current state"),
    "performance_verdict": ("string -- one of: improving | plateau | declining"),
    "confidence": "string -- low | medium | high",
    "top_priority": {
        "title": "string -- short label",
        "description": ("string -- specific, actionable explanation"),
        "evidence": "string -- cite the metric that proves this",
        "expected_impact": ("string -- what improvement to expect"),
    },
    "weekly_goals": [{"goal": "string", "metric": "string", "how": "string"}],
    "drills": [
        {
            "name": "string",
            "description": "string",
            "sessions_per_day": "number",
        }
    ],
    "deck_recommendation": {
        "verdict": "string -- keep | switch | adjust",
        "reasoning": "string",
        "suggested_swap": "string or null",
    },
    "matchup_alerts": [
        {
            "archetype": "string",
            "win_rate": "number",
            "tip": "string",
        }
    ],
    "tilt_note": ("string or null -- only if tilt_impact is significant"),
    "confidence_builders": ["string"],
}

PROMPT_VERSION = "v1.2"


# -- Cache helpers -------------------------------------------------------------


def _cache_key(player_tag: str, window_days: int) -> str:
    """Generate a weekly cache key for coaching plans.

    Args:
        player_tag: The player's Clash Royale tag.
        window_days: Window size in days (usually 7).

    Returns:
        Truncated SHA-256 hex digest.
    """
    today = datetime.now(UTC).date()
    week_start = today - timedelta(days=today.weekday())
    raw = f"{player_tag}:{window_days}:{week_start}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _get_anthropic_client() -> anthropic.Anthropic:
    """Create an Anthropic client using the app config.

    Returns:
        Configured Anthropic client instance.
    """
    api_key = current_app.config["ANTHROPIC_API_KEY"]
    return anthropic.Anthropic(api_key=api_key)


def _cached_system_block() -> list[dict]:
    """Build the cached system prompt block.

    Returns:
        List with a single ephemeral-cached system text block.
    """
    return [
        {
            "type": "text",
            "text": COACHING_SYSTEM_PROMPT,
            "cache_control": {"type": "ephemeral"},
        }
    ]


# -- Main orchestration (synchronous for Flask) --------------------------------


def generate_weekly_plan(
    player_tag: str,
    trophies: int,
    battles: list[dict],
    force_regenerate: bool = False,
    cached_plan: dict | None = None,
) -> dict:
    """Generate a weekly coaching plan from pre-fetched battles.

    Unlike the POC, this accepts battles directly (the route
    handler fetches them from Supabase). Caching is handled at
    the route level.

    Args:
        player_tag: Player's Clash Royale tag.
        trophies: Current trophy count.
        battles: List of normalised battle dicts.
        force_regenerate: If True, ignore cached_plan.
        cached_plan: Previously cached plan, or None.

    Returns:
        Dict containing the coaching plan and metadata.
    """
    if not force_regenerate and cached_plan:
        cached_plan["from_cache"] = True
        return cached_plan

    client = _get_anthropic_client()
    player_state = compute_player_state(player_tag, trophies, battles)

    user_prompt = (
        "Generate a weekly coaching plan for this "
        "Clash Royale player.\n\n"
        "PLAYER STATE (pre-computed analytics "
        "-- use this as ground truth):\n"
        f"{player_state.to_claude_prompt()}\n\n"
        "OUTPUT SCHEMA (return strict JSON matching "
        "exactly):\n"
        f"{json.dumps(WEEKLY_PLAN_SCHEMA, indent=2)}"
    )

    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1500,
        system=_cached_system_block(),
        messages=[{"role": "user", "content": user_prompt}],
    )

    raw_text = getattr(response.content[0], "text", "").strip()

    # Parse and validate JSON output
    try:
        if raw_text.startswith("```"):
            raw_text = raw_text.split("```")[1]
            raw_text = raw_text.removeprefix("json")
        plan = json.loads(raw_text)
    except json.JSONDecodeError:
        plan = {"error": "JSON parse failed", "raw": raw_text[:500]}

    cache_key = _cache_key(player_tag, 7)
    return {
        "player_tag": player_tag,
        "cache_key": cache_key,
        "plan": plan,
        "player_state_snapshot": asdict(player_state),
        "prompt_version": PROMPT_VERSION,
        "model": response.model,
        "tokens_used": (response.usage.input_tokens + response.usage.output_tokens),
        "cache_read_tokens": getattr(response.usage, "cache_read_input_tokens", 0),
        "cache_created_tokens": getattr(
            response.usage, "cache_creation_input_tokens", 0
        ),
        "generated_at": datetime.now(UTC).isoformat(),
        "from_cache": False,
    }


def answer_coaching_question(
    player_tag: str,
    trophies: int,
    question: str,
    battles: list[dict],
    conversation_history: list[dict] | None = None,
) -> dict:
    """Answer a Q&A coaching question grounded in analytics.

    Uses the same player_state context and never invents data.
    Non-streaming for Flask on shared hosting.

    Args:
        player_tag: Player's Clash Royale tag.
        trophies: Current trophy count.
        question: The player's question text.
        battles: List of normalised battle dicts.
        conversation_history: Previous messages, or None.

    Returns:
        Dict with answer text and usage metadata.
    """
    client = _get_anthropic_client()
    player_state = compute_player_state(player_tag, trophies, battles)

    context_prompt = (
        "PLAYER STATE (use ONLY this data to answer "
        "questions):\n"
        f"{player_state.to_claude_prompt()}\n\n"
        "Answer the player's question below. Be specific, "
        "cite metrics, acknowledge low-confidence signals."
    )

    messages = conversation_history[-8:] if conversation_history else []
    messages.append({"role": "user", "content": question})

    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=600,
        system=[
            *_cached_system_block(),
            {"type": "text", "text": context_prompt},
        ],
        messages=messages,
    )

    answer_text = getattr(response.content[0], "text", "").strip()

    return {
        "answer": answer_text,
        "tokens_used": (response.usage.input_tokens + response.usage.output_tokens),
        "cache_read_tokens": getattr(response.usage, "cache_read_input_tokens", 0),
        "model": response.model,
    }


def chat_coaching_session(
    player_tag: str,
    trophies: int,
    messages: list[dict],
    battles: list[dict],
) -> dict:
    """Run a conversational coaching session.

    Accepts full message history and returns the assistant's
    next response.

    Args:
        player_tag: Player's Clash Royale tag.
        trophies: Current trophy count.
        messages: Conversation message history.
        battles: List of normalised battle dicts.

    Returns:
        Dict with assistant response and usage metadata.
    """
    client = _get_anthropic_client()
    player_state = compute_player_state(player_tag, trophies, battles)

    context_prompt = (
        "PLAYER STATE (use ONLY this data "
        "-- never invent stats):\n"
        f"{player_state.to_claude_prompt()}\n\n"
        "You are in a coaching conversation. "
        "Be helpful, specific, and cite evidence."
    )

    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=800,
        system=[
            *_cached_system_block(),
            {"type": "text", "text": context_prompt},
        ],
        messages=messages[-10:],
    )

    return {
        "role": "assistant",
        "content": getattr(response.content[0], "text", "").strip(),
        "tokens_used": (response.usage.input_tokens + response.usage.output_tokens),
        "model": response.model,
    }
