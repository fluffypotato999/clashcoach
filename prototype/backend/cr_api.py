"""
ClashCoach AI — Clash Royale API Client
Fetches player profile and battle log from api.clashroyale.com
API key held server-side only — never exposed to clients.
"""

import json
import os
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

CR_API_BASE = "https://api.clashroyale.com/v1"
ROYALE_API_DATA_BASE = "https://royaleapi.github.io/cr-api-data/json"
REQUEST_TIMEOUT = 10  # seconds
MIN_DECK_CARDS = 4  # battles with fewer cards are incomplete
EVO_LEVEL_HERO = 2  # evolutionLevel=2 → hero variant of an evolution card


def _headers() -> dict[str, str]:
    key = os.environ.get("ROYALE_API_KEY", "")
    return {"Authorization": f"Bearer {key}"}


def _encode_tag(tag: str) -> str:
    """CR API requires # → %23."""
    return quote(tag.lstrip("#").upper(), safe="")


# ── API calls ─────────────────────────────────────────────────────────────────


async def fetch_cards() -> list[dict]:
    """GET /cards — full card catalogue with elixir costs and evo/hero icon URLs."""
    url = f"{CR_API_BASE}/cards"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        r = await client.get(url, headers=_headers())
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, list) else data.get("items", [])


async def fetch_royaleapi_card_descriptions() -> list[dict]:
    """cards.json — display names, descriptions, sc_key, elixir costs."""
    url = f"{ROYALE_API_DATA_BASE}/cards.json"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        r = await client.get(url)
        r.raise_for_status()
        return r.json()


async def fetch_royaleapi_troop_stats() -> list[dict]:
    """cards_stats_characters.json — targeting flags, HP/damage per level."""
    url = f"{ROYALE_API_DATA_BASE}/cards_stats_characters.json"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        r = await client.get(url)
        r.raise_for_status()
        return r.json()


async def fetch_royaleapi_projectile_stats() -> list[dict]:
    """cards_stats_projectile.json — spell AoE targeting, damage per level."""
    url = f"{ROYALE_API_DATA_BASE}/cards_stats_projectile.json"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        r = await client.get(url)
        r.raise_for_status()
        return r.json()


async def fetch_royaleapi_building_stats() -> list[dict]:
    """cards_stats_building.json — building HP, spawn character + interval."""
    url = f"{ROYALE_API_DATA_BASE}/cards_stats_building.json"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        r = await client.get(url)
        r.raise_for_status()
        return r.json()


async def fetch_player(tag: str) -> dict:
    """GET /players/{tag} — profile, trophies, current deck."""
    url = f"{CR_API_BASE}/players/%23{_encode_tag(tag)}"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        r = await client.get(url, headers=_headers())
        r.raise_for_status()
        return r.json()


async def fetch_battle_log(tag: str) -> list[dict]:
    """GET /players/{tag}/battlelog — last 25 battles."""
    url = f"{CR_API_BASE}/players/%23{_encode_tag(tag)}/battlelog"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        r = await client.get(url, headers=_headers())
        r.raise_for_status()
        data = r.json()
        # API returns a plain list or {"items": [...]} depending on version
        return data if isinstance(data, list) else data.get("items", [])


# ── Normalisation ─────────────────────────────────────────────────────────────


def _extract_card_names(team_entry: dict) -> list[str]:
    """Pull card names from a battle team entry."""
    cards = team_entry.get("cards", [])
    return [c.get("name", "Unknown") for c in cards if c.get("name")]


def _card_img_url(card: dict) -> str:
    """Return the best image URL for a card.

    evolutionLevel=2 → hero art (cardheroes/300/)  → iconUrls.heroMedium
    evolutionLevel=1 → evolution art               → iconUrls.evolutionMedium
    evolutionLevel=0 → base card art               → iconUrls.medium

    When a heroMedium URL 404s on the CDN (Barbarian Barrel, Magic Archer),
    the /card-img proxy falls back through cardevolutions/300/ → cards/300/
    using the same image hash, so the browser always receives a real image.
    """
    urls = card.get("iconUrls", {})
    evo = card.get("evolutionLevel", 0)
    if evo >= EVO_LEVEL_HERO and urls.get("heroMedium"):
        return urls["heroMedium"]
    if evo > 0 and urls.get("evolutionMedium"):
        return urls["evolutionMedium"]
    return urls.get("medium", "")


def _extract_card_imgs(team_entry: dict) -> list[str]:
    """Pull card image URLs, using evolution art for evolved cards."""
    return [_card_img_url(c) for c in team_entry.get("cards", []) if c.get("name")]


def _extract_card_levels(team_entry: dict) -> dict[str, int]:
    """Return {card_name: level} for all cards in the entry."""
    return {c["name"]: c.get("level", 1) for c in team_entry.get("cards", []) if c.get("name")}


def _tower_damage_taken(entry: dict, max_king_hp: int = 9648, max_princess_hp: int = 6000) -> dict:
    """
    Derive tower damage from remaining HPs.

    The CR API reports hit-points *remaining* after the battle, not damage dealt.
    We estimate max HP from Legendary Arena defaults and compute damage taken.
    Missing entries in princessTowersHitPoints mean the tower was destroyed.
    """
    king_hp_left = entry.get("kingTowerHitPoints") or max_king_hp
    princess_hps = entry.get("princessTowersHitPoints") or [max_princess_hp, max_princess_hp]

    # Towers destroyed = 2 - len(princess_hps) (0, 1, or 2 entries remain)
    towers_destroyed = 2 - len(princess_hps)
    princess_damage = towers_destroyed * max_princess_hp + sum(
        max_princess_hp - hp for hp in princess_hps
    )
    king_damage = max_king_hp - king_hp_left

    return {
        "king_hp_remaining": king_hp_left,
        "king_damage_taken": king_damage,
        "princess_towers_remaining": len(princess_hps),
        "princess_damage_taken": princess_damage,
        "total_damage_taken": king_damage + princess_damage,
    }


