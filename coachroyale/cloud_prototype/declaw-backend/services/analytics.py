"""ClashCoach AI -- Analytics Engine (Feature Builder).

Principle: "AI orchestrates, analytics proves"

Computes all signals deterministically from match history.
Claude receives compact player_state JSON -- never raw logs.
"""

import json
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

# -- Data classes --------------------------------------------------------------


@dataclass
class MatchupStat:
    """Win-rate stats for a single archetype matchup."""

    archetype: str
    games: int
    wins: int
    win_rate: float
    confidence: str  # "low" | "medium" | "high"
    trend: str  # "improving" | "stable" | "declining"


@dataclass
class DeckStat:
    """Per-deck performance statistics."""

    deck_hash: str
    cards: list[str]
    games: int
    wins: int
    win_rate: float
    confidence: str


@dataclass
class PlayerState:
    """Compact analytics snapshot sent to Claude as context."""

    player_tag: str
    trophies: int
    total_battles: int
    battles_analyzed: int
    computed_at: str

    # Rolling win rates
    win_rate_last_10: float | None
    win_rate_last_20: float | None
    win_rate_last_50: float | None
    win_rate_overall: float

    # Trend
    trend_direction: str  # "improving" | "plateau" | "declining"
    trend_strength: float  # 0.0-1.0
    trend_confidence: str  # "low" | "medium" | "high"
    win_rate_slope: float  # raw regression slope per game
    trophy_delta_7d: int  # trophy change over last ~7 days

    # Deck analysis
    best_deck: DeckStat | None
    worst_deck: DeckStat | None
    deck_stability_score: float  # 0-1 (1 = same deck always)
    unique_decks_last_20: int

    # Matchups (only include if sample size >= MIN_MATCHUP_GAMES)
    worst_matchups: list[MatchupStat]
    best_matchups: list[MatchupStat]

    # Behavioral signals
    tilt_win_rate: float | None
    baseline_win_rate: float
    tilt_impact: float | None
    tilt_confidence: str

    # Time-of-day (UTC hour buckets)
    best_time_slot: str | None
    worst_time_slot: str | None
    time_slot_data: dict

    # Consistency
    win_rate_variance: float
    result_volatility: str  # "stable" | "moderate" | "volatile"

    # Evidence (match IDs for top signals)
    evidence: dict

    def to_claude_prompt(self) -> str:
        """Compact JSON for Claude context (no raw logs).

        Returns:
            JSON string with evidence and raw slope removed.
        """
        d = asdict(self)
        d.pop("evidence", None)
        d.pop("win_rate_slope", None)
        return json.dumps(d, indent=2, default=str)


# -- Constants -----------------------------------------------------------------

MIN_MATCHUP_GAMES = 4
MIN_DECK_GAMES = 3
MIN_TREND_GAMES = 5
MIN_ARCHETYPE_KEYWORDS = 2
CONFIDENCE_HIGH_THRESHOLD = 15
MIN_TIME_SLOT_GAMES = 3
TILT_SEQUENCE_LEN = 2
TREND_SLOPE_IMPROVING = 0.012
TREND_SLOPE_DECLINING = -0.012
DECK_STABILITY_WINDOW = 20
RECENT_BATTLE_CUTOFF = 20
VARIANCE_LOW = 0.015
VARIANCE_HIGH = 0.04
TOP_MATCHUPS = 3
HOUR_MORNING_START = 6
HOUR_AFTERNOON_START = 12
HOUR_EVENING_START = 18
HOURS_PER_DAY = 24
WIN_RATE_THRESHOLD = 0.5
RECENT_TREND_MIN_GAMES = 2

# Most specific archetypes first to avoid false matches on shared cards
ARCHETYPE_KEYWORDS: dict[str, list[str]] = {
    "Lava Loon": ["Lava Hound", "Balloon", "Lumberjack"],
    "Golem Beatdown": ["Golem", "Night Witch", "Baby Dragon"],
    "X-Bow Siege": ["X-Bow", "Tesla"],
    "Mortar": ["Mortar", "Bats"],
    "3 Musketeers": ["Three Musketeers", "Battle Ram"],
    "Bridge Spam": ["Battle Ram", "Bandit", "Dark Prince"],
    "Spell Bait": ["Goblin Barrel", "Princess", "Goblin Gang"],
    "Miner Wall Breakers": ["Miner", "Wall Breakers"],
    "Miner Control": ["Miner", "Poison", "Goblin Barrel"],
    "Giant Double Prince": ["Giant", "Prince", "Dark Prince"],
    "Hog Cycle": ["Hog Rider", "Cannon", "Skeletons"],
}


