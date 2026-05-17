#!/usr/bin/env python3
"""
Generate synthetic matchup CoT training pairs for clash-royale-coach SFT.

Three modes of matchup coverage:
  1. META     — curated real meta archetypes from RoyaleAPI (April 2026)
  2. RANDOM   -- random valid 8-card decks drawn from the full CR card pool
  3. BOTH     — interleaved meta + random (default)

Bypasses YouTube → Whisper. Writes ShareGPT JSONL directly to
/data/training/coaching_pairs.jsonl in the same format as n8n Workflow B.

deepseek-r1:8b in Ollama puts CoT in `reasoning` and the final answer in
`content`. We read both fields and stitch them into <think>...</think> format.

Usage (on fluffy):
    python3 generate_matchup_data.py                      # meta + random, 3 pairs each
    python3 generate_matchup_data.py --mode meta          # only meta archetypes
    python3 generate_matchup_data.py --mode random --random-matchups 200
    python3 generate_matchup_data.py --pairs-per-matchup 4
    python3 generate_matchup_data.py --dry-run
    python3 generate_matchup_data.py --limit 10
"""

import argparse
import json
import random
import re
import time
from itertools import combinations
from pathlib import Path

from openai import OpenAI

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

OLLAMA_BASE_URL = "http://100.81.153.11:11434/v1"
OLLAMA_API_KEY = "ollama"
MODEL = "deepseek-r1:8b"
MAX_TOKENS = 6000

COACHING_PAIRS_FILE = Path("/data/training/coaching_pairs.jsonl")
CHECKPOINT_FILE = Path("/data/training/matchup_gen_checkpoint.json")

SYSTEM_PROMPT = (
    "You are an elite Clash Royale coach trained on professional player VODs, "
    "tournament commentary, and competitive meta analysis. "
    "You reason through game situations step by step before giving advice."
)

# Quality filter constants — mirror n8n_workflow_b_format_jsonl.js exactly
MIN_ANSWER_LENGTH = 50
MAX_RESTATEMENT_RATIO = 0.7
MAX_MISSING_CARDS = 4  # allow up to 4 of 16 unique cards uncovered
STOP_WORDS = {
    "the",
    "a",
    "an",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "have",
    "has",
    "had",
    "do",
    "does",
    "did",
    "will",
    "would",
    "could",
    "should",
    "may",
    "might",
    "can",
    "to",
    "of",
    "in",
    "on",
    "at",
    "for",
    "with",
    "by",
    "from",
    "that",
    "this",
    "it",
    "its",
    "you",
    "your",
    "we",
    "our",
    "they",
    "their",
    "what",
    "when",
    "how",
    "why",
    "which",
    "who",
    "and",
    "or",
    "but",
    "if",
    "then",
    "so",
    "as",
    "up",
    "out",
}

# ---------------------------------------------------------------------------
# Full authoritative card list — sourced from the official CR API
# (GET https://api.clashroyale.com/v1/cards, April 2026, 121 cards)
# Format: {name: elixir_cost}   Mirror has 0 cost (copies last card played)
# ---------------------------------------------------------------------------

