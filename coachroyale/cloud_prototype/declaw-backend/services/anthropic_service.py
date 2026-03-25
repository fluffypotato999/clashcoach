"""ClashCoach AI -- Anthropic Service (Cloud / Flask).

Upgraded to use the POC's prompt caching, structured tool_use for
battle analysis and matchup preview.
"""

import json
from dataclasses import asdict

import anthropic
from flask import current_app

from services.analytics import compute_player_state
from services.coaching import COACHING_SYSTEM_PROMPT

# -- Tool schemas for structured output ----------------------------------------

BATTLE_ANALYSIS_TOOL: dict = {
    "name": "battle_analysis_report",
    "description": ("Structured coaching report for a single battle."),
    "input_schema": {
        "type": "object",
        "properties": {
            "verdict": {
                "type": "string",
                "description": (
                    "One of: well_played | close_loss | misplay | outmatched"
                ),
            },
            "key_moment": {
                "type": "string",
                "description": ("The single most impactful play or mistake"),
            },
            "elixir_assessment": {
                "type": "string",
                "description": ("Assessment of elixir management"),
            },
            "tower_damage_analysis": {
                "type": "string",
                "description": ("Analysis of tower damage given vs taken"),
            },
            "matchup_type": {
                "type": "string",
                "description": ("How this matchup plays out at a high level"),
            },
            "improvement_tip": {
                "type": "string",
                "description": ("One specific, actionable tip"),
            },
            "confidence": {
                "type": "string",
                "enum": ["low", "medium", "high"],
                "description": ("Confidence given the data available"),
            },
        },
        "required": [
            "verdict",
            "key_moment",
            "elixir_assessment",
            "tower_damage_analysis",
            "matchup_type",
            "improvement_tip",
            "confidence",
        ],
    },
}

MATCHUP_PREVIEW_TOOL: dict = {
    "name": "matchup_preview",
    "description": (
        "Pre-game matchup analysis with win probability and phase strategy."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "win_probability": {
                "type": "number",
                "description": ("Estimated win probability 0.0-1.0"),
            },
            "matchup_type": {
                "type": "string",
                "description": ("Favoured | Even | Unfavoured | Hard counter"),
            },
            "early_game_plan": {
                "type": "string",
                "description": ("Strategy for first 60 seconds"),
            },
            "mid_game_plan": {
                "type": "string",
                "description": ("Strategy for single elixir phase"),
            },
            "double_elixir_plan": {
                "type": "string",
                "description": ("Strategy for double/triple elixir"),
            },
            "key_interactions": {
                "type": "array",
                "items": {"type": "string"},
                "description": ("Critical card-vs-card interactions"),
            },
            "win_condition_strategy": {
                "type": "string",
                "description": (
                    "How to apply the win condition against this opponent deck"
                ),
            },
        },
        "required": [
            "win_probability",
            "matchup_type",
            "early_game_plan",
            "mid_game_plan",
            "double_elixir_plan",
            "key_interactions",
            "win_condition_strategy",
        ],
    },
}

DECK_ANALYSIS_TOOL: dict = {
    "name": "deck_analysis",
    "description": "Deck analysis for a specific game mode.",
    "input_schema": {
        "type": "object",
        "properties": {
            "average_elixir": {
                "type": "number",
                "description": "Average elixir cost of the deck",
            },
            "archetype": {
                "type": "string",
                "description": "Classified archetype of the deck",
            },
            "strengths": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Key strengths of this deck",
            },
            "weaknesses": {
                "type": "array",
                "items": {"type": "string"},
                "description": ("Key weaknesses and hard counters"),
            },
            "synergies": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Notable card synergies",
            },
            "game_mode_fit": {
                "type": "string",
                "description": ("How suited this deck is for the specified game mode"),
            },
            "suggested_swaps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "remove": {"type": "string"},
                        "add": {"type": "string"},
                        "reason": {"type": "string"},
                    },
                },
                "description": "Suggested card swaps",
            },
        },
        "required": [
            "average_elixir",
            "archetype",
            "strengths",
            "weaknesses",
            "synergies",
            "game_mode_fit",
            "suggested_swaps",
        ],
    },
}


