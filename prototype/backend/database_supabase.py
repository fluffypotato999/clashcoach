"""
ClashCoach AI — Supabase data layer
Replaces SQLite (database.py) with Supabase via supabase-py (sync client).
"""

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta

from supabase import Client, create_client

# ─── Init ─────────────────────────────────────────────────────────────────────


def init_supabase() -> Client:
    url = os.environ.get("SUPABASE_URL", "")
    key = os.environ.get("SUPABASE_SERVICE_KEY", "")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in environment")
    return create_client(url, key)


# ─── Profiles ─────────────────────────────────────────────────────────────────


def upsert_profile(
    sb: Client,
    user_id: str,
    primary_player_tag: str | None = None,
    display_name: str | None = None,
    avatar_url: str | None = None,
) -> dict:
    now = datetime.now(UTC).isoformat()
    data = {
        "id": user_id,
        "updated_at": now,
    }
    if primary_player_tag is not None:
        data["primary_player_tag"] = primary_player_tag
    if display_name is not None:
        data["display_name"] = display_name
    if avatar_url is not None:
        data["avatar_url"] = avatar_url

    resp = sb.table("profiles").upsert(data, on_conflict="id").execute()
    return resp.data[0] if resp.data else {}


# ─── Tracked Players ──────────────────────────────────────────────────────────


def upsert_tracked_player(
    sb: Client,
    user_id: str,
    player_tag: str,
    player_name: str,
    is_primary: bool = False,
) -> dict:
    now = datetime.now(UTC).isoformat()
    data = {
        "user_id": user_id,
        "player_tag": player_tag,
        "player_name": player_name,
        "is_primary": is_primary,
        "last_synced_at": now,
    }
    resp = sb.table("tracked_players").upsert(data, on_conflict="user_id,player_tag").execute()
    return resp.data[0] if resp.data else {}


# ─── Battles ──────────────────────────────────────────────────────────────────


def upsert_battle(sb: Client, user_id: str, battle_dict: dict) -> bool:
    """
    Insert a battle row.  Returns True if inserted, False if duplicate.
    battle_dict keys must match columns in the battles table.
    Deduplication key: user_id + player_tag + battle_time.
    """
    data = dict(battle_dict)
    data["user_id"] = user_id

    # Normalise deck fields to JSON if they are Python lists
    for field in ("deck", "opponent_deck"):
        if field in data and isinstance(data[field], list):
            data[field] = data[field]  # supabase-py handles list→jsonb

    try:
        resp = (
            sb.table("battles")
            .upsert(data, on_conflict="user_id,player_tag,battle_time", ignore_duplicates=True)
            .execute()
        )
        return bool(resp.data)
    except Exception:
        return False


def get_battles(
    sb: Client,
    user_id: str,
    player_tag: str,
    limit: int = 25,
) -> list[dict]:
    resp = (
        sb.table("battles")
        .select("*")
        .eq("user_id", user_id)
        .eq("player_tag", player_tag)
        .order("battle_time", desc=True)
        .limit(limit)
        .execute()
    )
    return resp.data or []


def count_battles(sb: Client, user_id: str, player_tag: str) -> int:
    resp = (
        sb.table("battles")
        .select("id", count="exact")
        .eq("user_id", user_id)
        .eq("player_tag", player_tag)
        .execute()
    )
    return resp.count or 0


# ─── Analytics ────────────────────────────────────────────────────────────────


def _classify_archetype(cards: list) -> str:
    if not cards:
        return "Unknown"
    names = []
    for c in cards:
        if isinstance(c, dict):
            names.append(c.get("name", "").lower())
        else:
            names.append(str(c).lower())

    if any("golem" in n for n in names):
        return "Golem Beatdown"
    if any("lava" in n for n in names):
        return "Lava Loon"
    if any("hog rider" in n or n == "hog" for n in names):
        return "Hog Cycle"
    if any("miner" in n for n in names):
        return "Miner Control"
    if any("x-bow" in n or "mortar" in n for n in names):
        return "Siege"
    if any("three musketeers" in n or "3 musketeers" in n for n in names):
        return "3M"
    if any("bandit" in n for n in names):
        return "Bridge Spam"
    if any("giant" in n for n in names):
        return "Giant Beatdown"
    if any("pekka" in n for n in names):
        return "PEKKA Bridge Spam"
    if any("balloon" in n for n in names):
        return "Balloon Cycle"
    if any("royal giant" in n for n in names):
        return "Royal Giant"
    return "Control"