ALL_CR_CARDS: dict[str, int] = {
    "Archer Queen": 5,
    "Archers": 3,
    "Arrows": 3,
    "Baby Dragon": 4,
    "Balloon": 5,
    "Bandit": 3,
    "Barbarian Barrel": 2,
    "Barbarian Hut": 6,
    "Barbarians": 5,
    "Bats": 2,
    "Battle Healer": 4,
    "Battle Ram": 4,
    "Berserker": 2,
    "Bomb Tower": 4,
    "Bomber": 2,
    "Boss Bandit": 6,
    "Bowler": 5,
    "Cannon": 3,
    "Cannon Cart": 5,
    "Clone": 3,
    "Dark Prince": 4,
    "Dart Goblin": 3,
    "Earthquake": 3,
    "Electro Dragon": 5,
    "Electro Giant": 7,
    "Electro Spirit": 1,
    "Electro Wizard": 4,
    "Elite Barbarians": 6,
    "Elixir Collector": 6,
    "Elixir Golem": 3,
    "Executioner": 5,
    "Fire Spirit": 1,
    "Fireball": 4,
    "Firecracker": 3,
    "Fisherman": 3,
    "Flying Machine": 4,
    "Freeze": 4,
    "Furnace": 4,
    "Giant": 5,
    "Giant Skeleton": 6,
    "Giant Snowball": 2,
    "Goblin Barrel": 3,
    "Goblin Cage": 4,
    "Goblin Curse": 2,
    "Goblin Demolisher": 4,
    "Goblin Drill": 4,
    "Goblin Gang": 3,
    "Goblin Giant": 6,
    "Goblin Hut": 4,
    "Goblin Machine": 5,
    "Goblinstein": 5,
    "Goblins": 2,
    "Golem": 8,
    "Graveyard": 5,
    "Guards": 3,
    "Heal Spirit": 1,
    "Hog Rider": 4,
    "Hunter": 4,
    "Ice Golem": 2,
    "Ice Spirit": 1,
    "Ice Wizard": 3,
    "Inferno Dragon": 4,
    "Inferno Tower": 5,
    "Knight": 3,
    "Lava Hound": 7,
    "Lightning": 6,
    "Little Prince": 3,
    "Lumberjack": 4,
    "Magic Archer": 4,
    "Mega Knight": 7,
    "Mega Minion": 3,
    "Mighty Miner": 4,
    "Miner": 3,
    "Mini P.E.K.K.A": 4,
    "Minion Horde": 5,
    "Minions": 3,
    "Mirror": 0,
    "Monk": 5,
    "Mortar": 4,
    "Mother Witch": 4,
    "Musketeer": 4,
    "Night Witch": 4,
    "P.E.K.K.A": 7,
    "Phoenix": 4,
    "Poison": 4,
    "Prince": 5,
    "Princess": 3,
    "Rage": 2,
    "Ram Rider": 5,
    "Rascals": 5,
    "Rocket": 6,
    "Royal Delivery": 3,
    "Royal Ghost": 3,
    "Royal Giant": 6,
    "Royal Hogs": 5,
    "Royal Recruits": 7,
    "Rune Giant": 4,
    "Skeleton Army": 3,
    "Skeleton Barrel": 3,
    "Skeleton Dragons": 4,
    "Skeleton King": 4,
    "Skeletons": 1,
    "Sparky": 6,
    "Spear Goblins": 2,
    "Spirit Empress": 6,
    "Suspicious Bush": 2,
    "Tesla": 4,
    "The Log": 2,
    "Three Musketeers": 9,
    "Tombstone": 3,
    "Tornado": 3,
    "Valkyrie": 4,
    "Vines": 3,
    "Void": 3,
    "Wall Breakers": 2,
    "Witch": 5,
    "Wizard": 5,
    "X-Bow": 6,
    "Zap": 2,
    "Zappies": 4,
    "Golden Knight": 4,
}

# Cards excluded from random deck generation:
# Mirror (cost 0, copies last card — invalid without context)
_RANDOM_EXCLUDED = {"Mirror"}

# ---------------------------------------------------------------------------
# Card-seeded archetypes — one deck per under-represented card.
# These guarantee every CR card appears in training data regardless of
# whether random sampling happens to include it.
# Each deck is a plausible (not necessarily meta) 8-card build that
# features the target card in a natural context.
# ---------------------------------------------------------------------------

