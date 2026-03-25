"""Tests for the analytics engine (services/analytics.py)."""

import json

import pytest

from services.analytics import (
    _classify_time_slot,
    classify_archetype,
    compute_player_state,
    confidence_label,
    deck_analysis,
    deck_hash,
    linear_regression_slope,
    matchup_analysis,
    rolling_win_rate,
    tilt_analysis,
    time_slot_analysis,
    win_rate_variance,
)

# -- compute_player_state ------------------------------------------------------


def test_compute_player_state_empty_battles():
    """Returns a zeroed-out state when no battles are provided."""
    state = compute_player_state("#TEST", 5000, [])

    assert state.player_tag == "#TEST"
    assert state.trophies == 5000
    assert state.total_battles == 0
    assert state.win_rate_overall == 0.0
    assert state.best_deck is None
    assert state.worst_matchups == []
    assert state.tilt_win_rate is None
    assert state.result_volatility == "stable"


def test_compute_player_state_with_battles(sample_battles):
    """Returns correct win rates and populated fields with real data."""
    state = compute_player_state("#TESTPLAYER", 6500, sample_battles)

    assert state.player_tag == "#TESTPLAYER"
    assert state.total_battles == 50
    assert state.battles_analyzed == 50
    assert 0.0 <= state.win_rate_overall <= 1.0
    assert state.win_rate_last_10 is not None
    assert state.win_rate_last_20 is not None
    assert state.trend_direction in ("improving", "plateau", "declining")
    assert state.computed_at  # non-empty timestamp


# -- rolling_win_rate ----------------------------------------------------------


def test_rolling_win_rate():
    """Correct windowed calculation for a known sequence."""
    results = [1, 1, 0, 1, 0, 1, 1, 1, 0, 1]
    rate = rolling_win_rate(results, 10)

    assert rate == pytest.approx(0.7, abs=0.001)


def test_rolling_win_rate_insufficient_data():
    """Returns None when data is less than half the window."""
    results = [1, 0]
    rate = rolling_win_rate(results, 10)

    assert rate is None


@pytest.mark.parametrize(
    ("results", "window", "expected"),
    [
        ([1, 1, 1, 1, 1], 10, pytest.approx(1.0)),
        ([0, 0, 0, 0, 0], 10, pytest.approx(0.0)),
        ([1, 0, 1, 0, 1, 0], 6, pytest.approx(0.5)),
    ],
)
def test_rolling_win_rate_parametrized(results, window, expected):
    """Parametrized rolling win rate edge cases."""
    assert rolling_win_rate(results, window) == expected


# -- linear_regression_slope ---------------------------------------------------


def test_linear_regression_slope_improving():
    """Positive slope for a sequence trending toward wins."""
    results = [0, 0, 0, 1, 1, 1, 1, 1]
    slope = linear_regression_slope(results)

    assert slope > 0


def test_linear_regression_slope_declining():
    """Negative slope for a sequence trending toward losses."""
    results = [1, 1, 1, 1, 0, 0, 0, 0]
    slope = linear_regression_slope(results)

    assert slope < 0


def test_linear_regression_slope_insufficient_data():
    """Returns 0.0 when fewer than MIN_TREND_GAMES results exist."""
    results = [1, 0, 1]
    slope = linear_regression_slope(results)

    assert slope == 0.0


# -- classify_archetype --------------------------------------------------------


def test_classify_archetype_hog_cycle():
    """Matches Hog Cycle when key cards are present."""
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


def test_classify_archetype_golem_beatdown():
    """Matches Golem Beatdown when key cards are present."""
    deck = [
        "Golem",
        "Night Witch",
        "Baby Dragon",
        "Mega Minion",
        "Tornado",
        "Lightning",
        "Barbarian Barrel",
        "Lumberjack",
    ]
    assert classify_archetype(deck) == "Golem Beatdown"


def test_classify_archetype_unknown():
    """Returns 'Other' for unrecognized deck compositions."""
    deck = [
        "Mirror",
        "Clone",
        "Rage",
        "Freeze",
        "Heal Spirit",
        "Elixir Collector",
        "Dart Goblin",
        "Royal Ghost",
    ]
    assert classify_archetype(deck) == "Other"


@pytest.mark.parametrize(
    ("deck", "expected"),
    [
        (
            [
                "Goblin Barrel",
                "Princess",
                "Goblin Gang",
                "Knight",
                "Rocket",
                "The Log",
                "Ice Spirit",
                "Inferno Tower",
            ],
            "Spell Bait",
        ),
        (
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
            "X-Bow Siege",
        ),
        (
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
            "Lava Loon",
        ),
    ],
)
def test_classify_archetype_parametrized(deck, expected):
    """Parametrized archetype classification for various decks."""
    assert classify_archetype(deck) == expected


# -- deck_hash -----------------------------------------------------------------