def get_analytics(sb: Client, user_id: str, player_tag: str) -> dict:
    # Pull up to 200 recent battles for analysis
    resp = (
        sb.table("battles")
        .select("*")
        .eq("user_id", user_id)
        .eq("player_tag", player_tag)
        .order("battle_time", desc=True)
        .limit(200)
        .execute()
    )
    battles = resp.data or []
    total_battles = len(battles)

    if not battles:
        return {
            "trophies": 0,
            "win_rate_last_10": 0.0,
            "win_rate_last_20": 0.0,
            "win_rate_last_50": 0.0,
            "trend_direction": "plateau",
            "tilt_impact": 0.0,
            "tilt_confidence": "low",
            "result_volatility": 0.0,
            "worst_matchups": [],
            "trophy_delta_7d": 0,
            "total_battles": 0,
        }

    def _win_rate(subset: list) -> float:
        if not subset:
            return 0.0
        wins = sum(1 for b in subset if b.get("result", "").lower() in ("victory", "win"))
        return round(wins / len(subset) * 100, 1)

    win_rate_10 = _win_rate(battles[:10])
    win_rate_20 = _win_rate(battles[:20])
    win_rate_50 = _win_rate(battles[:50])

    # Trend: compare first half vs second half of last 20
    recent_20 = battles[:20]
    if len(recent_20) >= 10:
        first_half = _win_rate(recent_20[len(recent_20) // 2 :])
        second_half = _win_rate(recent_20[: len(recent_20) // 2])
        diff = second_half - first_half
        if diff > 8:
            trend = "improving"
        elif diff < -8:
            trend = "declining"
        else:
            trend = "plateau"
    else:
        trend = "plateau"

    # Tilt: look for losing streaks of 3+
    streak = 0
    max_streak = 0
    tilt_losses = 0
    for b in battles[:50]:
        if b.get("result", "").lower() in ("defeat", "loss"):
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            if streak >= 3:
                tilt_losses += streak
            streak = 0
    if streak >= 3:
        tilt_losses += streak

    tilt_impact = round(min(tilt_losses / max(len(battles[:50]), 1) * 100, 100), 1)
    if max_streak >= 5:
        tilt_confidence = "high"
    elif max_streak >= 3:
        tilt_confidence = "medium"
    else:
        tilt_confidence = "low"

    # Result volatility: standard deviation of binary win/loss
    results_50 = [
        1 if b.get("result", "").lower() in ("victory", "win") else 0 for b in battles[:50]
    ]
    if len(results_50) > 1:
        mean = sum(results_50) / len(results_50)
        variance = sum((x - mean) ** 2 for x in results_50) / len(results_50)
        volatility = round(variance**0.5 * 100, 1)
    else:
        volatility = 0.0

    # Worst matchups by archetype
    archetype_stats: dict[str, dict] = {}
    for b in battles[:100]:
        opp_deck = b.get("opponent_deck", [])
        if isinstance(opp_deck, str):
            try:
                opp_deck = json.loads(opp_deck)
            except Exception:
                opp_deck = []
        arch = _classify_archetype(opp_deck)
        if arch not in archetype_stats:
            archetype_stats[arch] = {"wins": 0, "games": 0}
        archetype_stats[arch]["games"] += 1
        if b.get("result", "").lower() in ("victory", "win"):
            archetype_stats[arch]["wins"] += 1

    worst_matchups = []
    for arch, stats in archetype_stats.items():
        if stats["games"] < 2:
            continue
        wr = round(stats["wins"] / stats["games"] * 100, 1)
        conf = "high" if stats["games"] >= 10 else ("medium" if stats["games"] >= 5 else "low")
        worst_matchups.append(
            {
                "archetype": arch,
                "win_rate": wr,
                "games": stats["games"],
                "confidence": conf,
            }
        )
    worst_matchups.sort(key=lambda x: x["win_rate"])
    worst_matchups = worst_matchups[:5]

    # Trophy delta 7d
    trophies_now = battles[0].get("starting_trophies", 0) if battles else 0
    cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    old_battles = [b for b in battles if b.get("battle_time", "") < cutoff]
    trophies_7d_ago = (
        old_battles[0].get("starting_trophies", trophies_now) if old_battles else trophies_now
    )
    trophy_delta_7d = trophies_now - trophies_7d_ago

    return {
        "trophies": trophies_now,
        "win_rate_last_10": win_rate_10,
        "win_rate_last_20": win_rate_20,
        "win_rate_last_50": win_rate_50,
        "trend_direction": trend,
        "tilt_impact": tilt_impact,
        "tilt_confidence": tilt_confidence,
        "result_volatility": volatility,
        "worst_matchups": worst_matchups,
        "trophy_delta_7d": trophy_delta_7d,
        "total_battles": total_battles,
    }


# ─── Analysis History ─────────────────────────────────────────────────────────


def save_analysis(
    sb: Client,
    user_id: str,
    player_tag: str,
    analysis_type: str,
    prompt: str,
    result_dict: dict,
    model: str,
) -> dict:
    data = {
        "user_id": user_id,
        "player_tag": player_tag,
        "analysis_type": analysis_type,
        "prompt": prompt,
        "result": result_dict,
        "model": model,
        "created_at": datetime.now(UTC).isoformat(),
    }
    resp = sb.table("analysis_history").insert(data).execute()
    return resp.data[0] if resp.data else {}


# ─── Player Snapshots ─────────────────────────────────────────────────────────


def upsert_snapshot(sb: Client, user_id: str, player_tag: str, profile_data: dict) -> dict:
    today = datetime.now(UTC).date().isoformat()
    arena = profile_data.get("arena", {})
    league_stats = profile_data.get("leagueStatistics", {}).get("currentSeason", {})

    data = {
        "user_id": user_id,
        "player_tag": player_tag,
        "snapshot_date": today,
        "trophies": profile_data.get("trophies", 0),
        "best_trophies": profile_data.get("bestTrophies", 0),
        "wins": profile_data.get("wins", 0),
        "losses": profile_data.get("losses", 0),
        "battle_count": profile_data.get("battleCount", 0),
        "three_crown_wins": profile_data.get("threeCrownWins", 0),
        "challenge_max_wins": profile_data.get("challengeMaxWins", 0),
        "challenge_cards_won": profile_data.get("challengeCardsWon", 0),
        "war_day_wins": profile_data.get("warDayWins", 0),
        "clan_war_trophies": league_stats.get("trophies", 0),
        "donations": profile_data.get("donations", 0),
        "donations_received": profile_data.get("donationsReceived", 0),
        "total_donations": profile_data.get("totalDonations", 0),
        "cards_found": profile_data.get("foundCards", 0),
        "arena_name": arena.get("name", ""),
        "exp_level": profile_data.get("expLevel", 0),
        "star_points": profile_data.get("starPoints", 0),
    }
    resp = (
        sb.table("player_snapshots")
        .upsert(data, on_conflict="user_id,player_tag,snapshot_date")
        .execute()
    )
    return resp.data[0] if resp.data else {}


# ─── Favorite Decks ───────────────────────────────────────────────────────────


def save_favorite_deck(
    sb: Client,
    user_id: str,
    name: str,
    cards: list,
    avg_elixir: float,
    source: str,
    notes: str,
) -> dict:
    data = {
        "user_id": user_id,
        "name": name,
        "cards": cards,
        "avg_elixir_cost": avg_elixir,
        "source": source,
        "notes": notes,
        "created_at": datetime.now(UTC).isoformat(),
    }
    resp = sb.table("favorite_decks").insert(data).execute()
    return resp.data[0] if resp.data else {}


def get_favorite_decks(sb: Client, user_id: str) -> list[dict]:
    resp = (
        sb.table("favorite_decks")
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    return resp.data or []


# ─── Deck Stats ───────────────────────────────────────────────────────────────


def _deck_hash(cards: list) -> str:
    if not cards:
        return ""
    names = []
    for c in cards:
        if isinstance(c, dict):
            names.append(c.get("name", ""))
        else:
            names.append(str(c))
    key = ",".join(sorted(names))
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def upsert_deck_stats(
    sb: Client,
    user_id: str,
    player_tag: str,
    deck: list,
    game_mode: str,
    result: str,
    crowns: int,
    trophy_change: int,
) -> dict:
    dh = _deck_hash(deck)
    now = datetime.now(UTC).isoformat()

    is_win = result.lower() in ("victory", "win")
    is_draw = result.lower() in ("draw", "tie")
    is_loss = not is_win and not is_draw

    # Try to fetch existing row
    existing = (
        sb.table("deck_stats")
        .select("*")
        .eq("user_id", user_id)
        .eq("player_tag", player_tag)
        .eq("deck_hash", dh)
        .eq("game_mode", game_mode)
        .limit(1)
        .execute()
    )

    if existing.data:
        row = existing.data[0]
        updated = {
            "wins": row["wins"] + (1 if is_win else 0),
            "losses": row["losses"] + (1 if is_loss else 0),
            "draws": row["draws"] + (1 if is_draw else 0),
            "total_crowns": row["total_crowns"] + crowns,
            "total_trophy_change": row["total_trophy_change"] + trophy_change,
            "last_used_at": now,
        }
        resp = sb.table("deck_stats").update(updated).eq("id", row["id"]).execute()
    else:
        # Normalise cards for storage
        card_names = []
        for c in deck:
            if isinstance(c, dict):
                card_names.append(c.get("name", ""))
            else:
                card_names.append(str(c))

        new_row = {
            "user_id": user_id,
            "player_tag": player_tag,
            "deck_hash": dh,
            "cards": card_names,
            "game_mode": game_mode,
            "wins": 1 if is_win else 0,
            "losses": 1 if is_loss else 0,
            "draws": 1 if is_draw else 0,
            "total_crowns": crowns,
            "total_trophy_change": trophy_change,
            "last_used_at": now,
        }
        resp = sb.table("deck_stats").insert(new_row).execute()

    return resp.data[0] if resp.data else {}