# -- Client helper -------------------------------------------------------------


def _get_client() -> anthropic.Anthropic:
    """Create an Anthropic client from app config.

    Returns:
        Configured Anthropic client instance.
    """
    api_key = current_app.config["ANTHROPIC_API_KEY"]
    return anthropic.Anthropic(api_key=api_key)


def _cached_system_block() -> list[dict]:
    """Build the cached system prompt block.

    Returns:
        List containing a single system text block with
        ephemeral cache control.
    """
    return [
        {
            "type": "text",
            "text": COACHING_SYSTEM_PROMPT,
            "cache_control": {"type": "ephemeral"},
        }
    ]


def _extract_tool_use(response) -> dict | None:
    """Extract the first tool_use block from a response.

    Args:
        response: Anthropic API message response.

    Returns:
        The tool input dict, or None if no tool_use found.
    """
    for block in response.content:
        if getattr(block, "type", None) == "tool_use":
            return block.input
    return None


# -- Analysis functions --------------------------------------------------------


def analyze_player(player_data: dict, battle_log: list[dict]) -> tuple[dict, int]:
    """Full player analysis using analytics engine plus Claude.

    Computes PlayerState deterministically, then asks Claude for
    a coaching report.

    Args:
        player_data: Raw player profile dict.
        battle_log: List of normalised battle dicts.

    Returns:
        Tuple of (analysis result dict, HTTP status code).
    """
    api_key = current_app.config["ANTHROPIC_API_KEY"]
    if not api_key:
        return {"error": "Anthropic API key not configured"}, 500

    client = _get_client()
    player_tag = player_data.get("tag", "")
    trophies = player_data.get("trophies", 0)

    player_state = compute_player_state(player_tag, trophies, battle_log)

    user_prompt = (
        "Analyze this Clash Royale player and provide "
        "a comprehensive coaching report.\n\n"
        "PLAYER STATE (pre-computed analytics "
        "-- use this as ground truth):\n"
        f"{player_state.to_claude_prompt()}\n\n"
        "Provide:\n"
        "1. **Player Overview** -- current standing, trend, "
        "confidence level\n"
        "2. **Deck Analysis** -- best/worst deck performance, "
        "stability assessment\n"
        "3. **Matchup Insights** -- worst matchups with "
        "specific counter-strategies\n"
        "4. **Tilt Assessment** -- if tilt is detected, "
        "how severe and what to do\n"
        "5. **Priority Action** -- the ONE thing to focus "
        "on this week\n"
        "6. **Time-of-Day Insight** -- when to play for "
        "best results"
    )

    try:
        message = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1200,
            system=_cached_system_block(),
            messages=[{"role": "user", "content": user_prompt}],
        )
        analysis_text = getattr(message.content[0], "text", "")
        return {
            "analysis": analysis_text,
            "player_state": asdict(player_state),
            "tokens_used": (message.usage.input_tokens + message.usage.output_tokens),
            "cache_read_tokens": getattr(message.usage, "cache_read_input_tokens", 0),
        }, 200
    except anthropic.APIError as exc:
        return {"error": f"Anthropic API error: {exc.message}"}, 502
    except Exception as exc:
        return {"error": str(exc)}, 500


def analyze_single_battle(
    battle: dict,
) -> tuple[dict, int]:
    """Analyze a single battle with structured tool_use output.

    Args:
        battle: Normalised battle dict.

    Returns:
        Tuple of (analysis result dict, HTTP status code).
    """
    client = _get_client()

    user_prompt = (
        "Analyze this single Clash Royale battle and return "
        "a structured coaching report.\n\n"
        "BATTLE DATA:\n"
        f"{json.dumps(battle, indent=2, default=str)}\n\n"
        "Use the battle_analysis_report tool to return "
        "your analysis."
    )

    try:
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=800,
            system=_cached_system_block(),
            messages=[{"role": "user", "content": user_prompt}],
            tools=[BATTLE_ANALYSIS_TOOL],
            tool_choice={
                "type": "tool",
                "name": "battle_analysis_report",
            },
        )

        tool_input = _extract_tool_use(response)
        if tool_input is not None:
            return {
                "report": tool_input,
                "tokens_used": (
                    response.usage.input_tokens + response.usage.output_tokens
                ),
            }, 200

        return {"error": "No structured output returned"}, 500
    except anthropic.APIError as exc:
        return {"error": f"Anthropic API error: {exc.message}"}, 502
    except Exception as exc:
        return {"error": str(exc)}, 500


