"""Tests for the Clash Royale API client (services/clash_api.py)."""

from datetime import UTC, datetime

import pytest

from services.clash_api import (
    _extract_card_names,
    _parse_battle_time,
    _tower_damage_taken,
    classify_archetype,
    normalise_battle,
    normalise_player,
)

# -- normalise_battle ----------------------------------------------------------


def _make_raw_battle(
    player_crowns=2,
    opp_crowns=1,
    player_cards=None,
    opp_cards=None,
    team=True,
    opponent=True,
):
    """Build a minimal raw battle dict for testing normalise_battle.

    Args:
        player_crowns: Crowns won by the player.
        opp_crowns: Crowns won by the opponent.
        player_cards: List of card dicts for the player.
        opp_cards: List of card dicts for the opponent.
        team: Whether to include a team entry.
        opponent: Whether to include an opponent entry.

    Returns:
        A raw battle dict matching the CR API shape.
    """
    default_cards = [
        {"name": "Hog Rider", "level": 14, "iconUrls": {"medium": "url"}},
        {"name": "Musketeer", "level": 14, "iconUrls": {"medium": "url"}},
        {"name": "Ice Spirit", "level": 14, "iconUrls": {"medium": "url"}},
        {"name": "Skeletons", "level": 14, "iconUrls": {"medium": "url"}},
        {"name": "Cannon", "level": 14, "iconUrls": {"medium": "url"}},
        {"name": "Fireball", "level": 14, "iconUrls": {"medium": "url"}},
        {"name": "The Log", "level": 14, "iconUrls": {"medium": "url"}},
        {"name": "Ice Golem", "level": 14, "iconUrls": {"medium": "url"}},
    ]

    raw = {
        "gameMode": {"name": "CRL_Ladder"},
        "type": "PvP",
        "battleTime": "20260315T120000.000Z",
    }

    if team:
        raw["team"] = [
            {
                "tag": "#PLAYER1",
                "name": "TestPlayer",
                "crowns": player_crowns,
                "cards": player_cards if player_cards is not None else default_cards,
                "startingTrophies": 6500,
                "kingTowerHitPoints": 5000,
                "princessTowersHitPoints": [4000, 3000],
                "elixirLeaked": 1.5,
            }
        ]
    else:
        raw["team"] = []

    if opponent:
        raw["opponent"] = [
            {
                "tag": "#OPP1",
                "name": "Opponent",
                "crowns": opp_crowns,
                "cards": opp_cards if opp_cards is not None else default_cards,
                "startingTrophies": 6400,
                "kingTowerHitPoints": 3000,
                "princessTowersHitPoints": [2000],
                "elixirLeaked": 2.0,
            }
        ]
    else:
        raw["opponent"] = []

    return raw


def test_normalise_battle_victory(app):
    """Victory is correctly identified when player has more crowns."""
    with app.app_context():
        raw = _make_raw_battle(player_crowns=3, opp_crowns=1)
        result = normalise_battle(raw, "#PLAYER1")

    assert result is not None
    assert result["result"] == "victory"
    assert result["crowns_earned"] == 3
    assert result["crowns_lost"] == 1


def test_normalise_battle_defeat(app):
    """Defeat is correctly identified when opponent has more crowns."""
    with app.app_context():
        raw = _make_raw_battle(player_crowns=0, opp_crowns=2)
        result = normalise_battle(raw, "#PLAYER1")

    assert result is not None
    assert result["result"] == "defeat"


def test_normalise_battle_empty_team(app):
    """Returns None when team array is empty."""
    with app.app_context():
        raw = _make_raw_battle(team=False)
        result = normalise_battle(raw, "#PLAYER1")

    assert result is None


def test_normalise_battle_incomplete_deck(app):
    """Returns None when player has fewer than MIN_DECK_CARDS cards."""
    with app.app_context():
        few_cards = [
            {"name": "Hog Rider", "level": 14, "iconUrls": {"medium": "url"}},
            {"name": "Cannon", "level": 14, "iconUrls": {"medium": "url"}},
        ]
        raw = _make_raw_battle(player_cards=few_cards)
        result = normalise_battle(raw, "#PLAYER1")

    assert result is None


def test_normalise_battle_fields(app):
    """Normalized battle contains all expected fields."""
    with app.app_context():
        raw = _make_raw_battle()
        result = normalise_battle(raw, "#PLAYER1")

    assert result is not None
    expected_fields = {
        "id",
        "player_tag",
        "player_name",
        "opponent_tag",
        "opponent_name",
        "player_deck",
        "opponent_deck",
        "result",
        "crowns_earned",
        "crowns_lost",
        "trophy_change",
        "played_at",
        "game_mode",
        "elixir_leaked",
        "opp_elixir_leaked",
        "player_king_hp",
        "opp_king_hp",
    }
    assert expected_fields.issubset(result.keys())


# -- normalise_player ----------------------------------------------------------


def test_normalise_player(sample_player_data):
    """Extracts correct profile fields from raw player data."""
    result = normalise_player(sample_player_data)

    assert result["tag"] == "#TESTPLAYER"
    assert result["name"] == "TestKnight"
    assert result["trophies"] == 6500
    assert result["best_trophies"] == 7200
    assert result["wins"] == 5000
    assert result["losses"] == 4500
    assert result["battle_count"] == 12000
    assert len(result["current_deck"]) == 8
    assert "Hog Rider" in result["current_deck"]