# -- Pure analytics functions --------------------------------------------------


def classify_archetype(deck_cards: list[str]) -> str:
    """Best-effort archetype label from card names.

    Args:
        deck_cards: List of card name strings.

    Returns:
        Archetype name or "Other" if no match.
    """
    for archetype, keywords in ARCHETYPE_KEYWORDS.items():
        matches = sum(
            1 for k in keywords if any(k.lower() in c.lower() for c in deck_cards)
        )
        if matches >= MIN_ARCHETYPE_KEYWORDS:
            return archetype
    return "Other"


def deck_hash(cards: list[str]) -> str:
    """Create a deterministic hash key for a deck.

    Args:
        cards: List of card name strings.

    Returns:
        Pipe-separated sorted lowercase card names.
    """
    return "|".join(sorted(c.lower().strip() for c in cards if c))


def confidence_label(n: int) -> str:
    """Map sample size to a confidence tier.

    Args:
        n: Number of games observed.

    Returns:
        One of "low", "medium", or "high".
    """
    if n < MIN_MATCHUP_GAMES:
        return "low"
    if n < CONFIDENCE_HIGH_THRESHOLD:
        return "medium"
    return "high"


def rolling_win_rate(results: list[int], window: int) -> float | None:
    """Win rate over the last *window* games.

    Args:
        results: Sequence of 1 (win) / 0 (loss) integers.
        window: Rolling window size.

    Returns:
        Win rate as a float, or None if insufficient data.
    """
    if len(results) < window // 2:
        return None
    sample = results[-window:]
    return round(sum(sample) / len(sample), 3)


def linear_regression_slope(results: list[int]) -> float:
    """Simple OLS slope over win/loss sequence.

    Positive slope indicates improving performance over time.

    Args:
        results: Sequence of 1 (win) / 0 (loss) integers.

    Returns:
        Regression slope rounded to six decimals.
    """
    n = len(results)
    if n < MIN_TREND_GAMES:
        return 0.0
    xs = list(range(n))
    x_mean = sum(xs) / n
    y_mean = sum(results) / n
    num = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, results, strict=False))
    den = sum((x - x_mean) ** 2 for x in xs)
    return round(num / den, 6) if den else 0.0


def trend_from_slope(slope: float, n: int) -> tuple[str, float, str]:
    """Derive trend direction, strength, and confidence from slope.

    Args:
        slope: OLS regression slope.
        n: Number of games in the sample.

    Returns:
        Tuple of (direction, strength, confidence).
    """
    confidence = confidence_label(n)
    strength = min(abs(slope) / 0.05, 1.0)

    if slope > TREND_SLOPE_IMPROVING:
        direction = "improving"
    elif slope < TREND_SLOPE_DECLINING:
        direction = "declining"
    else:
        direction = "plateau"
    return direction, round(strength, 3), confidence


def tilt_analysis(
    battles: list[dict],
) -> tuple[float | None, float, float | None, str]:
    """Detect tilt by measuring win rate after consecutive losses.

    Args:
        battles: List of normalised battle dicts.

    Returns:
        Tuple of (tilt_win_rate, baseline, tilt_impact, confidence).
    """
    results = [1 if b["result"] == "victory" else 0 for b in battles]
    baseline = sum(results) / len(results) if results else 0.0

    tilt_results = [
        results[i]
        for i in range(TILT_SEQUENCE_LEN, len(results))
        if all(r == 0 for r in results[i - TILT_SEQUENCE_LEN : i])
    ]

    if not tilt_results:
        return None, round(baseline, 3), None, "low"

    tilt_wr = sum(tilt_results) / len(tilt_results)
    impact = round(tilt_wr - baseline, 3)
    conf = confidence_label(len(tilt_results))
    return round(tilt_wr, 3), round(baseline, 3), impact, conf


