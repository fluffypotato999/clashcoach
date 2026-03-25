"""Player profile, battles, sync, and chest routes."""

from flask import Blueprint, jsonify

from services.clash_api import (
    fetch_battle_log,
    fetch_player,
    get_player_upcoming_chests,
    normalise_battle,
    normalise_player,
)

player_bp = Blueprint("player", __name__)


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


@player_bp.route("/api/player/<tag>")
def player_profile(tag: str):
    """GET player profile with normalisation.

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON normalised player profile.
    """
    raw_data, status = fetch_player(tag)
    if status != 200:
        return jsonify(raw_data), status

    normalised = normalise_player(raw_data)
    return jsonify(normalised), 200


@player_bp.route("/api/player/<tag>/battles")
def player_battles(tag: str):
    """GET player battles with normalisation.

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON list of normalised battles.
    """
    player_data, player_status = fetch_player(tag)
    if player_status != 200:
        return jsonify(player_data), player_status

    raw_battles, battle_status = fetch_battle_log(tag)
    if battle_status != 200:
        return jsonify(raw_battles), battle_status

    player_tag = player_data.get("tag", tag)
    normalised = _normalise_battles(raw_battles, player_tag)
    return jsonify(normalised), 200


@player_bp.route("/api/player/<tag>/sync", methods=["POST"])
def player_sync(tag: str):
    """Sync from Supercell API: fetch, normalise, and return data.

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON with normalised player, battles, and sync count.
    """
    player_data, player_status = fetch_player(tag)
    if player_status != 200:
        return jsonify(player_data), player_status

    raw_battles, battle_status = fetch_battle_log(tag)
    if battle_status != 200:
        return jsonify(raw_battles), battle_status

    player_tag = player_data.get("tag", tag)
    normalised_player = normalise_player(player_data)
    normalised_battles = _normalise_battles(raw_battles, player_tag)

    return jsonify(
        {
            "player": normalised_player,
            "battles": normalised_battles,
            "battles_synced": len(normalised_battles),
        }
    ), 200


@player_bp.route("/api/player/<tag>/chests")
def player_chests(tag: str):
    """Return upcoming chest sequence for a player.

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON chest data and HTTP status code.
    """
    data, status = get_player_upcoming_chests(tag)
    return jsonify(data), status
