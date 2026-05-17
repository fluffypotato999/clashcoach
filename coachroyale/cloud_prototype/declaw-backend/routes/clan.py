"""Clan information route."""

from flask import Blueprint, jsonify

from services.clash_api import get_clan

clan_bp = Blueprint("clan", __name__)


@clan_bp.route("/api/clan/<tag>")
def clan_info(tag: str):
    """Return clan profile data for the given tag.

    Args:
        tag: Clash Royale clan tag.

    Returns:
        JSON clan data and HTTP status code.
    """
    data, status = get_clan(tag)
    return jsonify(data), status