def _classify_time_slot(hour: int) -> str:
    """Map a UTC hour to a named time slot.

    Args:
        hour: Hour of the day (0-23).

    Returns:
        One of "morning", "afternoon", "evening", "night".
    """
    if HOUR_MORNING_START <= hour < HOUR_AFTERNOON_START:
        return "morning"
    if HOUR_AFTERNOON_START <= hour < HOUR_EVENING_START:
        return "afternoon"
    if HOUR_EVENING_START <= hour < HOURS_PER_DAY:
        return "evening"
    return "night"


def time_slot_analysis(battles: list[dict]) -> dict:
    """Group battles by UTC time-of-day slot and compute win rates.

    Slots: morning (6-12), afternoon (12-18), evening (18-24),
    night (0-6).

    Args:
        battles: List of normalised battle dicts.

    Returns:
        Dict mapping slot names to games/win_rate/confidence.
    """
    slots: dict[str, list[int]] = defaultdict(list)
    for b in battles:
        try:
            dt = datetime.fromisoformat(
                b.get("played_at", "").removesuffix("Z") + "+00:00"
            )
            slot = _classify_time_slot(dt.hour)
        except (ValueError, AttributeError):
            continue

        slots[slot].append(1 if b["result"] == "victory" else 0)

    return {
        slot: {
            "games": len(res),
            "win_rate": round(sum(res) / len(res), 3),
            "confidence": confidence_label(len(res)),
        }
        for slot, res in slots.items()
        if len(res) >= MIN_TIME_SLOT_GAMES
    }


def _parse_deck_cards(battle: dict) -> list[str]:
    """Extract card list from a battle's player_deck field.

    Args:
        battle: Normalised battle dict.

    Returns:
        List of card name strings.
    """
    raw = battle["player_deck"]
    return json.loads(raw) if isinstance(raw, str) else raw


def deck_analysis(
    battles: list[dict],
) -> tuple[list[DeckStat], float, int]:
    """Per-deck win rates with stability scoring.

    Args:
        battles: List of normalised battle dicts.

    Returns:
        Tuple of (deck_stats, stability_score, unique_last_20).
    """
    deck_map: dict[str, dict] = defaultdict(
        lambda: {"wins": 0, "games": 0, "cards": []}
    )

    for b in battles:
        cards = _parse_deck_cards(b)
        h = deck_hash(cards)
        deck_map[h]["games"] += 1
        deck_map[h]["wins"] += 1 if b["result"] == "victory" else 0
        deck_map[h]["cards"] = cards

    stats = sorted(
        (
            DeckStat(
                deck_hash=h,
                cards=data["cards"],
                games=data["games"],
                wins=data["wins"],
                win_rate=round(data["wins"] / data["games"], 3),
                confidence=confidence_label(data["games"]),
            )
            for h, data in deck_map.items()
            if data["games"] >= MIN_DECK_GAMES
        ),
        key=lambda d: (d.games, d.win_rate),
        reverse=True,
    )

    # Stability: most-used deck's share of last 20 games
    last_20 = battles[-DECK_STABILITY_WINDOW:]
    last_20_hashes = [deck_hash(_parse_deck_cards(b)) for b in last_20]
    unique_last_20 = len(set(last_20_hashes))
    most_common_count = max(
        (last_20_hashes.count(h) for h in set(last_20_hashes)),
        default=0,
    )
    stability = (
        round(most_common_count / len(last_20_hashes), 3) if last_20_hashes else 0.0
    )

    return stats, stability, unique_last_20


def _compute_matchup_trend(recent_wr: float | None, overall_wr: float) -> str:
    """Determine whether a matchup is improving, declining, or stable.

    Args:
        recent_wr: Win rate over recent games, or None.
        overall_wr: Overall win rate for this matchup.

    Returns:
        One of "improving", "declining", or "stable".
    """
    if recent_wr is None:
        return "stable"
    if recent_wr > overall_wr + 0.1:
        return "improving"
    if recent_wr < overall_wr - 0.1:
        return "declining"
    return "stable"


