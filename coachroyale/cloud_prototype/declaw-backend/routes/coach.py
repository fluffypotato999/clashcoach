"""ClashCoach AI -- Coaching Routes.

Endpoints for weekly plans, Q&A coaching, and chat sessions.
"""

from flask import Blueprint, jsonify, request

from services.clash_api import fetch_battle_log, fetch_player, normalise_battle
from services.coaching import (
    answer_coaching_question,
    chat_coaching_session,
    generate_weekly_plan,
)

coach_bp = Blueprint("coach", __name__)


def _fetch_normalised_battles(
    tag: str,
) -> tuple[list[dict], dict | None, int]:
    """Fetch player and battles from Supercell API and normalise.

    Args:
        tag: Clash Royale player tag.

    Returns:
        Tuple of (normalised_battles, player_data, status_code).
    """
    player_data, player_status = fetch_player(tag)
    if player_status != 200:
        return [], player_data, player_status

    raw_battles, battle_status = fetch_battle_log(tag)
    if battle_status != 200:
        return [], raw_battles, battle_status

    player_tag = player_data.get("tag", tag)
    battles = (
        [
            b
            for raw in raw_battles
            if (b := normalise_battle(raw, player_tag)) is not None
        ]
        if isinstance(raw_battles, list)
        else []
    )

    return battles, player_data, 200


@coach_bp.route("/api/coach/weekly-plan/<tag>", methods=["POST"])
def weekly_plan(tag: str):
    """Generate or return a cached weekly coaching plan.

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON weekly coaching plan.
    """
    data = request.get_json(silent=True) or {}
    force_regenerate = data.get("force_regenerate", False)
    cached_plan = data.get("cached_plan")

    battles, player_data, status = _fetch_normalised_battles(tag)
    if status != 200:
        return jsonify(player_data), status

    trophies = player_data.get("trophies", 0)
    player_tag = player_data.get("tag", tag)

    try:
        result = generate_weekly_plan(
            player_tag=player_tag,
            trophies=trophies,
            battles=battles,
            force_regenerate=force_regenerate,
            cached_plan=cached_plan,
        )
        return jsonify(result), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@coach_bp.route("/api/coach/question/<tag>", methods=["POST"])
def coaching_question(tag: str):
    """Answer a Q&A coaching question (non-streaming).

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON coaching answer with usage metadata.
    """
    data = request.get_json()
    if not data or "question" not in data:
        return jsonify({"error": "Request body must include 'question'"}), 400

    question = data["question"]
    conversation_history = data.get("conversation_history")

    battles, player_data, status = _fetch_normalised_battles(tag)
    if status != 200:
        return jsonify(player_data), status

    trophies = player_data.get("trophies", 0)
    player_tag = player_data.get("tag", tag)

    try:
        result = answer_coaching_question(
            player_tag=player_tag,
            trophies=trophies,
            question=question,
            battles=battles,
            conversation_history=conversation_history,
        )
        return jsonify(result), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@coach_bp.route("/api/coach/chat", methods=["POST"])
def coaching_chat():
    """Run a conversational coaching session.

    Returns:
        JSON assistant response with usage metadata.
    """
    data = request.get_json()
    if not data or "messages" not in data or "tag" not in data:
        return jsonify({"error": "Request body must include 'tag' and 'messages'"}), 400

    tag = data["tag"]
    messages = data["messages"]

    battles, player_data, status = _fetch_normalised_battles(tag)
    if status != 200:
        return jsonify(player_data), status

    trophies = player_data.get("trophies", 0)
    player_tag = player_data.get("tag", tag)

    try:
        result = chat_coaching_session(
            player_tag=player_tag,
            trophies=trophies,
            messages=messages,
            battles=battles,
        )
        return jsonify(result), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@coach_bp.route("/api/coach/history/<tag>")
def coaching_history(tag: str):
    """Get coaching session history.

    In the cloud version this would query Supabase for stored
    coaching sessions. For now returns a placeholder indicating
    the feature is ready for Supabase integration.

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON placeholder with empty sessions list.
    """
    # TODO: Query Supabase for coaching history for this player tag
    cache_msg = (
        "Coaching history will be stored in Supabase. "
        "Send cached_plan in POST /api/coach/weekly-plan "
        "to use caching."
    )
    return jsonify(
        {
            "player_tag": tag if tag.startswith("#") else f"#{tag}",
            "sessions": [],
            "message": cache_msg,
        }
    ), 200