def test_normalise_player_missing_fields():
    """Handles missing fields with sensible defaults."""
    result = normalise_player({})

    assert result["tag"] == ""
    assert result["name"] == ""
    assert result["trophies"] == 0
    assert result["current_deck"] == []


# -- _parse_battle_time --------------------------------------------------------


def test_parse_battle_time():
    """Converts CR API timestamp format to ISO 8601."""
    iso = _parse_battle_time("20260315T143022.000Z")

    assert "2026-03-15" in iso
    assert "14:30:22" in iso


def test_parse_battle_time_invalid():
    """Falls back to current time for invalid timestamps."""
    iso = _parse_battle_time("not-a-date")
    parsed = datetime.fromisoformat(iso)

    # Should be a recent datetime (within last minute)
    now = datetime.now(UTC)
    delta = abs((now - parsed).total_seconds())
    assert delta < 60


@pytest.mark.parametrize(
    "raw_time",
    [
        "",
        None,
        "garbage",
    ],
)
def test_parse_battle_time_edge_cases(raw_time):
    """Falls back gracefully for various invalid inputs."""
    iso = _parse_battle_time(raw_time)

    # Should still produce a parseable ISO string
    parsed = datetime.fromisoformat(iso)
    assert parsed.tzinfo is not None


# -- _tower_damage_taken -------------------------------------------------------


def test_tower_damage_taken():
    """Correct calculation with both princess towers surviving."""
    entry = {
        "kingTowerHitPoints": 8000,
        "princessTowersHitPoints": [5000, 4000],
    }
    result = _tower_damage_taken(entry)

    assert result["king_damage_taken"] == 9648 - 8000
    assert result["princess_towers_remaining"] == 2
    assert result["princess_damage_taken"] == (6000 - 5000) + (6000 - 4000)
    assert result["total_damage_taken"] == (9648 - 8000) + (6000 - 5000) + (6000 - 4000)


def test_tower_damage_taken_destroyed_towers():
    """Handles empty princess HPs list (falsy -> defaults to full HP)."""
    entry = {
        "kingTowerHitPoints": 2000,
        "princessTowersHitPoints": [],
    }
    result = _tower_damage_taken(entry)

    # Empty list is falsy, so the code falls back to [max, max] (no damage)
    assert result["princess_towers_remaining"] == 2
    assert result["princess_damage_taken"] == 0
    assert result["king_damage_taken"] == 9648 - 2000


def test_tower_damage_taken_one_destroyed():
    """Handles one princess tower destroyed, one surviving."""
    entry = {
        "kingTowerHitPoints": 9648,
        "princessTowersHitPoints": [3000],
    }
    result = _tower_damage_taken(entry)

    assert result["princess_towers_remaining"] == 1
    # 1 destroyed (6000) + 1 damaged (6000-3000)
    assert result["princess_damage_taken"] == 6000 + 3000
    assert result["king_damage_taken"] == 0


def test_tower_damage_taken_no_hp_data():
    """Falls back to max HP when tower data is missing."""
    entry = {}
    result = _tower_damage_taken(entry)

    # No damage taken (defaults to max HP on both)
    assert result["king_damage_taken"] == 0
    assert result["princess_damage_taken"] == 0
    assert result["princess_towers_remaining"] == 2


# -- _extract_card_names -------------------------------------------------------


def test_extract_card_names():
    """Extracts correct card name list from a team entry."""
    entry = {
        "cards": [
            {"name": "Hog Rider", "level": 14},
            {"name": "Cannon", "level": 14},
            {"name": "Fireball", "level": 14},
        ]
    }
    names = _extract_card_names(entry)

    assert names == ["Hog Rider", "Cannon", "Fireball"]


def test_extract_card_names_empty():
    """Returns empty list when no cards are present."""
    assert _extract_card_names({}) == []
    assert _extract_card_names({"cards": []}) == []


def test_extract_card_names_missing_name():
    """Skips cards that have no name field."""
    entry = {
        "cards": [
            {"name": "Hog Rider", "level": 14},
            {"level": 14},  # missing name
            {"name": "", "level": 14},  # empty name
        ]
    }
    names = _extract_card_names(entry)

    assert names == ["Hog Rider"]


# -- classify_archetype (from clash_api module) --------------------------------


def test_classify_archetype_from_api():
    """Works with card names as they appear in real API data."""
    deck = [
        "Hog Rider",
        "Musketeer",
        "Ice Spirit",
        "Skeletons",
        "Cannon",
        "Fireball",
        "The Log",
        "Ice Golem",
    ]
    assert classify_archetype(deck) == "Hog Cycle"


def test_classify_archetype_from_api_unknown():
    """Returns Other for unrecognized decks from the API module."""
    deck = [
        "Electro Giant",
        "Tornado",
        "Lightning",
        "Royal Ghost",
        "Bomber",
        "Barbarian Barrel",
        "Fisherman",
        "Hunter",
    ]
    assert classify_archetype(deck) == "Other"