def matchup_analysis(battles: list[dict]) -> list[MatchupStat]:
    """Per-archetype win rates with sample-size guardrails.

    Only returns archetypes with >= MIN_MATCHUP_GAMES games.

    Args:
        battles: List of normalised battle dicts.

    Returns:
        Sorted list of MatchupStat (worst win-rate first).
    """
    archetype_map: dict[str, dict] = defaultdict(
        lambda: {
            "wins": 0,
            "games": 0,
            "recent_wins": 0,
            "recent_games": 0,
        }
    )

    recent_cutoff = len(battles) - RECENT_BATTLE_CUTOFF

    for i, b in enumerate(battles):
        cards = (
            json.loads(b["opponent_deck"])
            if isinstance(b["opponent_deck"], str)
            else b["opponent_deck"]
        )
        archetype = classify_archetype(cards)
        is_win = b["result"] == "victory"

        archetype_map[archetype]["games"] += 1
        archetype_map[archetype]["wins"] += 1 if is_win else 0

        if i >= recent_cutoff:
            archetype_map[archetype]["recent_games"] += 1
            archetype_map[archetype]["recent_wins"] += 1 if is_win else 0

    stats = []
    for arch, data in archetype_map.items():
        if data["games"] < MIN_MATCHUP_GAMES:
            continue
        wr = data["wins"] / data["games"]
        recent_wr = (
            data["recent_wins"] / data["recent_games"]
            if data["recent_games"] >= RECENT_TREND_MIN_GAMES
            else None
        )
        trend = _compute_matchup_trend(recent_wr, wr)

        stats.append(
            MatchupStat(
                archetype=arch,
                games=data["games"],
                wins=data["wins"],
                win_rate=round(wr, 3),
                confidence=confidence_label(data["games"]),
                trend=trend,
            )
        )

    stats.sort(key=lambda m: m.win_rate)
    return stats


def win_rate_variance(results: list[int], window: int = 10) -> tuple[float, str]:
    """Compute variance over rolling windows for consistency.

    Args:
        results: Sequence of 1 (win) / 0 (loss) integers.
        window: Rolling window size.

    Returns:
        Tuple of (variance, volatility_label).
    """
    if len(results) < window * 2:
        return 0.0, "stable"

    window_rates = [
        sum(results[i : i + window]) / window for i in range(len(results) - window + 1)
    ]

    var = round(
        statistics.variance(window_rates) if len(window_rates) > 1 else 0.0,
        4,
    )

    if var < VARIANCE_LOW:
        label = "stable"
    elif var < VARIANCE_HIGH:
        label = "moderate"
    else:
        label = "volatile"

    return var, label


# -- Main compute function -----------------------------------------------------