CARD_SEEDED_ARCHETYPES: dict[str, list[str]] = {
    # Champions (high-skill cards that need dedicated coverage)
    "Archer Queen Cycle": [
        "Archer Queen",
        "Hog Rider",
        "Ice Spirit",
        "Skeletons",
        "The Log",
        "Fireball",
        "Musketeer",
        "Cannon",
    ],
    "Monk Bridge Spam": [
        "Monk",
        "Battle Ram",
        "Bandit",
        "Royal Ghost",
        "Electro Wizard",
        "Magic Archer",
        "Poison",
        "Zap",
    ],
    # Air/Splash cards
    "Baby Dragon Hog": [
        "Baby Dragon",
        "Hog Rider",
        "Valkyrie",
        "The Log",
        "Fireball",
        "Skeletons",
        "Ice Spirit",
        "Electro Spirit",
    ],
    "Wizard Giant": [
        "Wizard",
        "Giant",
        "Prince",
        "Poison",
        "Zap",
        "Mega Minion",
        "The Log",
        "Ice Spirit",
    ],
    "Witch Golem": [
        "Witch",
        "Golem",
        "Dark Prince",
        "Lightning",
        "Mega Minion",
        "Zap",
        "The Log",
        "Elixir Collector",
    ],
    "Skeleton Dragons Beatdown": [
        "Skeleton Dragons",
        "Giant",
        "Bowler",
        "Poison",
        "Zap",
        "The Log",
        "Mega Minion",
        "Ice Spirit",
    ],
    "Phoenix Balloon": [
        "Phoenix",
        "Balloon",
        "Lumberjack",
        "Mega Minion",
        "Zap",
        "The Log",
        "Goblin Gang",
        "Fireball",
    ],
    "Mother Witch Hog": [
        "Mother Witch",
        "Hog Rider",
        "Goblin Gang",
        "The Log",
        "Fireball",
        "Ice Spirit",
        "Knight",
        "Musketeer",
    ],
    # Buildings / Defensive structures
    "Furnace Hog": [
        "Furnace",
        "Hog Rider",
        "Knight",
        "The Log",
        "Fireball",
        "Skeletons",
        "Ice Spirit",
        "Musketeer",
    ],
    "Bomb Tower Miner": [
        "Bomb Tower",
        "Miner",
        "Poison",
        "Goblin Gang",
        "The Log",
        "Fireball",
        "Ice Spirit",
        "Dart Goblin",
    ],
    "Goblin Hut Bait": [
        "Goblin Hut",
        "Goblin Barrel",
        "Dart Goblin",
        "Goblin Gang",
        "Knight",
        "Ice Spirit",
        "The Log",
        "Fireball",
    ],
    "Inferno Tower Giant": [
        "Inferno Tower",
        "Giant",
        "Graveyard",
        "Poison",
        "Mega Minion",
        "Zap",
        "The Log",
        "Guards",
    ],
    # Small spell / chip cards
    "Fire Spirit Bait": [
        "Fire Spirit",
        "Goblin Barrel",
        "Dart Goblin",
        "Firecracker",
        "Knight",
        "Cannon",
        "The Log",
        "Barbarian Barrel",
    ],
    "Heal Spirit Graveyard": [
        "Heal Spirit",
        "Graveyard",
        "Giant",
        "Poison",
        "Mega Minion",
        "Tornado",
        "The Log",
        "Guards",
    ],
    "Royal Delivery Hog": [
        "Royal Delivery",
        "Hog Rider",
        "Ice Golem",
        "Musketeer",
        "The Log",
        "Fireball",
        "Skeletons",
        "Ice Spirit",
    ],
    # Clone / Freeze / niche spells
    "Clone Balloon": [
        "Clone",
        "Balloon",
        "Witch",
        "Mega Minion",
        "Zap",
        "Goblin Gang",
        "The Log",
        "Lightning",
    ],
    # New / uncommon cards
    "Berserker Cycle": [
        "Berserker",
        "Hog Rider",
        "Ice Spirit",
        "Skeletons",
        "The Log",
        "Fireball",
        "Musketeer",
        "Cannon",
    ],
    "Goblin Curse Bait": [
        "Goblin Curse",
        "Goblin Barrel",
        "Dart Goblin",
        "Goblin Gang",
        "Knight",
        "Ice Spirit",
        "The Log",
        "Firecracker",
    ],
    "Spirit Empress Control": [
        "Spirit Empress",
        "Bowler",
        "Cannon Cart",
        "Dart Goblin",
        "Guards",
        "Mother Witch",
        "Vines",
        "The Log",
    ],
    "Void X-Bow": [
        "Void",
        "X-Bow",
        "Tesla",
        "Ice Spirit",
        "The Log",
        "Skeletons",
        "Fireball",
        "Knight",
    ],
    "Boss Bandit Bridge": [
        "Boss Bandit",
        "Battle Ram",
        "Bandit",
        "Electro Wizard",
        "Magic Archer",
        "Poison",
        "Zap",
        "The Log",
    ],
    # Situational / positional cards
    "Spear Goblins Hog": [
        "Spear Goblins",
        "Hog Rider",
        "Goblin Gang",
        "The Log",
        "Fireball",
        "Ice Spirit",
        "Knight",
        "Cannon",
    ],
    "Giant Skeleton Beatdown": [
        "Giant Skeleton",
        "Night Witch",
        "Mega Minion",
        "Lightning",
        "Zap",
        "The Log",
        "Elixir Collector",
        "Dark Prince",
    ],
}

# ---------------------------------------------------------------------------
# Meta archetypes — sourced from RoyaleAPI leaderboard decks, April 2026
# Each is a list of exactly 8 valid CR card names.
# Evolution cards map to their base card names (Evolved Royal Giant → Royal Giant).
# ---------------------------------------------------------------------------

