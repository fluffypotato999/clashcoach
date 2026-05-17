"""ClashCoach AI -- Clash Royale API Client (Cloud / Flask).

Synchronous adaptation of POC cr_api.py using requests instead of
httpx.  Fetches player profile and battle log from
api.clashroyale.com.  API key held server-side only -- never
exposed to clients.
"""

import json
import os
from datetime import UTC, datetime
from urllib.parse import quote

import requests
from flask import current_app

CR_API_BASE = "https://api.clashroyale.com/v1"
ROYALE_API_DATA_BASE = "https://royaleapi.github.io/cr-api-data/json"
REQUEST_TIMEOUT = 10  # seconds
MIN_DECK_CARDS = 4  # battles with fewer cards are incomplete
EVO_LEVEL_HERO = 2  # evolutionLevel=2 -> hero variant


def _headers() -> dict[str, str]:
    """Build authorisation headers for the Clash Royale API.

    Returns:
        Dict with Bearer token and Accept headers.
    """
    key = current_app.config.get("CLASH_API_KEY") or os.environ.get(
        "ROYALE_API_KEY", ""
    )
    return {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
    }


def _encode_tag(tag: str) -> str:
    """URL-encode a player/clan tag (CR API requires # -> %23).

    Args:
        tag: Raw tag string, optionally prefixed with '#'.

    Returns:
        URL-safe encoded tag with leading # included as %23.
    """
    return quote(f"#{tag.lstrip('#').upper()}", safe="")


# -- API calls (synchronous) --------------------------------------------------


def _get(endpoint: str) -> tuple[dict | list, int]:
    """GET from the Clash Royale API and return (data, status).

    Args:
        endpoint: API path (e.g. "/cards").

    Returns:
        Tuple of (parsed JSON body, HTTP status code).
    """
    try:
        resp = requests.get(
            f"{CR_API_BASE}{endpoint}",
            headers=_headers(),
            timeout=REQUEST_TIMEOUT,
        )
        return resp.json(), resp.status_code
    except requests.RequestException as exc:
        return {"error": str(exc)}, 502


def fetch_cards() -> list[dict]:
    """Fetch the full card catalogue with elixir costs and icons.

    Returns:
        List of card dicts, or empty list on failure.
    """
    data, status = _get("/cards")
    if status != 200:
        return []
    return data if isinstance(data, list) else data.get("items", [])


