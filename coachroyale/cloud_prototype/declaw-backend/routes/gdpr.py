"""ClashCoach AI -- GDPR Routes.

Data export and erasure endpoints for GDPR compliance.
In the cloud version, these operate against Supabase.
"""

from datetime import UTC, datetime

from flask import Blueprint, jsonify

gdpr_bp = Blueprint("gdpr", __name__)


def _normalise_tag(tag: str) -> str:
    """Ensure a player tag starts with '#'.

    Args:
        tag: Raw player tag, possibly without the leading hash.

    Returns:
        Tag guaranteed to start with '#'.
    """
    return tag if tag.startswith("#") else f"#{tag}"


@gdpr_bp.route("/api/gdpr/export/<tag>")
def gdpr_export(tag: str):
    """Export all player data (GDPR Article 20 -- data portability).

    In production, this queries Supabase for player profile data,
    stored battles, coaching sessions, and analytics snapshots.
    Returns everything as a single JSON payload.

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON export bundle with metadata.
    """
    player_tag = _normalise_tag(tag)

    # TODO: Replace with actual Supabase queries when integrated
    export = {
        "export_metadata": {
            "player_tag": player_tag,
            "exported_at": datetime.now(UTC).isoformat(),
            "format_version": "1.0",
        },
        "player_profile": None,
        "battles": [],
        "coaching_sessions": [],
        "analytics_snapshots": [],
    }

    return jsonify(export), 200


@gdpr_bp.route("/api/gdpr/erase/<tag>", methods=["DELETE"])
def gdpr_erase(tag: str):
    """Delete all player data (GDPR Article 17 -- right to erasure).

    In production, this deletes from Supabase in dependency order:
    coaching_outputs, analytics_snapshots, battles, then players.

    Args:
        tag: Clash Royale player tag.

    Returns:
        JSON confirmation of the erasure request.
    """
    player_tag = _normalise_tag(tag)

    # TODO: Replace with actual Supabase deletions when integrated
    return jsonify(
        {
            "player_tag": player_tag,
            "erased_at": datetime.now(UTC).isoformat(),
            "status": "erased",
            "message": ("All player data has been scheduled for deletion."),
        }
    ), 200
