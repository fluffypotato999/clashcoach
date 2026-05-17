"""Analysis routes for player, battle, matchup, and deck endpoints."""

from flask import Blueprint, jsonify, request

from services.anthropic_service import (
    analyze_deck,
    analyze_matchup,
    analyze_player,
    analyze_single_battle,
)
from services.clash_api import fetch_battle_log, fetch_player, normalise_battle

analyze_bp = Blueprint("analyze", __name__)


def _normalise_battles(raw_battles: list, player_tag: str) -> list[dict]:
    """Filter-map raw battles into normalised dicts, discarding None.

    Args:
        raw_battles: Raw battle entries from the Clash Royale API.
        player_tag: The player tag used to identify sides.

    Returns:
        List of normalised battle dicts (incomplete battles excluded).
    """
    if not isinstance(raw_battles, list):
        return []
    return [
        b for raw in raw_battles if (b := normalise_battle(raw, player_tag)) is not None
    ]


@analyze_bp.route("/api/analyze/<tag>")
def analyze(tag: str):
    """Compute PlayerState from battles then generate a coaching report.

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON coaching analysis and HTTP status code.
    """
    player_data, player_status = fetch_player(tag)
    if player_status != 200:
        return jsonify(player_data), player_status

    raw_battles, battle_status = fetch_battle_log(tag)
    if battle_status != 200:
        return jsonify(raw_battles), battle_status

    player_tag = player_data.get("tag", tag)
    battles = _normalise_battles(raw_battles, player_tag)

    analysis, analysis_status = analyze_player(player_data, battles)
    return jsonify(analysis), analysis_status


@analyze_bp.route("/api/analyze/battle", methods=["POST"])
def analyze_battle():
    """Analyze a single battle via structured tool_use.

    Returns:
        JSON coaching report for the battle.
    """
    data = request.get_json()
    if not data or "battle" not in data:
        return jsonify({"error": "Request body must include 'battle' object"}), 400

    result, status = analyze_single_battle(data["battle"])
    return jsonify(result), status


@analyze_bp.route("/api/analyze/matchup", methods=["POST"])
def matchup_preview():
    """Return win probability and phase-by-phase matchup strategy.

    Returns:
        JSON matchup preview with archetypes and strategy.
    """
    data = request.get_json()
    if not data or "player_deck" not in data or "opponent_deck" not in data:
        return jsonify(
            {
                "error": (
                    "Request body must include 'player_deck' and 'opponent_deck' arrays"
                ),
            }
        ), 400

    result, status = analyze_matchup(data["player_deck"], data["opponent_deck"])
    return jsonify(result), status


@analyze_bp.route("/api/analyze/deck", methods=["POST"])
def deck_analysis():
    """Analyze a deck for a given game mode.

    Returns:
        JSON deck analysis including strengths, weaknesses, and swaps.
    """
    data = request.get_json()
    if not data or "deck" not in data:
        return jsonify({"error": "Request body must include 'deck' array"}), 400

    game_mode = data.get("game_mode", "ladder")
    result, status = analyze_deck(data["deck"], game_mode)
    return jsonify(result), status
