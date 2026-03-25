"""Card catalogue route."""

from flask import Blueprint, jsonify

from services.clash_api import get_cards

cards_bp = Blueprint("cards", __name__)


@cards_bp.route("/api/cards")
def list_cards():
    """Return the full Clash Royale card catalogue.

    Returns:
        JSON list of cards and HTTP status code.
    """
    data, status = get_cards()
    return jsonify(data), status