def test_deck_hash_deterministic():
    """Same cards in different order produce the same hash."""
    deck_a = ["Hog Rider", "Cannon", "Skeletons", "Fireball"]
    deck_b = ["Fireball", "Skeletons", "Hog Rider", "Cannon"]

    assert deck_hash(deck_a) == deck_hash(deck_b)


def test_deck_hash_case_insensitive():
    """Hash is case-insensitive."""
    deck_a = ["Hog Rider", "Cannon"]
    deck_b = ["hog rider", "CANNON"]

    assert deck_hash(deck_a) == deck_hash(deck_b)


# -- tilt_analysis -------------------------------------------------------------


def test_tilt_analysis_no_tilt():
    """No tilt detected when there are no consecutive losses."""
    battles = [{"result": "victory"} for _ in range(10)]
    tilt_wr, baseline, impact, _conf = tilt_analysis(battles)

    assert tilt_wr is None
    assert impact is None
    assert baseline == pytest.approx(1.0)


def test_tilt_analysis_with_tilt():
    """Detects tilt after a streak of consecutive losses."""
    # L L W L L W L L L W  -> games after 2-loss streaks: indices 2,5,8,9
    results = [
        "defeat",
        "defeat",
        "victory",
        "defeat",
        "defeat",
        "victory",
        "defeat",
        "defeat",
        "defeat",
        "victory",
    ]
    battles = [{"result": r} for r in results]
    tilt_wr, baseline, impact, _conf = tilt_analysis(battles)

    assert tilt_wr is not None
    assert impact is not None
    assert isinstance(baseline, float)


# -- time_slot_analysis --------------------------------------------------------


@pytest.mark.parametrize(
    ("hour", "expected"),
    [
        (3, "night"),
        (8, "morning"),
        (14, "afternoon"),
        (20, "evening"),
        (0, "night"),
        (6, "morning"),
        (12, "afternoon"),
        (18, "evening"),
        (23, "evening"),
    ],
)
def test_time_slot_classification(hour, expected):
    """Correct slot assignment for various UTC hours."""
    assert _classify_time_slot(hour) == expected


def test_time_slot_analysis_with_battles(sample_battles):
    """Returns slot data with games and win rates for sufficient sample."""
    data = time_slot_analysis(sample_battles)

    for slot_name, slot_data in data.items():
        assert slot_name in ("morning", "afternoon", "evening", "night")
        assert slot_data["games"] >= 3
        assert 0.0 <= slot_data["win_rate"] <= 1.0
        assert slot_data["confidence"] in ("low", "medium", "high")


# -- deck_analysis -------------------------------------------------------------


def test_deck_analysis(sample_battles):
    """Returns correct win rates per deck with stability score."""
    stats, stability, unique_20 = deck_analysis(sample_battles)

    assert isinstance(stats, list)
    assert 0.0 <= stability <= 1.0
    assert unique_20 >= 1

    for deck_stat in stats:
        assert deck_stat.games >= 3
        assert 0.0 <= deck_stat.win_rate <= 1.0


# -- matchup_analysis ----------------------------------------------------------


def test_matchup_analysis(sample_battles):
    """Returns archetype win rates sorted worst-first."""
    stats = matchup_analysis(sample_battles)

    assert isinstance(stats, list)
    # Sorted by win_rate ascending
    win_rates = [m.win_rate for m in stats]
    assert win_rates == sorted(win_rates)

    for m in stats:
        assert m.games >= 4  # MIN_MATCHUP_GAMES
        assert 0.0 <= m.win_rate <= 1.0
        assert m.confidence in ("low", "medium", "high")
        assert m.trend in ("improving", "stable", "declining")


# -- win_rate_variance ---------------------------------------------------------


@pytest.mark.parametrize(
    ("results", "expected_label"),
    [
        ([1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1], "stable"),
        ([1, 0] * 20, "stable"),
    ],
)
def test_win_rate_variance(results, expected_label):
    """Classifies variance as stable/moderate/volatile."""
    var, label = win_rate_variance(results)

    assert isinstance(var, float)
    assert label == expected_label


def test_win_rate_variance_insufficient_data():
    """Returns stable for too few data points."""
    var, label = win_rate_variance([1, 0, 1])

    assert var == 0.0
    assert label == "stable"


# -- confidence_label ----------------------------------------------------------


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (0, "low"),
        (2, "low"),
        (3, "low"),
        (4, "medium"),
        (10, "medium"),
        (14, "medium"),
        (15, "high"),
        (100, "high"),
    ],
)
def test_confidence_label(n, expected):
    """Correct confidence tier for various sample sizes."""
    assert confidence_label(n) == expected


# -- PlayerState.to_claude_prompt ----------------------------------------------


def test_player_state_to_claude_prompt(sample_battles):
    """Prompt output excludes evidence and raw slope."""
    state = compute_player_state("#TESTPLAYER", 6500, sample_battles)
    prompt = state.to_claude_prompt()
    parsed = json.loads(prompt)

    assert "evidence" not in parsed
    assert "win_rate_slope" not in parsed
    assert "player_tag" in parsed