def analyze_matchup(
    player_deck: list[str], opponent_deck: list[str]
) -> tuple[dict, int]:
    """Pre-game matchup analysis using structured tool_use.

    Returns win probability and phase-by-phase strategy.

    Args:
        player_deck: List of player card names.
        opponent_deck: List of opponent card names.

    Returns:
        Tuple of (matchup preview dict, HTTP status code).
    """
    client = _get_client()
    from services.clash_api import classify_archetype

    player_archetype = classify_archetype(player_deck)
    opp_archetype = classify_archetype(opponent_deck)

    user_prompt = (
        "Provide a pre-game matchup analysis for this "
        "Clash Royale matchup.\n\n"
        f"PLAYER DECK: {', '.join(player_deck)}\n"
        f"PLAYER ARCHETYPE: {player_archetype}\n\n"
        f"OPPONENT DECK: {', '.join(opponent_deck)}\n"
        f"OPPONENT ARCHETYPE: {opp_archetype}\n\n"
        "Use the matchup_preview tool to return your "
        "analysis with phase-by-phase strategy."
    )

    try:
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=800,
            system=_cached_system_block(),
            messages=[{"role": "user", "content": user_prompt}],
            tools=[MATCHUP_PREVIEW_TOOL],
            tool_choice={
                "type": "tool",
                "name": "matchup_preview",
            },
        )

        tool_input = _extract_tool_use(response)
        if tool_input is not None:
            return {
                "preview": tool_input,
                "player_archetype": player_archetype,
                "opponent_archetype": opp_archetype,
                "tokens_used": (
                    response.usage.input_tokens + response.usage.output_tokens
                ),
            }, 200

        return {"error": "No structured output returned"}, 500
    except anthropic.APIError as exc:
        return {"error": f"Anthropic API error: {exc.message}"}, 502
    except Exception as exc:
        return {"error": str(exc)}, 500


def analyze_deck(deck: list[str], game_mode: str = "ladder") -> tuple[dict, int]:
    """Deck analysis for a specific game mode via tool_use.

    Args:
        deck: List of card name strings.
        game_mode: Target game mode (e.g. "ladder").

    Returns:
        Tuple of (deck analysis dict, HTTP status code).
    """
    client = _get_client()
    from services.clash_api import classify_archetype

    archetype = classify_archetype(deck)

    user_prompt = (
        f"Analyze this Clash Royale deck for {game_mode} "
        "play.\n\n"
        f"DECK: {', '.join(deck)}\n"
        f"DETECTED ARCHETYPE: {archetype}\n"
        f"GAME MODE: {game_mode}\n\n"
        "Use the deck_analysis tool to return your "
        "structured analysis."
    )

    try:
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=800,
            system=_cached_system_block(),
            messages=[{"role": "user", "content": user_prompt}],
            tools=[DECK_ANALYSIS_TOOL],
            tool_choice={
                "type": "tool",
                "name": "deck_analysis",
            },
        )

        tool_input = _extract_tool_use(response)
        if tool_input is not None:
            return {
                "analysis": tool_input,
                "archetype": archetype,
                "tokens_used": (
                    response.usage.input_tokens + response.usage.output_tokens
                ),
            }, 200

        return {"error": "No structured output returned"}, 500
    except anthropic.APIError as exc:
        return {"error": f"Anthropic API error: {exc.message}"}, 502
    except Exception as exc:
        return {"error": str(exc)}, 500