META_ARCHETYPES: dict[str, list[str]] = {
    # ── Cycle / Fast ────────────────────────────────────────────────────────
    "2.6 Hog Cycle": [
        "Hog Rider",
        "Ice Golem",
        "Musketeer",
        "The Log",
        "Fireball",
        "Skeletons",
        "Ice Spirit",
        "Cannon",
    ],
    "Hog Earthquake Cycle": [
        "Hog Rider",
        "Cannon",
        "Skeletons",
        "Ice Spirit",
        "The Log",
        "Earthquake",
        "Knight",
        "Archers",
    ],
    "Hog Firecracker": [
        "Hog Rider",
        "Firecracker",
        "Mini P.E.K.K.A",
        "Goblin Barrel",
        "Ice Spirit",
        "Knight",
        "The Log",
        "Skeletons",
    ],
    "Ram Rider Cycle": [
        "Ram Rider",
        "Hog Rider",
        "Zap",
        "Fireball",
        "Ice Golem",
        "Musketeer",
        "Skeletons",
        "The Log",
    ],
    "Miner Wall Breakers": [
        "Miner",
        "Wall Breakers",
        "Goblin Gang",
        "The Log",
        "Fireball",
        "Musketeer",
        "Ice Spirit",
        "Electro Wizard",
    ],
    # ── Bait ────────────────────────────────────────────────────────────────
    "Log Bait": [
        "Goblin Barrel",
        "Dart Goblin",
        "Firecracker",
        "Goblin Gang",
        "Knight",
        "Ice Spirit",
        "Cannon",
        "The Log",
    ],
    "Double Prince Bait": [
        "Dark Prince",
        "Prince",
        "Dart Goblin",
        "Goblin Barrel",
        "Princess",
        "Goblin Gang",
        "Knight",
        "The Log",
    ],
    "Mortar Bait": [
        "Mortar",
        "Princess",
        "Goblin Barrel",
        "Knight",
        "Rocket",
        "The Log",
        "Goblin Gang",
        "Barbarian Barrel",
    ],
    "Golden Knight Bait": [
        "Golden Knight",
        "Cannon Cart",
        "Dark Prince",
        "Dart Goblin",
        "Goblin Barrel",
        "Princess",
        "Rocket",
        "The Log",
    ],
    "Skeleton Barrel Bush": [
        "Skeleton Barrel",
        "Royal Ghost",
        "Suspicious Bush",
        "Dark Prince",
        "Rascals",
        "Dart Goblin",
        "Barbarian Barrel",
        "The Log",
    ],
    # ── Beatdown ────────────────────────────────────────────────────────────
    "Lava Loon": [
        "Lava Hound",
        "Balloon",
        "Mega Minion",
        "Tombstone",
        "Lightning",
        "Zap",
        "Barbarians",
        "The Log",
    ],
    "Lava Loon Tornado": [
        "Lava Hound",
        "Balloon",
        "Mega Minion",
        "Bats",
        "Giant Snowball",
        "Rage",
        "Tornado",
        "Barbarians",
    ],
    "Night Witch Balloon": [
        "Balloon",
        "Night Witch",
        "Lumberjack",
        "Mega Minion",
        "Zap",
        "The Log",
        "Goblin Gang",
        "Fireball",
    ],
    "Balloon Freeze": [
        "Balloon",
        "Freeze",
        "Lumberjack",
        "Mega Minion",
        "Goblin Gang",
        "Zap",
        "The Log",
        "Electro Spirit",
    ],
    "Giant Double Prince": [
        "Giant",
        "Dark Prince",
        "Prince",
        "Poison",
        "Zap",
        "Mega Minion",
        "Bowler",
        "The Log",
    ],
    "Giant Graveyard": [
        "Giant",
        "Graveyard",
        "Poison",
        "Mega Minion",
        "Electro Dragon",
        "Tombstone",
        "Guards",
        "The Log",
    ],
    "Graveyard Freeze": [
        "Graveyard",
        "Freeze",
        "Giant",
        "Mega Minion",
        "Poison",
        "Tornado",
        "Goblin Gang",
        "Electro Dragon",
    ],
    "Goblin Giant Sparky": [
        "Goblin Giant",
        "Sparky",
        "Goblin Gang",
        "Poison",
        "Zap",
        "The Log",
        "Mega Minion",
        "Electro Wizard",
    ],
    "Golem Beatdown": [
        "Golem",
        "Night Witch",
        "Mega Minion",
        "Lightning",
        "Zap",
        "The Log",
        "Elixir Collector",
        "Dark Prince",
    ],
    "Three Musketeers": [
        "Three Musketeers",
        "Battle Ram",
        "Skeletons",
        "The Log",
        "Elixir Collector",
        "Dark Prince",
        "Zap",
        "Minions",
    ],
    # ── Bridge Spam ─────────────────────────────────────────────────────────
    "PEKKA Bridge Spam": [
        "P.E.K.K.A",
        "Battle Ram",
        "Bandit",
        "Royal Ghost",
        "Electro Wizard",
        "Magic Archer",
        "Poison",
        "Zap",
    ],
    "Mega Knight Skeleton King": [
        "Mega Knight",
        "Skeleton King",
        "Skeleton Army",
        "Poison",
        "Zap",
        "Magic Archer",
        "Goblin Gang",
        "The Log",
    ],
    # ── Siege ───────────────────────────────────────────────────────────────
    "X-Bow Cycle": [
        "X-Bow",
        "Tesla",
        "Ice Spirit",
        "The Log",
        "Skeletons",
        "Fireball",
        "Knight",
        "Archers",
    ],
    "Mortar Rune Giant": [
        "Mortar",
        "Rune Giant",
        "Goblin Barrel",
        "Princess",
        "Dart Goblin",
        "The Log",
        "Rocket",
        "Barbarian Barrel",
    ],
    # ── Control ─────────────────────────────────────────────────────────────
    "Royal Giant Control": [
        "Royal Giant",
        "Royal Ghost",
        "Fisherman",
        "Fireball",
        "Hunter",
        "Electro Spirit",
        "Skeletons",
        "The Log",
    ],
    "Electro Giant Control": [
        "Electro Giant",
        "Tornado",
        "Battle Healer",
        "Zap",
        "The Log",
        "Mega Minion",
        "Barbarian Barrel",
        "Poison",
    ],
    "Miner Poison Control": [
        "Miner",
        "Poison",
        "Cannon",
        "Prince",
        "Ice Spirit",
        "The Log",
        "Skeletons",
        "Fireball",
    ],
    "Balloon Executioner": [
        "Balloon",
        "Executioner",
        "Miner",
        "Vines",
        "Guards",
        "Tornado",
        "Cannon",
        "Freeze",
    ],
    "Goblinstein Control": [
        "Goblinstein",
        "Goblin Cage",
        "Valkyrie",
        "Guards",
        "Ice Wizard",
        "Graveyard",
        "Poison",
        "The Log",
    ],
    # ── Dual Win Condition ───────────────────────────────────────────────────
    "Hog Goblin Barrel": [
        "Hog Rider",
        "Goblin Barrel",
        "Mega Knight",
        "Hunter",
        "Inferno Dragon",
        "Dart Goblin",
        "Skeleton Army",
        "The Log",
    ],
    "Goblin Drill Hog": [
        "Goblin Drill",
        "Hog Rider",
        "Ice Spirit",
        "Skeletons",
        "The Log",
        "Fireball",
        "Knight",
        "Cannon",
    ],
    # ── Dual Lane ───────────────────────────────────────────────────────────
    "Royal Hogs Recruits": [
        "Royal Recruits",
        "Royal Hogs",
        "Zappies",
        "Flying Machine",
        "Goblin Cage",
        "Fireball",
        "Arrows",
        "Barbarian Barrel",
    ],
}