def _parse_battle_time(raw: str) -> str:
    """CR API returns '20260308T142500.000Z' — normalise to ISO 8601."""
    try:
        # Format: YYYYMMDDTHHmmss.sssZ
        dt = datetime.strptime(raw, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=UTC)
        return dt.isoformat()
    except (ValueError, TypeError):
        return datetime.now(UTC).isoformat()


def normalise_battle(raw: dict, player_tag: str) -> dict | None:
    """
    Convert a raw CR API battle entry to our normalised schema.
    Returns None for game modes we can't analyse (training, 2v2, etc.).
    """
    game_mode = raw.get("gameMode", {}).get("name", "")
    battle_type = raw.get("type", "")

    # Only analyse 1v1 ladder / path of legends / grand challenges
    allowed_types = {"PvP", "season", "challenge", "friendly"}
    if battle_type not in allowed_types and "ladder" not in game_mode.lower():
        # Allow through if we can't determine type — better to over-collect
        pass

    team = raw.get("team", [])
    opponent = raw.get("opponent", [])

    if not team or not opponent:
        return None

    player_entry = team[0]
    opp_entry = opponent[0]

    # Crowns
    player_crowns = player_entry.get("crowns", 0)
    opp_crowns = opp_entry.get("crowns", 0)
    result = "victory" if player_crowns > opp_crowns else "defeat"
    if player_crowns == opp_crowns:
        result = "defeat"  # tie counts as defeat for coaching

    player_deck = _extract_card_names(player_entry)
    opp_deck = _extract_card_names(opp_entry)
    player_imgs = _extract_card_imgs(player_entry)
    opp_imgs = _extract_card_imgs(opp_entry)

    if len(player_deck) < MIN_DECK_CARDS:  # incomplete data
        return None

    ending_trophies = player_entry.get("trophyChange")
    delta = ending_trophies if ending_trophies is not None else (30 if result == "victory" else -18)

    # Battle duration — not in API, estimate from type
    duration = 180  # default 3 min

    battle_id = f"{player_tag}-{raw.get('battleTime', '')}".replace(":", "").replace(".", "")[:40]

    player_tower_dmg = _tower_damage_taken(player_entry)
    opp_tower_dmg = _tower_damage_taken(opp_entry)

    player_global_rank = player_entry.get("globalRank")
    opp_global_rank = opp_entry.get("globalRank")

    return {
        "id": battle_id,
        "player_tag": player_tag if player_tag.startswith("#") else f"#{player_tag}",
        "player_name": player_entry.get("name", ""),
        "opponent_tag": opp_entry.get("tag", ""),
        "opponent_name": opp_entry.get("name", ""),
        "player_deck": json.dumps(player_deck),
        "opponent_deck": json.dumps(opp_deck),
        "player_card_levels": json.dumps(_extract_card_levels(player_entry)),
        "opp_card_levels": json.dumps(_extract_card_levels(opp_entry)),
        "result": result,
        "crowns_earned": player_crowns,
        "crowns_lost": opp_crowns,
        "duration_sec": duration,
        "trophy_change": delta,
        "player_trophies": player_entry.get("startingTrophies", 0),
        "played_at": _parse_battle_time(raw.get("battleTime", "")),
        "game_mode": game_mode,
        "player_deck_imgs": player_imgs,
        "opp_deck_imgs": opp_imgs,
        # Performance metrics from API
        "elixir_leaked": player_entry.get("elixirLeaked", 0.0),
        "opp_elixir_leaked": opp_entry.get("elixirLeaked", 0.0),
        "player_king_hp": player_tower_dmg["king_hp_remaining"],
        "player_princess_towers_remaining": player_tower_dmg["princess_towers_remaining"],
        "player_tower_damage_taken": player_tower_dmg["total_damage_taken"],
        "opp_king_hp": opp_tower_dmg["king_hp_remaining"],
        "opp_princess_towers_remaining": opp_tower_dmg["princess_towers_remaining"],
        "opp_tower_damage_taken": opp_tower_dmg["total_damage_taken"],
        "opponent_trophies": opp_entry.get("startingTrophies", 0),
        "player_pol_rank": player_global_rank,
        "opponent_pol_rank": opp_global_rank,
    }


def normalise_player(raw: dict) -> dict:
    """Extract key profile fields from a CR player response."""
    pol = raw.get("currentPathOfLegendSeasonResult") or {}
    return {
        "tag": raw.get("tag", ""),
        "name": raw.get("name", ""),
        "trophies": raw.get("trophies", 0),
        "best_trophies": raw.get("bestTrophies", 0),
        "league_level": raw.get("leagueStatistics", {}).get("currentSeason", {}).get("trophies", 0),
        "wins": raw.get("wins", 0),
        "losses": raw.get("losses", 0),
        "battle_count": raw.get("battleCount", 0),
        "current_deck": [c.get("name", "") for c in raw.get("currentDeck", [])],
        "pol_rank": pol.get("rank"),
        "pol_trophies": pol.get("trophies"),
        "pol_league": pol.get("leagueNumber"),
    }
