"""Shared test fixtures for the backend test suite."""

import json
import random

import pytest

from app import create_app


@pytest.fixture()
def app():
    """Create a Flask application instance for testing."""
    application = create_app()
    application.config["TESTING"] = True
    return application


@pytest.fixture()
def client(app):
    """Create a Flask test client."""
    return app.test_client()


@pytest.fixture()
def sample_player_data() -> dict:
    """Sample Clash Royale player profile data."""
    return {
        "tag": "#TESTPLAYER",
        "name": "TestKnight",
        "expLevel": 14,
        "trophies": 6500,
        "bestTrophies": 7200,
        "wins": 5000,
        "losses": 4500,
        "battleCount": 12000,
        "threeCrownWins": 2000,
        "challengeCardsWon": 500,
        "challengeMaxWins": 12,
        "tournamentCardsWon": 100,
        "tournamentBattleCount": 50,
        "warDayWins": 300,
        "donations": 150,
        "donationsReceived": 120,
        "totalDonations": 50000,
        "clan": {"tag": "#TESTCLAN", "name": "TestClan"},
        "arena": {"id": 54, "name": "Legendary Arena"},
        "leagueStatistics": {"currentSeason": {"trophies": 6500}},
        "currentDeck": [
            {
                "name": "Hog Rider",
                "level": 14,
                "iconUrls": {"medium": "https://example.com/hog.png"},
            },
            {
                "name": "Musketeer",
                "level": 14,
                "iconUrls": {"medium": "https://example.com/musk.png"},
            },
            {
                "name": "Ice Spirit",
                "level": 14,
                "iconUrls": {"medium": "https://example.com/ice.png"},
            },
            {
                "name": "Skeletons",
                "level": 14,
                "iconUrls": {"medium": "https://example.com/skel.png"},
            },
            {
                "name": "Cannon",
                "level": 14,
                "iconUrls": {"medium": "https://example.com/cannon.png"},
            },
            {
                "name": "Fireball",
                "level": 14,
                "iconUrls": {"medium": "https://example.com/fb.png"},
            },
            {
                "name": "The Log",
                "level": 14,
                "iconUrls": {"medium": "https://example.com/log.png"},
            },
            {
                "name": "Ice Golem",
                "level": 14,
                "iconUrls": {"medium": "https://example.com/ig.png"},
            },
        ],
    }


@pytest.fixture()
def sample_battles() -> list[dict]:
    """Sample normalized battle records for analytics testing."""
    rng = random.Random(42)

    battles = []
    decks = [
        [
            "Hog Rider",
            "Musketeer",
            "Ice Spirit",
            "Skeletons",
            "Cannon",
            "Fireball",
            "The Log",
            "Ice Golem",
        ],
        [
            "Golem",
            "Night Witch",
            "Baby Dragon",
            "Mega Minion",
            "Tornado",
            "Lightning",
            "Barbarian Barrel",
            "Lumberjack",
        ],
    ]
    opp_decks = [
        [
            "Golem",
            "Night Witch",
            "Baby Dragon",
            "Mega Minion",
            "Tornado",
            "Lightning",
            "Barbarian Barrel",
            "Lumberjack",
        ],
        [
            "Goblin Barrel",
            "Princess",
            "Goblin Gang",
            "Inferno Tower",
            "Knight",
            "Rocket",
            "The Log",
            "Ice Spirit",
        ],
        [
            "X-Bow",
            "Tesla",
            "Ice Wizard",
            "Tornado",
            "Fireball",
            "The Log",
            "Skeletons",
            "Ice Spirit",
        ],
        [
            "Lava Hound",
            "Balloon",
            "Lumberjack",
            "Mega Minion",
            "Tombstone",
            "Fireball",
            "Zap",
            "Guards",
        ],
    ]

    for i in range(50):
        result = "victory" if rng.random() > 0.45 else "defeat"
        battles.append(
            {
                "id": f"TESTPLAYER-battle-{i}",
                "player_tag": "#TESTPLAYER",
                "player_name": "TestKnight",
                "opponent_tag": f"#OPP{i}",
                "opponent_name": f"Opponent{i}",
                "player_deck": json.dumps(rng.choice(decks)),
                "opponent_deck": json.dumps(rng.choice(opp_decks)),
                "result": result,
                "crowns_earned": rng.randint(0, 3),
                "crowns_lost": rng.randint(0, 3),
                "duration_sec": 180,
                "trophy_change": 30 if result == "victory" else -18,
                "player_trophies": 6500 + (i * 5),
                "game_mode": "CRL_Ladder",
                "played_at": (
                    f"2026-03-{15 + (i // 5):02d}T{10 + (i % 12):02d}:00:00+00:00"
                ),
                "elixir_leaked": round(rng.uniform(0, 3), 2),
                "opp_elixir_leaked": round(rng.uniform(0, 3), 2),
                "player_king_hp": rng.randint(0, 9648),
                "player_princess_towers_remaining": rng.randint(0, 2),
                "player_tower_damage_taken": rng.randint(0, 15000),
                "opp_king_hp": rng.randint(0, 9648),
                "opp_princess_towers_remaining": rng.randint(0, 2),
                "opp_tower_damage_taken": rng.randint(0, 15000),
                "opponent_trophies": 6500 + rng.randint(-200, 200),
            }
        )
    return battles


@pytest.fixture()
def webhook_secret() -> str:
    """Test webhook signing secret."""
    return "test_webhook_secret_12345"