# ---------------------------------------------------------------------------
# Card-name aliases for hallucination check
# If the deck contains the key, the value(s) are permitted in the answer
# because the model naturally refers to the card by a shortened or related name.
# ---------------------------------------------------------------------------

_CARD_ALIASES: dict[str, list[str]] = {
    "Three Musketeers": ["Musketeer"],  # spawns 3 individual Musketeers
    "Elixir Golem": ["Battle Healer"],  # splits into Battle Healer on death
    "Goblin Gang": ["Goblins", "Spear Goblins"],
    "Night Witch": ["Witch"],
    "Electro Wizard": ["Wizard"],
    "Mini P.E.K.K.A": ["P.E.K.K.A", "Mini PEKKA", "PEKKA"],
    "P.E.K.K.A": ["PEKKA"],
    "Inferno Dragon": ["Dragon"],
    "Skeleton Dragons": ["Dragon", "Skeletons"],
    "Goblinstein": ["Goblin"],
    "Rune Giant": ["Giant"],
}

# ---------------------------------------------------------------------------
# Question templates
# ---------------------------------------------------------------------------

QUESTION_TEMPLATES = [
    "My deck is {player_deck}. My opponent is running {opp_deck}. "
    "What is my win rate in this matchup and what is my overall game plan?",
    "I'm playing {player_archetype} ({player_deck}) against {opp_archetype} ({opp_deck}). "
    "What should my strategy be in single elixir and double elixir?",
    "Matchup question: {player_deck} vs {opp_deck}. "
    "Which side is favored and why? Give me the key interactions I need to understand.",
    "How do I play {player_deck} against {opp_deck}? "
    "Focus on what I should watch out for and when to make my big push.",
    "I keep losing with {player_deck} against {opp_deck}. "
    "What am I probably doing wrong and what is the correct approach?",
    "Win rate question: {player_deck} vs {opp_deck}. "
    "Who wins, and what is the deciding factor in this matchup?",
    "My deck is {player_deck} and I just matched against {opp_deck}. "
    "Walk me through how to play this matchup from first card to overtime.",
]