def compute_player_state(
    player_tag: str, trophies: int, battles: list[dict]
) -> PlayerState:
    """Build a compact PlayerState from normalised battles.

    This is what Claude receives -- never raw logs.

    Args:
        player_tag: The player's Clash Royale tag.
        trophies: Current trophy count.
        battles: List of normalised battle dicts.

    Returns:
        A fully populated PlayerState dataclass.
    """
    if not battles:
        return _empty_state(player_tag, trophies)

    sorted_battles = sorted(battles, key=lambda b: b.get("played_at", ""))
    results = [1 if b["result"] == "victory" else 0 for b in sorted_battles]
    n = len(results)

    wr_10 = rolling_win_rate(results, 10)
    wr_20 = rolling_win_rate(results, 20)
    wr_50 = rolling_win_rate(results, 50)
    wr_all = round(sum(results) / n, 3)

    slope = linear_regression_slope(results)
    direction, strength, conf = trend_from_slope(slope, n)

    try:
        trophies_start = sorted_battles[0].get("player_trophies", trophies)
        trophies_end = sorted_battles[-1].get("player_trophies", trophies)
        trophy_delta = int(trophies_end) - int(trophies_start)
    except (ValueError, TypeError):
        trophy_delta = 0

    deck_stats, stability, unique_20 = deck_analysis(sorted_battles)
    best_deck = (
        max(
            deck_stats,
            key=lambda d: d.games * 0.3 + d.win_rate * 0.7,
            default=None,
        )
        if deck_stats
        else None
    )
    worst_deck = (
        min(deck_stats, key=lambda d: d.win_rate, default=None)
        if len(deck_stats) > 1
        else None
    )

    all_matchups = matchup_analysis(sorted_battles)
    worst_matchups = [m for m in all_matchups if m.win_rate < WIN_RATE_THRESHOLD][
        :TOP_MATCHUPS
    ]
    best_matchups = [
        m for m in reversed(all_matchups) if m.win_rate >= WIN_RATE_THRESHOLD
    ][:TOP_MATCHUPS]

    tilt_wr, baseline_wr, tilt_imp, tilt_conf = tilt_analysis(sorted_battles)

    time_data = time_slot_analysis(sorted_battles)
    best_slot = (
        max(
            time_data,
            key=lambda s: time_data[s]["win_rate"],
            default=None,
        )
        if time_data
        else None
    )
    worst_slot = (
        min(
            time_data,
            key=lambda s: time_data[s]["win_rate"],
            default=None,
        )
        if time_data
        else None
    )

    var, volatility = win_rate_variance(results)

    evidence = {
        "worst_recent_loss_streak": _find_longest_loss_streak(results, sorted_battles),
        "best_deck_sample": best_deck.games if best_deck else 0,
        "tilt_sample_size": sum(
            1
            for i in range(TILT_SEQUENCE_LEN, n)
            if all(r == 0 for r in results[i - TILT_SEQUENCE_LEN : i])
        ),
    }

    return PlayerState(
        player_tag=player_tag,
        trophies=trophies,
        total_battles=n,
        battles_analyzed=n,
        computed_at=datetime.now(UTC).isoformat(),
        win_rate_last_10=wr_10,
        win_rate_last_20=wr_20,
        win_rate_last_50=wr_50,
        win_rate_overall=wr_all,
        trend_direction=direction,
        trend_strength=strength,
        trend_confidence=conf,
        win_rate_slope=slope,
        trophy_delta_7d=trophy_delta,
        best_deck=best_deck,
        worst_deck=worst_deck,
        deck_stability_score=stability,
        unique_decks_last_20=unique_20,
        worst_matchups=worst_matchups,
        best_matchups=best_matchups,
        tilt_win_rate=tilt_wr,
        baseline_win_rate=baseline_wr,
        tilt_impact=tilt_imp,
        tilt_confidence=tilt_conf,
        best_time_slot=best_slot,
        worst_time_slot=worst_slot,
        time_slot_data=time_data,
        win_rate_variance=var,
        result_volatility=volatility,
        evidence=evidence,
    )


def _empty_state(player_tag: str, trophies: int) -> PlayerState:
    """Return a zeroed-out PlayerState for players with no battles.

    Args:
        player_tag: The player's Clash Royale tag.
        trophies: Current trophy count.

    Returns:
        A PlayerState with all metrics at their default values.
    """
    return PlayerState(
        player_tag=player_tag,
        trophies=trophies,
        total_battles=0,
        battles_analyzed=0,
        computed_at=datetime.now(UTC).isoformat(),
        win_rate_last_10=None,
        win_rate_last_20=None,
        win_rate_last_50=None,
        win_rate_overall=0.0,
        trend_direction="plateau",
        trend_strength=0.0,
        trend_confidence="low",
        win_rate_slope=0.0,
        trophy_delta_7d=0,
        best_deck=None,
        worst_deck=None,
        deck_stability_score=0.0,
        unique_decks_last_20=0,
        worst_matchups=[],
        best_matchups=[],
        tilt_win_rate=None,
        baseline_win_rate=0.0,
        tilt_impact=None,
        tilt_confidence="low",
        best_time_slot=None,
        worst_time_slot=None,
        time_slot_data={},
        win_rate_variance=0.0,
        result_volatility="stable",
        evidence={},
    )


def _find_longest_loss_streak(results: list[int], battles: list[dict]) -> dict:
    """Find the longest consecutive loss streak.

    Args:
        results: Sequence of 1 (win) / 0 (loss) integers.
        battles: Corresponding list of battle dicts.

    Returns:
        Dict with streak length and timestamp of last loss.
    """
    max_streak = 0
    cur = 0
    streak_end_idx = 0
    for i, r in enumerate(results):
        if r == 0:
            cur += 1
            if cur > max_streak:
                max_streak = cur
                streak_end_idx = i
        else:
            cur = 0
    return {
        "length": max_streak,
        "ended_at": (
            battles[streak_end_idx].get("played_at", "") if max_streak else ""
        ),
    }