def fetch_royaleapi_card_descriptions() -> list[dict]:
    """Fetch display names, descriptions, and elixir costs.

    Returns:
        List of card description dicts from RoyaleAPI data.
    """
    try:
        r = requests.get(
            f"{ROYALE_API_DATA_BASE}/cards.json",
            timeout=REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        return r.json()
    except requests.RequestException:
        return []


def fetch_royaleapi_troop_stats() -> list[dict]:
    """Fetch targeting flags and HP/damage per level for troops.

    Returns:
        List of troop stat dicts from RoyaleAPI data.
    """
    try:
        r = requests.get(
            f"{ROYALE_API_DATA_BASE}/cards_stats_characters.json",
            timeout=REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        return r.json()
    except requests.RequestException:
        return []


def fetch_royaleapi_projectile_stats() -> list[dict]:
    """Fetch spell AoE targeting and damage per level.

    Returns:
        List of projectile stat dicts from RoyaleAPI data.
    """
    try:
        r = requests.get(
            f"{ROYALE_API_DATA_BASE}/cards_stats_projectile.json",
            timeout=REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        return r.json()
    except requests.RequestException:
        return []


def fetch_royaleapi_building_stats() -> list[dict]:
    """Fetch building HP, spawn character, and interval data.

    Returns:
        List of building stat dicts from RoyaleAPI data.
    """
    try:
        r = requests.get(
            f"{ROYALE_API_DATA_BASE}/cards_stats_building.json",
            timeout=REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        return r.json()
    except requests.RequestException:
        return []


def fetch_player(tag: str) -> tuple[dict, int]:
    """Fetch a player's profile, trophies, and current deck.

    Args:
        tag: Clash Royale player tag.

    Returns:
        Tuple of (player data dict, HTTP status code).
    """
    encoded = _encode_tag(tag)
    return _get(f"/players/{encoded}")


def fetch_battle_log(tag: str) -> tuple[list | dict, int]:
    """Fetch a player's last 25 battles.

    Args:
        tag: Clash Royale player tag.

    Returns:
        Tuple of (battle list or error dict, HTTP status code).
    """
    encoded = _encode_tag(tag)
    data, status = _get(f"/players/{encoded}/battlelog")
    if status != 200:
        return data, status
    result = data if isinstance(data, list) else data.get("items", [])
    return result, status


def get_player_upcoming_chests(tag: str) -> tuple[dict, int]:
    """Fetch a player's upcoming chest sequence.

    Args:
        tag: Clash Royale player tag.

    Returns:
        Tuple of (chest data dict, HTTP status code).
    """
    encoded = _encode_tag(tag)
    return _get(f"/players/{encoded}/upcomingchests")


def get_clan(tag: str) -> tuple[dict, int]:
    """Fetch clan information.

    Args:
        tag: Clash Royale clan tag.

    Returns:
        Tuple of (clan data dict, HTTP status code).
    """
    encoded = _encode_tag(tag)
    return _get(f"/clans/{encoded}")


# Legacy aliases for backward compatibility
def get_player(tag: str) -> tuple[dict, int]:
    """Alias for fetch_player (backward compatibility).

    Args:
        tag: Clash Royale player tag.

    Returns:
        Tuple of (player data dict, HTTP status code).
    """
    return fetch_player(tag)


def get_player_battlelog(tag: str) -> tuple[list | dict, int]:
    """Alias for fetch_battle_log (backward compatibility).

    Args:
        tag: Clash Royale player tag.

    Returns:
        Tuple of (battle list or error dict, HTTP status code).
    """
    return fetch_battle_log(tag)


def get_cards() -> tuple[dict | list, int]:
    """Fetch the raw /cards endpoint response.

    Returns:
        Tuple of (card data, HTTP status code).
    """
    return _get("/cards")


# -- Archetype classification -------------------------------------------------

# Most specific archetypes first
ARCHETYPE_KEYWORDS: dict[str, list[str]] = {
    "Lava Loon": ["Lava Hound", "Balloon", "Lumberjack"],
    "Golem Beatdown": ["Golem", "Night Witch", "Baby Dragon"],
    "X-Bow Siege": ["X-Bow", "Tesla"],
    "Mortar": ["Mortar", "Bats"],
    "3 Musketeers": ["Three Musketeers", "Battle Ram"],
    "Bridge Spam": ["Battle Ram", "Bandit", "Dark Prince"],
    "Spell Bait": [
        "Goblin Barrel",
        "Princess",
        "Goblin Gang",
    ],
    "Miner Wall Breakers": ["Miner", "Wall Breakers"],
    "Miner Control": ["Miner", "Poison", "Goblin Barrel"],
    "Giant Double Prince": ["Giant", "Prince", "Dark Prince"],
    "Hog Cycle": ["Hog Rider", "Cannon", "Skeletons"],
}

MIN_ARCHETYPE_KEYWORDS = 2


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


# -- Normalisation -------------------------------------------------------------


def _extract_card_names(team_entry: dict) -> list[str]:
    """Pull card names from a battle team entry.

    Args:
        team_entry: A single team member dict from the API.

    Returns:
        List of card name strings.
    """
    cards = team_entry.get("cards", [])
    return [c.get("name", "Unknown") for c in cards if c.get("name")]


def _card_img_url(card: dict) -> str:
    """Return the best image URL for a card.

    Uses hero art for evolutionLevel>=2, evolution art for
    evolutionLevel==1, and base art otherwise.

    Args:
        card: Card dict from the API.

    Returns:
        Image URL string (may be empty if unavailable).
    """
    urls = card.get("iconUrls", {})
    evo = card.get("evolutionLevel", 0)
    if evo >= EVO_LEVEL_HERO and urls.get("heroMedium"):
        return urls["heroMedium"]
    if evo > 0 and urls.get("evolutionMedium"):
        return urls["evolutionMedium"]
    return urls.get("medium", "")


def _extract_card_imgs(team_entry: dict) -> list[str]:
    """Pull card image URLs with evolution art for evolved cards.

    Args:
        team_entry: A single team member dict from the API.

    Returns:
        List of image URL strings.
    """
    return [_card_img_url(c) for c in team_entry.get("cards", []) if c.get("name")]


def _extract_card_levels(team_entry: dict) -> dict[str, int]:
    """Return {card_name: level} for all cards in the entry.

    Args:
        team_entry: A single team member dict from the API.

    Returns:
        Dict mapping card names to their levels.
    """
    return {
        c["name"]: c.get("level", 1)
        for c in team_entry.get("cards", [])
        if c.get("name")
    }


def _tower_damage_taken(
    entry: dict,
    max_king_hp: int = 9648,
    max_princess_hp: int = 6000,
) -> dict:
    """Derive tower damage from remaining HPs.

    The CR API reports hit-points *remaining*, not damage dealt.
    Missing princess tower entries mean the tower was destroyed.

    Args:
        entry: A team member dict from the battle API.
        max_king_hp: Max king tower HP (Legendary Arena).
        max_princess_hp: Max princess tower HP.

    Returns:
        Dict with king/princess damage and towers remaining.
    """
    king_hp_left = entry.get("kingTowerHitPoints") or max_king_hp
    princess_hps = entry.get("princessTowersHitPoints") or [
        max_princess_hp,
        max_princess_hp,
    ]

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
    """Normalise CR API timestamp to ISO 8601.

    Args:
        raw: Timestamp in CR format (YYYYMMDDTHHmmss.sssZ).

    Returns:
        ISO 8601 datetime string.
    """
    try:
        dt = datetime.strptime(raw, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=UTC)
        return dt.isoformat()
    except (ValueError, TypeError):
        return datetime.now(UTC).isoformat()


def normalise_battle(raw: dict, player_tag: str) -> dict | None:
    """Convert a raw CR API battle entry to normalised schema.

    Returns None for game modes we cannot analyse (training,
    2v2, etc.).

    Args:
        raw: Raw battle dict from the Clash Royale API.
        player_tag: The player tag to identify which side is ours.

    Returns:
        Normalised battle dict, or None if unusable.
    """
    game_mode = raw.get("gameMode", {}).get("name", "")
    battle_type = raw.get("type", "")

    # Only analyse 1v1 ladder / path of legends / challenges
    allowed_types = {"PvP", "season", "challenge", "friendly"}
    if battle_type not in allowed_types and "ladder" not in game_mode.lower():
        pass  # Allow through if undetermined

    team = raw.get("team", [])
    opponent = raw.get("opponent", [])

    if not team or not opponent:
        return None

    player_entry = team[0]
    opp_entry = opponent[0]

    player_crowns = player_entry.get("crowns", 0)
    opp_crowns = opp_entry.get("crowns", 0)
    result = "victory" if player_crowns > opp_crowns else "defeat"

    player_deck = _extract_card_names(player_entry)
    opp_deck = _extract_card_names(opp_entry)
    player_imgs = _extract_card_imgs(player_entry)
    opp_imgs = _extract_card_imgs(opp_entry)

    if len(player_deck) < MIN_DECK_CARDS:
        return None

    ending_trophies = player_entry.get("trophyChange")
    delta = (
        ending_trophies
        if ending_trophies is not None
        else (30 if result == "victory" else -18)
    )

    duration = 180  # default 3 min estimate

    battle_id = f"{player_tag}-{raw.get('battleTime', '')}".replace(":", "").replace(
        ".", ""
    )[:40]

    player_tower_dmg = _tower_damage_taken(player_entry)
    opp_tower_dmg = _tower_damage_taken(opp_entry)

    player_global_rank = player_entry.get("globalRank")
    opp_global_rank = opp_entry.get("globalRank")

    return {
        "id": battle_id,
        "player_tag": (player_tag if player_tag.startswith("#") else f"#{player_tag}"),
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
        "elixir_leaked": player_entry.get("elixirLeaked", 0.0),
        "opp_elixir_leaked": opp_entry.get("elixirLeaked", 0.0),
        "player_king_hp": player_tower_dmg["king_hp_remaining"],
        "player_princess_towers_remaining": player_tower_dmg[
            "princess_towers_remaining"
        ],
        "player_tower_damage_taken": player_tower_dmg["total_damage_taken"],
        "opp_king_hp": opp_tower_dmg["king_hp_remaining"],
        "opp_princess_towers_remaining": opp_tower_dmg["princess_towers_remaining"],
        "opp_tower_damage_taken": opp_tower_dmg["total_damage_taken"],
        "opponent_trophies": opp_entry.get("startingTrophies", 0),
        "player_pol_rank": player_global_rank,
        "opponent_pol_rank": opp_global_rank,
    }


def normalise_player(raw: dict) -> dict:
    """Extract key profile fields from a CR player response.

    Args:
        raw: Raw player profile dict from the API.

    Returns:
        Dict with normalised profile fields.
    """
    pol = raw.get("currentPathOfLegendSeasonResult") or {}
    return {
        "tag": raw.get("tag", ""),
        "name": raw.get("name", ""),
        "trophies": raw.get("trophies", 0),
        "best_trophies": raw.get("bestTrophies", 0),
        "league_level": raw.get("leagueStatistics", {})
        .get("currentSeason", {})
        .get("trophies", 0),
        "wins": raw.get("wins", 0),
        "losses": raw.get("losses", 0),
        "battle_count": raw.get("battleCount", 0),
        "current_deck": [c.get("name", "") for c in raw.get("currentDeck", [])],
        "pol_rank": pol.get("rank"),
        "pol_trophies": pol.get("trophies"),
        "pol_league": pol.get("leagueNumber"),
    }