# ---------------------------------------------------------------------------
# Random deck generation (for off-meta / draft mode coverage)
# ---------------------------------------------------------------------------


def generate_random_deck(card_pool: list[str], rng: random.Random) -> list[str]:
    """
    Draw 8 unique cards from card_pool with a soft constraint on average
    elixir cost (2.5 – 5.5) so the deck is at least plausibly playable.
    Retries up to 20 times before relaxing the cost constraint.
    """
    eligible = [c for c in card_pool if c not in _RANDOM_EXCLUDED]
    for attempt in range(40):
        deck = rng.sample(eligible, 8)
        avg = sum(ALL_CR_CARDS.get(c, 4) for c in deck) / 8
        if attempt < 20 and not (2.5 <= avg <= 5.5):
            continue
        return sorted(deck)
    return rng.sample(eligible, 8)


def random_deck_label(deck: list[str]) -> str:
    """Produce a short human-readable label for a random deck."""
    high_elixir = [c for c in deck if ALL_CR_CARDS.get(c, 4) >= 6]
    if high_elixir:
        return f"Random ({high_elixir[0]} build)"
    return "Random Draft"


# ---------------------------------------------------------------------------
# Helpers — quality / validation
# ---------------------------------------------------------------------------


def content_words(text: str) -> list[str]:
    return [w for w in text.lower().split() if len(w) > 3 and w not in STOP_WORDS]


def restatement_ratio(question: str, answer: str) -> float:
    q_words = set(content_words(question))
    if not q_words:
        return 0.0
    overlap = sum(1 for w in content_words(answer) if w in q_words)
    return overlap / len(q_words)


def passes_quality_filter(question: str, think: str, answer: str) -> tuple[bool, str]:
    if not question.strip() or not answer.strip():
        return False, "empty question or answer"
    if not think.strip():
        return False, "empty think block (CoT required)"
    if len(answer.strip()) < MIN_ANSWER_LENGTH:
        return False, f"answer too short ({len(answer.strip())} chars)"
    if restatement_ratio(question, answer) > MAX_RESTATEMENT_RATIO:
        return False, "answer restates the question"
    return True, ""


def _card_mentioned(card: str, text: str) -> bool:
    return bool(re.search(re.escape(card), text, re.IGNORECASE))


def check_card_coverage(deck_cards: list[str], think: str, answer: str) -> list[str]:
    """Return list of cards not mentioned anywhere in think+answer."""
    full = think + " " + answer
    return [c for c in deck_cards if not _card_mentioned(c, full)]


def check_no_hallucinated_cards(deck_cards: list[str], answer: str) -> list[str]:
    """Return list of non-deck CR card names that appear in the answer."""
    deck_set = {c.lower() for c in deck_cards}
    allowed: set[str] = set(deck_set)
    for parent, aliases in _CARD_ALIASES.items():
        if parent.lower() in deck_set:
            allowed.update(a.lower() for a in aliases)

    return [
        card
        for card in ALL_CR_CARDS
        if card.lower() not in allowed and _card_mentioned(card, answer)
    ]


# ---------------------------------------------------------------------------
# Prompt builder
# ---------------------------------------------------------------------------


def build_prompt(
    player_label: str,
    player_deck: list[str],
    opp_label: str,
    opp_deck: list[str],
    n_pairs: int,
) -> str:
    p_str = ", ".join(player_deck)
    o_str = ", ".join(opp_deck)
    all_cards = sorted(set(player_deck) | set(opp_deck))

    templates = random.sample(QUESTION_TEMPLATES, min(n_pairs, len(QUESTION_TEMPLATES)))
    q_preview = "\n".join(
        f"  Q{i + 1}: "
        + t.format(
            player_deck=p_str,
            opp_deck=o_str,
            player_archetype=player_label,
            opp_archetype=opp_label,
        )
        for i, t in enumerate(templates)
    )

    return f"""You are generating Clash Royale coaching training data.

Generate exactly {n_pairs} coaching Q&A pairs about this specific matchup:

Player deck ({player_label}): {p_str}
Opponent deck ({opp_label}):  {o_str}

Use these question phrasings (adapt wording naturally):
{q_preview}

For each pair output a JSON object with two fields:
- "question": the coaching question
- "answer": 3-6 sentences of concrete, actionable coaching advice. Must include
  a win percentage estimate, the decisive card interactions, and strategy for
  single elixir and double elixir phases.

STRICT RULES:
1. In "answer", only reference cards from this whitelist: {all_cards}
2. Never invent card names not in either deck
3. Answer must be ≥50 characters and include a win percentage

Output a valid JSON array only (no other text):
[
  {{"question": "...", "answer": "..."}},
  ...
]"""


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------


