"""
Canonical Clash Royale archetype taxonomy and normalization.

All ingestion pipelines normalise through this module so the DB stays clean
and retrieval matches correctly across differently-worded archetype names.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Canonical archetype registry
# ---------------------------------------------------------------------------

CANONICAL_ARCHETYPES: frozenset[str] = frozenset(
    {
        # Cycle
        "Hog Cycle",
        "Miner Poison",
        "Miner Wall Breakers",
        "Miner Balloon",
        "Wall Breakers Cycle",
        "Royal Ghost Cycle",
        "Balloon Cycle",
        "Goblin Drill Cycle",
        # Bait
        "Log Bait",
        "Goblin Drill Bait",
        "Mighty Miner Bait",
        "Skeleton Barrel Bait",
        "Mortar Bait",
        # Control / Siege
        "Graveyard Poison",
        "Graveyard Control",
        "X-Bow Siege",
        "Mortar Siege",
        "Mortar Miner",
        # Bridge Spam
        "P.E.K.K.A Bridge Spam",
        "Royal Giant",
        "Goblin Giant",
        "Ram Rider Bridge Spam",
        # Beatdown
        "Giant Beatdown",
        "Golem Beatdown",
        "Electro Giant",
        "LavaLoon",
        "Lava Hound Beatdown",
        "Three Musketeers",
        "Royal Recruits",
        "Goblin Giant Sparky",
        # Misc competitive
        "Suspicious Bush Cycle",
        "Unknown",
    }
)

# ---------------------------------------------------------------------------
# Alias map: lower-cased input → canonical name
# ---------------------------------------------------------------------------

_ALIAS_MAP: dict[str, str] = {
    # Hog variants
    "hog 2.6": "Hog Cycle",
    "hog cycle": "Hog Cycle",
    "hog eq": "Hog Cycle",
    "hog earthquake": "Hog Cycle",
    "hog rider cycle": "Hog Cycle",
    "hog rider": "Hog Cycle",
    # Miner Poison variants
    "miner poison": "Miner Poison",
    "miner poison control": "Miner Poison",
    "mighty miner poison": "Miner Poison",
    "miner wall breakers": "Miner Wall Breakers",
    "miner wall breakers poison": "Miner Wall Breakers",
    "miner wb": "Miner Wall Breakers",
    "miner wb poison": "Miner Wall Breakers",
    # Bait variants
    "log bait": "Log Bait",
    "classic log bait": "Log Bait",
    "goblin barrel bait": "Log Bait",
    "bait": "Log Bait",
    "log bait / skeleton barrel bait": "Log Bait",
    "goblin drill bait": "Goblin Drill Bait",
    "goblin drill logbait": "Goblin Drill Bait",
    "goblin drill log bait": "Goblin Drill Bait",
    "mighty miner bait": "Mighty Miner Bait",
    "mighty miner log bait": "Mighty Miner Bait",
    "skeleton barrel bait": "Skeleton Barrel Bait",
    "mortar bait": "Mortar Bait",
    "mortar log bait": "Mortar Bait",
    # Graveyard
    "graveyard poison": "Graveyard Poison",
    "graveyard knight cycle": "Graveyard Poison",
    "graveyard control": "Graveyard Control",
    "graveyard executioner": "Graveyard Control",
    "gy poison": "Graveyard Poison",
    "gy control": "Graveyard Control",
    # Siege
    "x-bow": "X-Bow Siege",
    "xbow": "X-Bow Siege",
    "xbow siege": "X-Bow Siege",
    "x-bow siege": "X-Bow Siege",
    "pumbo": "X-Bow Siege",
    "pumbo (elixir pump x-bow)": "X-Bow Siege",
    "mortar siege": "Mortar Siege",
    "mortar miner": "Mortar Miner",
    "mortar miner phoenix": "Mortar Miner",
    "mortar evo bomber log bait": "Mortar Bait",
    "mortar bait (mortar evo bomber)": "Mortar Bait",
    # Bridge spam
    "pekka bridge spam": "P.E.K.K.A Bridge Spam",
    "p.e.k.k.a bridge spam": "P.E.K.K.A Bridge Spam",
    "pekka bs": "P.E.K.K.A Bridge Spam",
    "pekka balloon": "P.E.K.K.A Bridge Spam",
    "evo p.e.k.k.a rage spam": "P.E.K.K.A Bridge Spam",
    "bridge spam inferno dragon": "P.E.K.K.A Bridge Spam",
    "royal giant": "Royal Giant",
    "royal giant monk": "Royal Giant",
    "goblin giant": "Goblin Giant",
    "goblin giant berserker evo cannon cycle": "Goblin Giant",
    "goblin giant sparky": "Goblin Giant Sparky",
    "ram rider": "Ram Rider Bridge Spam",
    "ram rider bridge spam": "Ram Rider Bridge Spam",
    # Beatdown
    "giant beatdown": "Giant Beatdown",
    "giant evo bomber evo zap miner": "Giant Beatdown",
    "giant skeleton goblin giant earthquake": "Giant Beatdown",
    "golem beatdown": "Golem Beatdown",
    "golem night witch": "Golem Beatdown",
    "electro giant": "Electro Giant",
    "electro giant evo tesla rocket": "Electro Giant",
    "egiant": "Electro Giant",
    "lavaloon": "LavaLoon",
    "lava loon": "LavaLoon",
    "lava loon evo zap evo bomber": "LavaLoon",
    "lava hound balloon": "LavaLoon",
    "lava hound phoenix": "Lava Hound Beatdown",
    "lava hound beatdown": "Lava Hound Beatdown",
    "lava hound chip": "Lava Hound Beatdown",
    "lava hound skeleton king": "Lava Hound Beatdown",
    "3m": "Three Musketeers",
    "three musketeers": "Three Musketeers",
    "royal recruits": "Royal Recruits",
    # Cycle misc
    "wall breakers cycle": "Wall Breakers Cycle",
    "wall breakers earthquake": "Wall Breakers Cycle",
    "wb cycle": "Wall Breakers Cycle",
    "balloon cycle": "Balloon Cycle",
    "miner balloon": "Miner Balloon",
    "goblin drill cycle": "Goblin Drill Cycle",
    "goblin drill tornado": "Goblin Drill Cycle",
    "royal ghost cycle": "Royal Ghost Cycle",
    "miner poison (goblin hut)": "Miner Poison",
    "chaos league": "Miner Poison",
    "trolled my way": "Suspicious Bush Cycle",
    "suspicious bush troll cycle": "Suspicious Bush Cycle",
}


def normalise_archetype(name: str) -> str:
    """Map a free-text archetype name to the nearest canonical name.

    Priority:
    1. Exact canonical match
    2. Known alias (case-insensitive)
    3. Substring match against canonical names
    4. Falls back to "Unknown"
    """
    if not name:
        return "Unknown"
    stripped = name.strip()
    if stripped in CANONICAL_ARCHETYPES:
        return stripped
    key = stripped.lower()
    if key in _ALIAS_MAP:
        return _ALIAS_MAP[key]
    # Substring match
    for canonical in sorted(CANONICAL_ARCHETYPES):
        if canonical.lower() in key or key in canonical.lower():
            return canonical
    return "Unknown"


def archetype_pair_key(player: str, opp: str) -> str:
    """Return canonical 'PlayerArch vs OppArch' key used as a DB lookup."""
    return f"{normalise_archetype(player)} vs {normalise_archetype(opp)}"