def extract_pairs(content: str) -> list[dict]:
    for pattern in (r"\[[\s\S]*\]", r"\{[\s\S]*\}"):
        m = re.search(pattern, content)
        if m:
            try:
                result = json.loads(m.group(0))
                return result if isinstance(result, list) else [result]
            except json.JSONDecodeError:
                pass
    return []


def to_sharegpt_line(question: str, think: str, answer: str, key: str) -> str:
    return json.dumps(
        {
            "conversations": [
                {"from": "system", "value": SYSTEM_PROMPT},
                {"from": "human", "value": question},
                {"from": "gpt", "value": f"<think>\n{think}\n</think>\n\n{answer}"},
            ],
            "source": f"synthetic_matchup:{key}",
        },
        ensure_ascii=False,
    )


# ---------------------------------------------------------------------------
# Checkpoint
# ---------------------------------------------------------------------------


def load_checkpoint() -> set[str]:
    if not CHECKPOINT_FILE.exists():
        return set()
    try:
        return set(json.loads(CHECKPOINT_FILE.read_text()).get("completed", []))
    except (json.JSONDecodeError, KeyError):
        return set()


def save_checkpoint(completed: set[str]) -> None:
    CHECKPOINT_FILE.write_text(json.dumps({"completed": sorted(completed)}, indent=2))


# ---------------------------------------------------------------------------
# Main generation loop
# ---------------------------------------------------------------------------


def generate(args: argparse.Namespace) -> None:  # noqa: PLR0912, PLR0915
    client = OpenAI(base_url=OLLAMA_BASE_URL, api_key=OLLAMA_API_KEY)
    rng = random.Random()  # unseeded — different random decks each run

    # ── Build matchup list ──────────────────────────────────────────────────
    matchups: list[tuple[str, list[str], str, list[str]]] = []  # (label_p, deck_p, label_o, deck_o)

    if args.mode in ("meta", "both"):
        # Meta vs meta matchups (both sides)
        names = list(META_ARCHETYPES.keys())
        for a, b in combinations(names, 2):
            matchups.append((a, META_ARCHETYPES[a], b, META_ARCHETYPES[b]))
            matchups.append((b, META_ARCHETYPES[b], a, META_ARCHETYPES[a]))

        # Card-seeded vs meta — each seeded deck faces every meta archetype
        # so under-represented cards get real competitive matchup context
        for seed_name, seed_deck in CARD_SEEDED_ARCHETYPES.items():
            for meta_name, meta_deck in META_ARCHETYPES.items():
                matchups.append((seed_name, seed_deck, meta_name, meta_deck))
                matchups.append((meta_name, meta_deck, seed_name, seed_deck))
        # Seeded vs seeded cross-matchups
        seed_names = list(CARD_SEEDED_ARCHETYPES.keys())
        for a, b in combinations(seed_names, 2):
            matchups.append((a, CARD_SEEDED_ARCHETYPES[a], b, CARD_SEEDED_ARCHETYPES[b]))
            matchups.append((b, CARD_SEEDED_ARCHETYPES[b], a, CARD_SEEDED_ARCHETYPES[a]))

    if args.mode in ("random", "both"):
        card_pool = [c for c in ALL_CR_CARDS if c not in _RANDOM_EXCLUDED]
        for _ in range(args.random_matchups):
            d1 = generate_random_deck(card_pool, rng)
            d2 = generate_random_deck(card_pool, rng)
            l1 = random_deck_label(d1)
            l2 = random_deck_label(d2)
            matchups.append((l1, d1, l2, d2))

    rng.shuffle(matchups)
    if args.limit:
        matchups = matchups[: args.limit]

    completed = load_checkpoint()
    pending = [m for m in matchups if f"{m[0]}|{m[2]}" not in completed]

    print(f"[matchup-gen] Mode:            {args.mode}")
    print(f"[matchup-gen] Total matchups:  {len(matchups)}")
    print(f"[matchup-gen] Already done:    {len(completed)}")
    print(f"[matchup-gen] Pending:         {len(pending)}")
    print(f"[matchup-gen] Pairs/matchup:   {args.pairs_per_matchup}")
    print(f"[matchup-gen] Model:           {MODEL}")
    print(f"[matchup-gen] Output:          {COACHING_PAIRS_FILE}")
    print()

    if args.dry_run:
        pl, pd, ol, od = pending[0] if pending else list(matchups[0])
        print("=== DRY RUN — first prompt ===")
        print(build_prompt(pl, pd, ol, od, args.pairs_per_matchup))
        return

    COACHING_PAIRS_FILE.parent.mkdir(parents=True, exist_ok=True)
    total_written = total_skipped = 0

    for idx, (pl, pd, ol, od) in enumerate(pending, 1):
        key = f"{pl}|{ol}"
        print(f"[{idx}/{len(pending)}] {pl} vs {ol}", flush=True)

        prompt = build_prompt(pl, pd, ol, od, args.pairs_per_matchup)

        try:
            resp = client.chat.completions.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                temperature=0.7,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            )
            msg = resp.choices[0].message
            content = (msg.content or "").strip()
            reasoning = ""
            if hasattr(msg, "reasoning") and msg.reasoning:
                reasoning = msg.reasoning.strip()
            elif hasattr(msg, "model_extra") and msg.model_extra:
                reasoning = (msg.model_extra.get("reasoning") or "").strip()
        except Exception as exc:
            print(f"  ERROR: {exc}", flush=True)
            time.sleep(5)
            continue

        if not content:
            print("  WARN: empty content — skipping", flush=True)
            continue

        pairs = extract_pairs(content)
        if not pairs:
            print("  WARN: JSON parse failed — skipping", flush=True)
            print(f"  Content[:300]: {content[:300]!r}", flush=True)
            continue

        # Deduplicated combined card list (preserves order, removes shared cards)
        seen: set[str] = set()
        all_deck_cards: list[str] = []
        for c in pd + od:
            if c not in seen:
                seen.add(c)
                all_deck_cards.append(c)

        written_this = 0
        with COACHING_PAIRS_FILE.open("a", encoding="utf-8") as f:
            for pair in pairs:
                question = str(pair.get("question", "")).strip()
                answer = str(pair.get("answer", "")).strip()
                think = reasoning  # deepseek-r1 `reasoning` field → <think> block

                # 1. Basic quality (mirrors n8n Workflow B JS filter)
                ok, reason = passes_quality_filter(question, think, answer)
                if not ok:
                    print(f"  SKIP [{reason}]", flush=True)
                    total_skipped += 1
                    continue

                # 2. Card coverage — model must address ≥75% of the 16 cards
                missing = check_card_coverage(all_deck_cards, think, answer)
                if len(missing) > MAX_MISSING_CARDS:
                    print(f"  SKIP [missing {len(missing)} cards: {missing}]", flush=True)
                    total_skipped += 1
                    continue
                if missing:
                    print(f"  WARN [uncovered: {missing}] — writing", flush=True)

                # 3. Hallucination check — answer must not name non-deck CR cards
                hallucinated = check_no_hallucinated_cards(all_deck_cards, answer)
                if hallucinated:
                    print(f"  SKIP [hallucinated: {hallucinated}]", flush=True)
                    total_skipped += 1
                    continue

                f.write(to_sharegpt_line(question, think, answer, key) + "\n")
                written_this += 1
                total_written += 1

        print(
            f"  Wrote {written_this}/{len(pairs)} "
            f"(total: {total_written}, skipped: {total_skipped})",
            flush=True,
        )
        completed.add(key)
        save_checkpoint(completed)
        time.sleep(1)

    print()
    print(f"[matchup-gen] Done. Written: {total_written}, skipped: {total_skipped}")
    print(f"[matchup-gen] File now has {sum(1 for _ in COACHING_PAIRS_FILE.open())} lines")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    p = argparse.ArgumentParser(description="Generate synthetic matchup CoT SFT data")
    p.add_argument(
        "--mode",
        choices=("meta", "random", "both"),
        default="both",
        help="Which matchups to generate (default: both)",
    )
    p.add_argument(
        "--random-matchups",
        type=int,
        default=500,
        help="Number of random deck matchups when mode=random/both (default: 500)",
    )
    p.add_argument(
        "--pairs-per-matchup", type=int, default=3, help="Q&A pairs per matchup (default: 3)"
    )
    p.add_argument(
        "--limit", type=int, default=0, help="Stop after N matchups — useful for testing"
    )
    p.add_argument("--dry-run", action="store_true", help="Print the first prompt and exit")
    args = p.parse_args()
    generate(args)


if __name__ == "__main__":
    main()
