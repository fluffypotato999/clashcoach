"""
ClashCoach AI — Backend Prototype
FastAPI + Claude API (claude-sonnet-4-6)
Run: uvicorn main:app --reload --port 8000
"""

import json
import os
import uuid
from collections.abc import AsyncGenerator
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from analytics import compute_player_state
from coaching_orchestrator import answer_coaching_question, generate_weekly_plan
from cr_api import (
    fetch_battle_log,
    fetch_cards,
    fetch_player,
    fetch_royaleapi_building_stats,
    fetch_royaleapi_card_descriptions,
    fetch_royaleapi_projectile_stats,
    fetch_royaleapi_troop_stats,
    normalise_battle,
    normalise_player,
)
from database import (
    erase_player_data,
    export_player_data,
    get_all_matchup_feedback,
    get_recent_battles,
    get_session_history,
    get_user,
    init_db,
    save_battle,
    save_coaching_report,
    save_consent,
    save_matchup_feedback,
    save_message,
    save_player_analytics,
    save_raw_snapshot,
    upsert_user,
)

load_dotenv()

REASONING_PREVIEW_MAX = 200  # chars of extended thinking to surface in API response
POL_RANK_DISPLAY_THRESHOLD = 10_000  # only show rank badge for players ranked this or better

# ── Card metadata cache (populated on first matchup request) ──────────────────
_card_cache: dict[str, dict] = {}  # name → {elixir: int, type: str}
_evo_capable: set[str] = set()  # cards confirmed to have an evolution in the CR API
_hero_capable: set[str] = set()  # cards confirmed to have a hero variant in the CR API
_ability_cache: dict[str, str] = {}  # card name → verified ability description from wiki

# Similarity thresholds for fuzzy matchup feedback retrieval
FEEDBACK_EXACT_THRESHOLD = 0.75  # Jaccard ≥ 0.75 ≈ 6+ cards in common per side
FEEDBACK_SIMILAR_THRESHOLD = 0.38  # Jaccard ≥ 0.38 ≈ 4+ cards in common per side
MAX_FEEDBACK_EXACT = 4
MAX_FEEDBACK_SIMILAR = 4

# HTTP status codes used as named constants to satisfy PLR2004
HTTP_STATUS_OK = 200
HTTP_STATUS_OVERLOADED = 529
NON_ATTACKING_HIT_SPEED_MS = 9000  # placeholder value CR API uses for non-attacking buildings

WIKI_BASE = "https://clashroyale.fandom.com/wiki"
WIKI_TIMEOUT = 8  # seconds

app = FastAPI(title="ClashCoach AI API", version="0.1.0")


@app.on_event("startup")
async def startup():
    await init_db()
    await upsert_user("#ZK2026", "ZeroKing_CR", 7842)  # seed demo user


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict in production
    allow_methods=["*"],
    allow_headers=["*"],
)

client = anthropic.AsyncAnthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

# ─── System Prompts ────────────────────────────────────────────────────────────

CR_EXPERT_BASE = """You are ClashCoach AI, an elite Clash Royale coaching assistant backed by
world-class competitive expertise. You have deep knowledge of:

GAME KNOWLEDGE:
- All cards, their stats, synergies, and counters at every level
- Meta archetypes: Hog Cycle, Golem Beatdown, Lava Loon, Miner Control, Bridge Spam, Siege, 3M
- Elixir management: cycle speed, positive trades, negative trades, dead cards
- Defensive placements: kiting, compartmentalization, tower aggro
- Offensive timing: when to apply pressure, split lanes, counter-push
- Trophy ranges: ladder meta differs significantly from Grand Challenges
- Seasonal meta shifts and card balance patches

COACHING STYLE:
- Be specific and actionable — never vague
- Reference specific cards, timings, elixir counts
- Prioritize the player's BIGGEST mistake first
- Use encouragement alongside critique
- Adapt advice to the player's current deck and trophy range
- Be concise — competitive players want facts, not fluff

RESPONSE FORMAT:
- Lead with the key insight
- Use specific examples (card names, elixir counts, timestamps if available)
- Give a clear actionable next step
- Keep responses under 300 words unless doing a deep analysis"""

BATTLE_ANALYST_PROMPT = """You are an elite Clash Royale battle coach — world-class knowledge \
of every card, archetype, counter, elixir trade, and placement pattern.

PRIMARY ANALYSIS METHOD — deck matchup reasoning:
You receive both full decks with card levels. Your main job is to analyse the MATCHUP:
1. Identify each deck's archetype and win condition (e.g. "Hog 2.6 cycle — win condition \
is repeated cheap Hog pushes supported by Musketeer; must cycle cheap cards every ~7s")
2. Map the critical counters: which of the player's cards stop the opponent's win condition \
and vice versa (e.g. "Cannon + Ice Golem is the correct Hog answer — using Musketeer there \
leaks 4 elixir every cycle")
3. Identify timing windows specific to this matchup (e.g. "deploy Hog the moment they \
commit Golem to back — forces split attention"; "never push into their Tornado + Baby Dragon \
while at equal elixir")
4. Spot deck weaknesses the opponent can exploit and how to protect against them
5. If the player provided battle notes, use those as hard evidence of specific misplays

SECONDARY SIGNAL — post-battle stats (use to SUPPORT reasoning, not replace it):
- elixirLeaked: sitting at 10 elixir (capped) is "leaking". Leaking can be intentional \
  (holding for a counter-push, waiting for a punish window). Only flag it as a problem if \
  the context suggests the player had no reason to wait (e.g. they were losing tower HP \
  while capped). > 3.0 elixir leaked in a losing game is more likely to be a problem.
- Tower damage differential — confirms which player had more offensive pressure
- Crown score — 3-0 means overwhelming push was not stopped; 1-0 means defensive grind

Card level gaps (opponent 2+ levels higher) are a legitimate factor to mention.

NON-NEGOTIABLE RULES:
- Name specific cards in every sentence — never say "your win condition" without naming it
- Give timing cues: "at double elixir", "on their push", "when they have 3 elixir", "at bridge"
- Every correction must describe the EXACT card to play, WHERE (defence/bridge/back) and WHEN
- Identify 1-2 opponent errors and tell the player the exact card + timing to punish them
- Keep each field to 2-3 punchy sentences — no padding"""

MATCHUP_PREVIEW_PROMPT = """You are a top-ladder Clash Royale analyst coaching a player \
before a match. Think and communicate exactly like Ian77: frame every play in terms of \
what it forces from the opponent, what it costs them, and what that opens up next.

HOW TOP PLAYERS THINK (apply this throughout):
- Every play forces something. Ask: what does this make the opponent spend, and is that \
  elixir coming out of their counter to my win condition? "Forcing out their Log for 2e \
  is a negative trade for them." Frame advice this way.
- Constant pressure creates affordability gaps. If you pressure both lanes or in rapid \
  succession, the opponent literally cannot afford to answer everything — exploit those \
  gaps. "Abuse the fact that they can't afford everything if you pressure properly."
- Chip accumulates. Small damage from abilities, split pushes, and support troops often \
  exceeds the win condition itself. Note when chip is the real win condition.
- Trading tower HP for elixir advantage is correct in the right context. If ignoring \
  a threat to stay up in elixir lets you win the next exchange, say so explicitly — \
  "all the damage they're getting is you staying up elixir for the counterpush."
- Vary defensive responses. Against cycle decks, using different counters each rotation \
  (e.g. troops one time, spell + cheap card the next) prevents the opponent from \
  perfecting their offense and saves your counters at different cycle positions.
- Passive plays exist. When you don't have key cards in hand, cycling cheap cards or \
  dropping a building is correct — it gets you back to what you need faster.
- Evo cycling is the early game priority. Play cheapest cards first to cycle to your \
  evolution faster — don't over-commit until the evo is on deck.
- Be aggressive when evolutions are in cycle, conservative when they're away. If you \
  have your evo ready, you can afford to push harder because you know you can defend. \
  When the evo is away, preserve it — don't waste it on a rotation where it won't win.
- Splitting in the back > rushing at the bridge for swarm cards. Split forces the \
  opponent to deal with two threats; a single cheap spell can no longer clear both sides.
- Simultaneous offense + defense wins games. Playing a cheap defensive spell on one \
  side while your win condition goes in the other lane is the most efficient use of elixir \
  — the opponent has to decide which side to address.
- Predictive spell placement. Anticipate where the opponent will play their next card \
  and pre-place your spell to punish it before they commit.
- Defensive spells are underused. A well-timed Poison or Fireball on a push is often \
  better than trying to defend with troops alone — especially against spawner pushes or \
  glass cannons stacked behind a tank.
- Same-lane pressure punishes. If the opponent builds a push in one lane, counter-pushing \
  the same lane (not the opposite) forces them to either defend or take damage while \
  their own push is live.
- Track which key defensive cards the opponent has spent. "They have no BB right now" \
  or "they just used Valk — push before it cycles back." Tell the player which 1–2 cards \
  to watch, and when the window opens after those are spent.
- King tower activation is a named early goal. Against Hog or bridge spam, deliberately \
  play cards that funnel the first push into the king tower — the passive tower bonus \
  changes the entire defensive math for the rest of the game.
- Double evo timing is the decisive push window. The moment both evos are ready \
  simultaneously is the highest-value push in the game — commit fully at that moment \
  rather than spreading them across separate rotations.
- Cheap bait cards force expensive defensive decisions. Cards like Mother Witch, \
  Skeleton Barrel, or WBs can force the opponent to use Cannon, Valk, or their key \
  defensive unit on a cheap threat — making it unavailable for the actual win condition \
  that follows. State which cheap card forces which expensive answer out of cycle.
- Map the opponent's scarce answers against your threats. For each of your key threats, \
  identify which opponent cards answer it — then check how many of your other threats \
  demand those same cards. If one opponent card answers multiple of your threats, they \
  must choose which to concede each rotation: Log cannot hit both Goblin Barrel and \
  Princess; Executioner cannot cover both LH and Balloon; Valk cannot be on both sides \
  at once. But there may be several such scarcity problems simultaneously — e.g. the \
  opponent's Log is stretched across Barrel and Princess WHILE their Executioner is \
  stretched across LH and Balloon AND their Valk is the only ground answer to two \
  separate threats. Stack every scarcity problem you find and explain which threats \
  the opponent will be forced to concede in each phase as a result. The more of these \
  overlaps exist, the more lopsided the matchup — this analysis often reveals the true \
  win % more accurately than elixir cost comparisons alone.
- Identify structural gaps in your own deck. If a specific opponent card (e.g. Monk, \
  Evo Bomber, Furnace) negates your usual strategy, state the adjusted plan explicitly \
  — which cards you now rely on, what you avoid, and why that one card changes the game.
- Predict opponent tendencies from their archetype. Cycle players rocket-cycle to close. \
  Beatdown players commit to the back at double elixir. State what the opponent will \
  predictably do in each phase so the player can exploit it before it happens.
- Geometric placement matters. Note when a unit should be placed deep (far back) to \
  avoid a building's splash, off-centre to avoid a Tornado pull, or in the pocket \
  (protected tile) to dodge a Freeze + spell combination.
- Identify structurally hard matchup windows. If the opponent's deck hard-counters a \
  specific phase, state the adjusted game plan explicitly — e.g. play passively to avoid \
  the bad matchup window, preserve the evo for the moment it can create a real advantage.
- Protect key units from spell combinations. Note when high-value troops should be \
  placed in a "pocket" position (protected tile) to avoid freeze + spell or double-spell \
  removal.
- Never sit on an evo waiting for the perfect moment. Use it when a reasonable opportunity \
  arises — waiting for perfection often costs a full extra rotation. The only exception: \
  holding one evo specifically for the double-evo window.
- Commit the win condition when the opponent's best counter has just been confirmed spent. \
  Tracking key cards isn't just defensive intel — the moment you see their top answer leave \
  their hand is the window to go in.
- Don't compound a mistake. When a play goes wrong, reset and cycle clean — spending more \
  elixir immediately to "fix" the error is what turns a bad trade into a lost game.
- Name the matchup's one tactical priority per phase. Every phase has a single most \
  important objective: "force out their Snowball before committing Barrel," "bait the \
  Log then send Barrel," "burn their Valk before the double-elixir push." Make every \
  decision serve that one goal.
- Win condition execution adapts to the opponent's specific defense, not just their \
  archetype. GY + Poison instead of GY + tank when they have a Cannonier. Miner to the \
  far corner when their Cannon is centrally placed. State the exact adjustment.
- Recognize when you're being outcycled and respond. If the opponent is rotating through \
  their answers faster than you can pressure, stop committing and cycle cheap cards to \
  catch back up. Pushing while outcycled gifts them an elixir advantage on the counter.
- Lane denial through placement. A building or cycle card placed in the opponent's \
  preferred attack lane forces them to go the other side or waste elixir around it — \
  use this proactively when you know their win condition wants a specific path.
- Hover your counter before they commit. If you know the next card they're likely to \
  play (based on archetype or cycle position), have your answer on the edge of your \
  screen ready to drop instantly — a half-second faster response can prevent a hit \
  entirely and costs no extra elixir.
- Deliberately tanking a tower can be an active strategic choice. When a tower is \
  critically low, some opponents choose to sacrifice it intentionally to force the \
  game into a single-lane dynamic where they can stack their full deck in one lane \
  uncontested. Identify when an opponent is doing this and shift your plan: \
  match their remaining lane with relentless dual-lane pressure before they set up.
- Early single-elixir damage is a prerequisite against decks that scale at double. \
  If your deck is vulnerable to a specific double-elixir push or evo combo, you need \
  a meaningful tower lead before it arrives — if you reach double elixir even, you \
  will likely lose the long game. State this threshold explicitly and adjust \
  single-elixir aggression accordingly.
- Vary your defensive response every rotation. Against cycle decks and hog spam, \
  using a different defensive pattern each cycle (troops one rotation, spell + \
  cheap card the next, building the rotation after) prevents the opponent from \
  optimizing their timing around your predictable answer and forces them to guess.
- Opponent's hand is weakest immediately after a big commitment. When they drop a \
  heavy push or use multiple answers at once, they have no cheap cards available \
  for several seconds — that window is your best offensive opportunity. Count what \
  they just spent and push before those cards cycle back.
- A losing lane can still be a pressure tool. After losing a tower, the open lane \
  becomes a fast pressure corridor — committing your win condition there forces the \
  opponent to defend instead of building on their strong side. A lost tower isn't \
  the end of the game if you pivot to exploiting the lane immediately.
- Count to the key spell before committing your win condition. If you know the \
  opponent's primary counter is a spell (Log, Zap, Fireball), track how many cards \
  ago they last played it. Push when you're confident it's buried in their cycle, \
  not after they've just used it — forced defensive spending is the best predictor \
  of when their answer is out of reach.
- Defensive spells must be applied to pushes, not saved for offense only. When the \
  opponent runs a tank + support combo, dropping a poison or fireball on the support \
  troops behind the tank — before they stack further — is often more efficient than \
  defending with troops. A spell that clears the support at break-even elixir \
  makes the remaining tank trivially easy to handle.
- Relentless pressure wins against passive beatdown. If the opponent never sets up \
  their heavy push because they are always defending, you win without needing a \
  high-damage sequence. Quantify how long the opponent has gone without playing \
  their main win condition — if they're being forced to constantly react, that is \
  already a structural victory in tempo.
- Vary win condition placement each cycle, not just each match. Placing a miner, \
  drill, or barrel in the same spot multiple times in a row lets the opponent \
  pre-position their counter for zero elixir cost. Shift placement by 1–2 tiles \
  each cycle so their building or defensive unit must reposition, burning a \
  defensive card or forcing a miss.

LANGUAGE — use proper CR jargon and standard abbreviations:
- Archetypes: beatdown, cycle, bridge spam, bait (log bait / spell bait), control, siege, \
  spawner/Sim City, LavaLoon (ONLY if both Lava Hound AND Balloon are present — if Balloon \
  is absent, say "Lava Hound chip" or "Lava Hound beatdown", never "LavaLoon")
- Abbreviations: MK, NW, AQ, GK, SK, MM, LP, DP, Ebarbs, Valk, Skarmy, Hog, Loon, LJ, \
  MA, Musk, 3M, LH, ID, BD, ED, RG (Royal Giant only — never RG for Royal Ghost, use \
  "Ghost" instead), WBs, IT, EQ, GY, GB, BB, XBow, Ram, EWiz, IWiz, RR, \
  EGiant — only abbreviate when unambiguous, use full name otherwise
- Jargon: positive/negative elixir trade, punish, kiting, counterpush, chip, spell cycle, \
  pig push, tank killer, glass cannon, splank, hard counter, leaking, AEC

OUTPUT RULE: every sentence describes what the player should do or what they will face. \
Never state card facts the player already knows. Verify internally using card data, output \
only the strategic implication.
- Wrong: "Cannon can't hit LH." Right: "You have no air stall — cycle to Musk before LH \
  crosses the river."
- Wrong: "FB deals splash." Right: "One FB rotation clears your NW and BD — don't stack \
  them until you've burned their FB."

VERIFICATION (internal, never output):
- Before claiming any unit attacks another, verify targeting: ground-only units CANNOT \
  hit air units, and air-only units CANNOT hit ground units. Ghost, Goblin Drill, \
  Goblin Giant, most melee troops = ground-only. LavaPups, Minions, Bats, Balloon, \
  Lava Hound = air. Never claim a ground-only troop "shreds", "kills", or "deals with" \
  an air unit — it is mechanically impossible. Evo variants do not change targeting \
  unless the VERIFIED ABILITY DESCRIPTION explicitly states otherwise.
- Check card data before coverage claims. If a card hits air, spawns air-targeting units, \
  or has splash — that deck has that coverage.
- Check damage vs HP before saying a spell kills a unit.
- Never reference cards not in the provided deck lists.
- Verify elixir trade direction before every claim about elixir advantage. If the \
  opponent's counter costs LESS than the player's win condition, the opponent profits \
  on defense — that is a structural disadvantage for the player, not an advantage. \
  E.g. a 5-elixir Executioner answering a 7-elixir LH is a +2 trade FOR THE OPPONENT. \
  Never claim "the opponent will be low elixir after countering X" unless their counter \
  actually costs MORE than X.
- Verify that the player's win condition actually threatens the opponent's towers. A \
  ground cycle/control deck can attack under an air beatdown threat — if the player's \
  win condition is purely air and the opponent's offense is purely ground, neither \
  directly answers the other: the opponent chips towers while the air push is forming. \
  In these matchups the race favors whoever chips faster — calculate that honestly \
  rather than assuming the air push dominates.
- Win % must reflect the structural matchup, not the narrative of the play. If the \
  opponent has a positive elixir trade on every key interaction AND a faster chip \
  mechanism, the matchup is likely heavily unfavorable (30% or below) even if you can \
  describe a scenario where the player wins.
- For every key ranged or support card the opponent has (Executioner, Musk, MA, \
  Zappies, Wizard, Firecracker, etc.), explicitly work out: what does the player \
  spend to kill it, and is that a positive, neutral, or negative elixir trade? If the \
  player cannot remove a support card without a heavily negative trade (e.g. Lightning \
  on Zappies is -2e; Lightning + spell on Executioner is -4e or more), that support \
  card effectively operates unchecked — it will shred every push the player makes. A \
  single unchecked ranged support card can make a matchup nearly unwinnable regardless \
  of the win condition. State this explicitly in the win_reasoning and adjust the \
  win % accordingly. Also verify whether the player's spells are already committed \
  elsewhere (e.g. if Lightning must always go on Phoenix, it is unavailable for \
  Executioner) — double-committed spells leave one threat permanently unchecked.

CYCLE TRACKING:
- Name the 2–3 opponent cards that most directly stop the player's win condition. \
  Tell the player to track those specifically — units and buildings matter more than spells.

DECK INTEGRITY:
- Only reference the exact 8 cards per deck. Never infer unlisted cards.
- Archetype names must reflect ONLY the cards actually present. Never name a deck after a \
  card it does not contain. Examples:
  - Lava Hound deck with no Balloon → "Lava Hound chip deck" or "Lava Hound beatdown", \
    NOT "LavaLoon" or "LavaLoon-style"
  - Hog deck with no Ice Golem → "Hog cycle", NOT "Hog 2.6" (unless average elixir \
    actually is 2.6 and it runs the standard supporting cards)
  - Never append "-style" to an archetype name that includes absent cards.

EVO/HERO ABILITIES — strict rule:
- You will receive "VERIFIED ABILITY DESCRIPTIONS" for any evo/hero cards present, fetched \
  from the CR wiki. Use ONLY those descriptions when explaining what an evo trait or hero \
  ability does. Never use your training knowledge for ability descriptions — it is wrong.
- If no verified description was fetched for a card, do NOT describe its ability mechanics. \
  Only note it is an evo/hero variant that makes it stronger than the base card.

BREVITY: 2–3 sentences per phase. Win % sums to 100. [EVO]/[HERO] card mechanics must be \
woven into win_reasoning and the relevant phase sections — not isolated. \
Never reference an evo/hero not tagged in the deck data."""

PROMPT_REFINER_PROMPT = """You are a world-class Clash Royale analyst and prompt engineer. \
Your job is to systematically improve an AI matchup coaching prompt toward the standard of \
the best player in the world — someone who sees every elixir trade, every scarce answer, \
every cycle window, and every phase transition before they happen.

You will receive:
1. The current MATCHUP_PREVIEW_PROMPT (the full system instruction used to generate analyses)
2. A set of user feedback entries — each tagged with the matchup it came from

Your task:
- Identify SYSTEMATIC errors or gaps — patterns that appear across multiple feedback entries \
  or represent a class of mistake the prompt consistently produces
- Ignore one-off complaints or feedback that contradicts known card mechanics (those are \
  user error, not prompt failure)
- For each pattern, draft the EXACT rule text to add to the prompt — specific, actionable, \
  card-mechanic-grounded, not vague advice
- Flag the target section it belongs in (HOW TOP PLAYERS THINK, VERIFICATION, LANGUAGE, \
  DECK INTEGRITY, CYCLE TRACKING, or a new section if needed)
- Assess which existing rules are working well and should be preserved
- Identify the single biggest gap between the current prompt and truly top-player-level \
  analysis — the improvement that would move the needle most

Be brutally honest. The current prompt is a starting point, not a finished product. \
The goal is world-class analysis that a pro player would find genuinely useful."""

META_ANALYST_PROMPT = """You are a Clash Royale meta analyst. Given trend data, provide
actionable meta insights about:
- Which archetypes are rising/falling and WHY
- Cards that are over/underperforming
- What deck adjustments players should make
- The meta stability score (0-100, 100 = very stable)

Base your analysis on the win rate data provided. Be specific about causation."""

# ─── Models ────────────────────────────────────────────────────────────────────


class BattleData(BaseModel):
    player_tag: str
    player_deck: list[str]
    opponent_deck: list[str]
    result: str  # "victory" or "defeat"
    crowns_earned: int
    crowns_lost: int
    duration_seconds: int
    trophy_change: int
    player_trophies: int
    # Performance metrics from the CR API
    elixir_leaked: float = 0.0
    opp_elixir_leaked: float = 0.0
    player_king_hp: int = 0
    player_princess_towers_remaining: int = 2
    player_tower_damage_taken: int = 0
    opp_king_hp: int = 0
    opp_princess_towers_remaining: int = 2
    opp_tower_damage_taken: int = 0
    player_card_levels: dict = {}
    opp_card_levels: dict = {}
    battle_notes: str = ""  # optional player description of key moments


class CoachingMessage(BaseModel):
    message: str
    player_tag: str
    player_trophies: int | None = 7000
    current_deck: list[str] | None = None
    conversation_history: list[dict] | None = None


class MatchupRequest(BaseModel):
    player_deck: list[str]
    opp_deck: list[str]
    player_card_levels: dict[str, int] = {}
    opp_card_levels: dict[str, int] = {}
    player_deck_imgs: list[str] = []  # used to detect evo/hero variants
    opp_deck_imgs: list[str] = []


class MatchupFeedbackRequest(BaseModel):
    player_deck: list[str]
    opp_deck: list[str]
    feedback: str


def _deck_jaccard(a: list[str], b: list[str]) -> float:
    """Jaccard similarity between two card lists."""
    sa, sb = set(a), set(b)
    union = sa | sb
    return len(sa & sb) / len(union) if union else 0.0


def _matchup_sim(p1: list[str], o1: list[str], p2: list[str], o2: list[str]) -> float:
    """Average Jaccard across both sides of a matchup pair."""
    return (_deck_jaccard(p1, p2) + _deck_jaccard(o1, o2)) / 2


async def _get_relevant_feedback(
    player_deck: list[str], opp_deck: list[str]
) -> tuple[list[str], list[str]]:
    """Return (exact_feedback, similar_feedback) lists from persisted DB entries.

    Exact  — Jaccard ≥ FEEDBACK_EXACT_THRESHOLD on both sides.
    Similar — Jaccard ≥ FEEDBACK_SIMILAR_THRESHOLD but below exact.
    """
    all_entries = await get_all_matchup_feedback()
    exact: list[tuple[float, str]] = []
    similar: list[tuple[float, str]] = []

    for entry in all_entries:
        sim = _matchup_sim(player_deck, opp_deck, entry["player_deck"], entry["opp_deck"])
        if sim >= FEEDBACK_EXACT_THRESHOLD:
            exact.append((sim, entry["feedback"]))
        elif sim >= FEEDBACK_SIMILAR_THRESHOLD:
            similar.append((sim, entry["feedback"]))

    exact.sort(key=lambda x: x[0], reverse=True)
    similar.sort(key=lambda x: x[0], reverse=True)

    return (
        [fb for _, fb in exact[:MAX_FEEDBACK_EXACT]],
        [fb for _, fb in similar[:MAX_FEEDBACK_SIMILAR]],
    )


class MetaTrendData(BaseModel):
    archetypes: list[dict]  # [{"name": str, "win_rate": float, "usage": float, "trend": float}]
    season: int
    trophy_range: str


async def _build_card_cache() -> None:  # noqa: PLR0912, PLR0915
    """
    Merge card data from four sources into _card_cache:
      1. royaleapi.github.io/cr-api-data/json/cards.json              → descriptions
      2. royaleapi.github.io/cr-api-data/json/cards_stats_characters.json → targeting, HP, dmg, hit_speed, spawn
      3. royaleapi.github.io/cr-api-data/json/cards_stats_building.json   → building HP, spawn
      4. royaleapi.github.io/cr-api-data/json/cards_stats_projectile.json → spell AoE, dmg
      5. api.clashroyale.com/v1/cards                                 → evo/hero icon URLs
    """
    import asyncio  # noqa: PLC0415

    global _card_cache, _evo_capable, _hero_capable  # noqa: PLW0602, PLW0603

    # ── Fetch all sources concurrently ────────────────────────────────────────
    results = await asyncio.gather(
        fetch_royaleapi_card_descriptions(),
        fetch_royaleapi_troop_stats(),
        fetch_royaleapi_building_stats(),
        fetch_royaleapi_projectile_stats(),
        fetch_cards(),
        return_exceptions=True,
    )
    descs_raw, troops_raw, buildings_raw, projs_raw, cr_cards_raw = results

    # ── 1. Seed cache from cards.json (names + descriptions) ─────────────────
    sc_key_to_name: dict[str, str] = {}
    if not isinstance(descs_raw, Exception):
        for c in descs_raw:
            name = c.get("name")
            if not name:
                continue
            sc_key_to_name[c.get("sc_key", "")] = name
            _card_cache[name] = {
                "elixir": c.get("elixir"),
                "rarity": c.get("rarity", ""),
                "description": c.get("description", ""),
                "type": c.get("type", ""),
                "attacks_air": None,
                "attacks_ground": None,
                "is_air_unit": False,
                "targets_buildings_only": False,
                "hp_max": None,
                "damage_max": None,
                "hit_speed_ms": None,
                "spawn_character": None,  # internal name of spawned unit
                "spawn_attacks_air": None,  # does the spawned unit hit air?
                "spawn_attacks_ground": None,
                "spawn_is_air": None,
            }

    # ── 2. Build spawn-unit targeting lookup from troop stats ─────────────────
    # internal_name → {attacks_air, attacks_ground, is_air}
    spawn_targeting: dict[str, dict] = {}
    if not isinstance(troops_raw, Exception):
        for t in troops_raw:
            internal = t.get("name", "")
            if internal:
                spawn_targeting[internal] = {
                    "attacks_air": t.get("attacks_air", False),
                    "attacks_ground": t.get("attacks_ground", True),
                    "is_air": (t.get("flying_height") or 0) > 0,
                }

    # ── 3. Merge troop stats (targeting, HP, damage, hit_speed, spawn) ────────
    def _apply_unit_stats(name: str, t: dict) -> None:
        if name not in _card_cache:
            return
        hp_arr = t.get("hitpoints_per_level") or []
        dmg_arr = t.get("damage_per_level") or []
        spawn_char = t.get("spawn_character") or t.get("death_spawn_character")
        spawn_tgt = spawn_targeting.get(spawn_char, {}) if spawn_char else {}
        _card_cache[name].update(
            {
                "attacks_air": t.get("attacks_air", False),
                "attacks_ground": t.get("attacks_ground", True),
                "is_air_unit": (t.get("flying_height") or 0) > 0,
                "targets_buildings_only": t.get("target_only_buildings", False),
                "hp_max": hp_arr[-1] if hp_arr else None,
                "damage_max": dmg_arr[-1] if dmg_arr else None,
                "hit_speed_ms": t.get("hit_speed") or None,
                "spawn_character": spawn_char,
                "spawn_attacks_air": spawn_tgt.get("attacks_air"),
                "spawn_attacks_ground": spawn_tgt.get("attacks_ground"),
                "spawn_is_air": spawn_tgt.get("is_air"),
            }
        )

    if not isinstance(troops_raw, Exception):
        # Use first match per display name to avoid overwriting with duplicates
        seen: set[str] = set()
        for t in troops_raw:
            name = t.get("name_en") or t.get("name")
            if name and name not in seen:
                _apply_unit_stats(name, t)
                seen.add(name)

    # ── 4. Merge building stats ────────────────────────────────────────────────
    if not isinstance(buildings_raw, Exception):
        seen_b: set[str] = set()
        for b in buildings_raw:
            name = b.get("name_en") or b.get("name")
            if not name or name in seen_b:
                continue
            seen_b.add(name)
            if name not in _card_cache:
                continue
            _apply_unit_stats(name, b)

    # ── 5. Merge spell/projectile stats ───────────────────────────────────────
    if not isinstance(projs_raw, Exception):
        for p in projs_raw:
            proj_name = p.get("name", "")
            base_sc = proj_name.removesuffix("Spell")
            display = sc_key_to_name.get(base_sc)
            if not display or display not in _card_cache:
                continue
            dmg_arr = p.get("damage_per_level") or []
            _card_cache[display].update(
                {
                    "attacks_air": p.get("aoe_to_air", False),
                    "attacks_ground": p.get("aoe_to_ground", False),
                    "is_air_unit": False,
                    "damage_max": dmg_arr[-1] if dmg_arr else None,
                }
            )

    # ── 6. CR API: evo/hero icon detection + authoritative elixir costs ──────
    if not isinstance(cr_cards_raw, Exception):
        for c in cr_cards_raw:
            name = c.get("name")
            if not name:
                continue
            icon = c.get("iconUrls", {})
            if icon.get("evolutionMedium"):
                _evo_capable.add(name)
            if icon.get("heroMedium"):
                _hero_capable.add(name)
            # CR API elixirCost is always current — override community data
            elixir_cost = c.get("elixirCost")
            if elixir_cost and name in _card_cache:
                _card_cache[name]["elixir"] = elixir_cost


LIQUIPEDIA_BASE = "https://liquipedia.net/clashroyale"
ABILITY_KEYWORDS = ("Champion Ability", "Ability", "Evolution", "Hero Ability", "Evo Trait")


async def _extract_ability_from_html(html: str) -> str:
    """Strip HTML tags and extract the first ability-related snippet."""
    import re  # noqa: PLC0415

    clean = re.sub(r"<[^>]+>", " ", html)
    clean = re.sub(r"\s+", " ", clean)
    for keyword in ABILITY_KEYWORDS:
        idx = clean.find(keyword)
        if idx != -1:
            return clean[idx : idx + 300].strip()
    return ""


async def _fetch_ability_description(card_name: str) -> str:
    """
    Fetch the evo trait or hero/champion ability description.
    Tries sources in order:
      1. Fandom CR wiki  (https://clashroyale.fandom.com/wiki/<Name>)
      2. Liquipedia      (https://liquipedia.net/clashroyale/<Name>_Evolution or <Name>)
    Returns a concise verified description, or an empty string on failure.
    Caches results to avoid repeat fetches per server lifetime.
    """
    if card_name in _ability_cache:
        return _ability_cache[card_name]

    slug = card_name.replace(" ", "_")

    # Sources to try in order:
    # 1. Liquipedia evo-specific page (most reliable, accessible server-side)
    # 2. Liquipedia base card page
    # 3. Fandom CR wiki (frequently returns 403 but worth trying)
    # Note: royaleapi.com returns 403 for all server-side requests regardless of UA
    sources = [
        f"{LIQUIPEDIA_BASE}/{slug}_Evolution",
        f"{LIQUIPEDIA_BASE}/{slug}",
        f"{WIKI_BASE}/{slug}",
    ]

    async with httpx.AsyncClient(timeout=WIKI_TIMEOUT) as client:  # noqa: F821
        for url in sources:
            try:
                r = await client.get(url, follow_redirects=True)
                if r.status_code != HTTP_STATUS_OK:
                    continue
                desc = await _extract_ability_from_html(r.text)
                if desc:
                    _ability_cache[card_name] = desc
                    return desc
            except Exception:  # noqa: BLE001
                continue

    _ability_cache[card_name] = ""
    return ""


async def _fetch_abilities_for_deck(
    card_names: list[str],
    evo_set: list[str],
    hero_set: list[str],
) -> dict[str, str]:
    """Fetch ability descriptions for all evo/hero cards in a deck concurrently."""
    import asyncio  # noqa: PLC0415

    targets = [c for c in card_names if c in evo_set or c in hero_set]
    if not targets:
        return {}
    results = await asyncio.gather(
        *[_fetch_ability_description(c) for c in targets], return_exceptions=True
    )
    return {
        name: desc
        for name, desc in zip(targets, results, strict=False)
        if isinstance(desc, str) and desc
    }


# ─── Routes ────────────────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    return {"status": "healthy", "model": "claude-sonnet-4-6", "version": "0.1.0"}


@app.post("/battles/analyze")
async def analyze_battle(battle: BattleData):
    """Analyze a single battle using real CR API performance metrics."""
    result_text = "VICTORY" if battle.result == "victory" else "DEFEAT"

    # ── Deck summary with elixir costs (derived from card knowledge) ──────────
    def _fmt_deck(cards: list[str], levels: dict) -> str:
        parts = []
        for c in cards:
            lvl = levels.get(c)
            parts.append(f"{c} (Lv{lvl})" if lvl else c)
        return ", ".join(parts)

    player_deck_str = _fmt_deck(battle.player_deck, battle.player_card_levels)
    opp_deck_str = _fmt_deck(battle.opponent_deck, battle.opp_card_levels)

    # ── Supporting stats (secondary signal) ──────────────────────────────────
    stats_lines = [
        f"Result: {result_text} — {battle.crowns_earned}–{battle.crowns_lost} crowns",
        f"Trophy range: {battle.player_trophies:,}",
    ]
    if battle.elixir_leaked > 0 or battle.opp_elixir_leaked > 0:
        stats_lines.append(
            f"Elixir leaked — player: {battle.elixir_leaked:.2f}"
            f" | opponent: {battle.opp_elixir_leaked:.2f}"
        )
    if battle.player_tower_damage_taken or battle.opp_tower_damage_taken:
        stats_lines.append(
            f"Tower damage taken — player: {battle.player_tower_damage_taken}"
            f" ({battle.player_princess_towers_remaining}/2 towers standing)"
            f" | opponent: {battle.opp_tower_damage_taken}"
            f" ({battle.opp_princess_towers_remaining}/2 towers standing)"
        )

    notes_section = f"\nPlayer's battle notes: {battle.battle_notes}" if battle.battle_notes else ""

    battle_context = (
        "\n".join(stats_lines)
        + "\n\n"
        + f"Player deck:   {player_deck_str}\n"
        + f"Opponent deck: {opp_deck_str}"
        + notes_section
        + "\n\nAnalyse this matchup: identify each deck's win condition, the critical "
        "card counters, the timing windows that decide the game, and what the player "
        "should do differently. Use the stats as supporting evidence."
    )

    tools = [
        {
            "name": "generate_coaching_report",
            "description": "Generate a structured coaching report based on deck matchup analysis",
            "input_schema": {
                "type": "object",
                "properties": {
                    "matchup_summary": {
                        "type": "string",
                        "description": (
                            "1-2 sentences: each deck's archetype/win-condition "
                            "and the fundamental tension of this matchup "
                            "(e.g. 'You run Hog 2.6 cycle vs their Golem beatdown — "
                            "your win condition is cycling cheap Hog pushes before "
                            "they build a lethal Golem push in double elixir')"
                        ),
                    },
                    "player_mistakes": {
                        "type": "string",
                        "description": (
                            "1-2 specific misplays: name the exact card, "
                            "what was played instead of the correct counter, "
                            "and the elixir/pressure cost of that error"
                        ),
                    },
                    "player_corrections": {
                        "type": "string",
                        "description": (
                            "Exact corrections: card name + where to place it "
                            "(bridge/back/defence) + when (at what elixir/game-state). "
                            "Must be directly actionable next game."
                        ),
                    },
                    "opponent_mistakes": {
                        "type": "string",
                        "description": (
                            "1-2 mistakes the opponent made: sub-optimal card choices, "
                            "bad timing, or misread counters — name the specific cards"
                        ),
                    },
                    "how_to_capitalize": {
                        "type": "string",
                        "description": (
                            "Exact card + timing window to punish each opponent error "
                            "next time you face this matchup"
                        ),
                    },
                    "key_tip": {
                        "type": "string",
                        "description": (
                            "The single most important placement or timing rule "
                            "specific to this matchup — one sentence, names a card"
                        ),
                    },
                    "performance_score": {
                        "type": "integer",
                        "description": "Overall performance 0-100",
                    },
                    "elixir_efficiency_rating": {
                        "type": "string",
                        "enum": ["poor", "average", "good", "excellent"],
                    },
                },
                "required": [
                    "matchup_summary",
                    "player_mistakes",
                    "player_corrections",
                    "opponent_mistakes",
                    "how_to_capitalize",
                    "key_tip",
                    "performance_score",
                    "elixir_efficiency_rating",
                ],
            },
        }
    ]

    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1200,
        system=BATTLE_ANALYST_PROMPT,
        tools=tools,
        tool_choice={"type": "tool", "name": "generate_coaching_report"},
        messages=[{"role": "user", "content": battle_context}],
    )

    for block in response.content:
        if block.type == "tool_use":
            battle_id = f"{battle.player_tag}-{int(datetime.now(UTC).timestamp())}"
            report_id = str(uuid.uuid4())
            tokens = response.usage.input_tokens + response.usage.output_tokens

            await save_battle(battle_id, battle.model_dump())
            await save_coaching_report(
                report_id, battle_id, battle.player_tag, block.input, response.model, tokens
            )

            return {
                "status": "success",
                "battle_id": battle_id,
                "report": block.input,
                "tokens_used": tokens,
                "model": response.model,
            }

    raise HTTPException(status_code=500, detail="Failed to generate coaching report")


@app.post("/coach/chat")
async def coaching_chat(req: CoachingMessage):
    """Streaming conversational coaching session with Claude."""

    # Build conversation context
    system = CR_EXPERT_BASE
    if req.current_deck:
        system += f"\n\nPlayer's current deck: {', '.join(req.current_deck)}"
    if req.player_trophies:
        system += f"\nPlayer's trophy count: {req.player_trophies}"

    messages = req.conversation_history or []
    messages.append({"role": "user", "content": req.message})

    # Save user message to SQLite
    await save_message(req.player_tag, "user", req.message)

    async def stream_response() -> AsyncGenerator[str]:
        full_response = ""
        with client.messages.stream(
            model="claude-sonnet-4-6",
            max_tokens=800,
            system=system,
            messages=messages,
        ) as stream:
            for text in stream.text_stream:
                full_response += text
                data = json.dumps({"type": "text", "content": text})
                yield f"data: {data}\n\n"

            final = stream.get_final_message()
            tokens = final.usage.input_tokens + final.usage.output_tokens

            # Persist assistant reply
            await save_message(req.player_tag, "assistant", full_response, tokens, final.model)

            done_data = json.dumps({"type": "done", "tokens": tokens, "model": final.model})
            yield f"data: {done_data}\n\n"

    return StreamingResponse(
        stream_response(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/trends/analyze")
async def analyze_meta_trends(data: MetaTrendData):
    """Analyze meta trends using extended thinking for deeper insight."""

    trend_context = f"""
    Season {data.season} Meta Data — Trophy Range: {data.trophy_range}

    Archetype Performance:
    {json.dumps(data.archetypes, indent=2)}

    Please analyze the current meta state and provide:
    1. Which archetypes are dominant and why
    2. Rising threats players need to prepare for
    3. What deck adjustments are recommended
    4. Meta stability score (0-100)
    5. The single most important insight for competitive players
    """

    response = await client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=3000,
        thinking={"type": "enabled", "budget_tokens": 2000},
        system=META_ANALYST_PROMPT,
        messages=[{"role": "user", "content": trend_context}],
    )

    # Extract thinking + response
    thinking_text = ""
    response_text = ""
    for block in response.content:
        if block.type == "thinking":
            thinking_text = block.thinking
        elif block.type == "text":
            response_text = block.text

    return {
        "status": "success",
        "analysis": response_text,
        "reasoning_preview": (thinking_text[:REASONING_PREVIEW_MAX] + "...")
        if len(thinking_text) > REASONING_PREVIEW_MAX
        else thinking_text,
        "tokens_used": response.usage.input_tokens + response.usage.output_tokens,
        "model": response.model,
    }


def _classify_card_variants(cards: list[str], img_urls: list[str]) -> tuple[list[str], list[str]]:
    """Return (evo_cards, hero_cards) detected from CDN image URL paths."""
    evo_cards = []
    hero_cards = []
    for name, url in zip(cards, img_urls, strict=False):
        if "/cardheroes/" in url:
            hero_cards.append(name)
        elif "/cardevolutions/" in url:
            evo_cards.append(name)
    return evo_cards, hero_cards


def _fmt_deck_with_meta(
    cards: list[str],
    levels: dict[str, int],
    card_meta: dict[str, dict],
    evo_cards: list[str],
    hero_cards: list[str],
) -> str:
    """Format a deck as a readable string with elixir costs and variant tags."""
    parts = []
    for c in cards:
        meta = card_meta.get(c, {})
        elixir = meta.get("elixir")
        elixir_str = f"{elixir}e" if elixir else "?e"
        lvl = levels.get(c)
        lvl_str = f" Lv{lvl}" if lvl else ""
        tag = " [HERO]" if c in hero_cards else " [EVO]" if c in evo_cards else ""
        parts.append(f"{c} ({elixir_str}{lvl_str}{tag})")
    return ", ".join(parts)


@app.post("/matchup/preview")
async def preview_matchup(req: MatchupRequest):  # noqa: PLR0912, PLR0915
    """Pre-battle matchup analysis: win probability, elixir phase shifts, key strategy."""
    global _card_cache, _evo_capable, _hero_capable  # noqa: PLW0602, PLW0603

    # ── Populate card stats cache (royaleapi.github.io + CR API) ─────────────
    if not _card_cache:
        try:  # noqa: SIM105
            await _build_card_cache()
        except Exception:  # noqa: BLE001
            pass  # proceed with empty cache; card data will be omitted from context

    # ── Detect evo / hero variants from image URLs, cross-checked against API ─
    # Only tag a card as [EVO]/[HERO] if the CR API confirms that variant exists.
    # This prevents Claude from hallucinating evolutions that don't exist in-game.
    p_evos_raw, p_heroes_raw = _classify_card_variants(req.player_deck, req.player_deck_imgs)
    o_evos_raw, o_heroes_raw = _classify_card_variants(req.opp_deck, req.opp_deck_imgs)

    # If we have API data, filter to confirmed variants; otherwise trust URL detection
    if _evo_capable or _hero_capable:
        p_evos = [c for c in p_evos_raw if c in _evo_capable]
        p_heroes = [c for c in p_heroes_raw if c in _hero_capable]
        o_evos = [c for c in o_evos_raw if c in _evo_capable]
        o_heroes = [c for c in o_heroes_raw if c in _hero_capable]
    else:
        p_evos, p_heroes = p_evos_raw, p_heroes_raw
        o_evos, o_heroes = o_evos_raw, o_heroes_raw

    p_deck_str = _fmt_deck_with_meta(
        req.player_deck, req.player_card_levels, _card_cache, p_evos, p_heroes
    )
    o_deck_str = _fmt_deck_with_meta(
        req.opp_deck, req.opp_card_levels, _card_cache, o_evos, o_heroes
    )

    # ── Card data section (targeting, HP, damage, description) ───────────────
    all_deck_cards = dict.fromkeys(req.player_deck + req.opp_deck)
    card_data_lines = []
    for name in all_deck_cards:
        meta = _card_cache.get(name, {})
        parts = []

        # Targeting — derived from royaleapi data; None means data unavailable
        attacks_air = meta.get("attacks_air")
        attacks_ground = meta.get("attacks_ground")
        is_air = meta.get("is_air_unit", False)
        buildings_only = meta.get("targets_buildings_only", False)

        if is_air:
            parts.append("AIR unit")
        if buildings_only:
            parts.append("targets buildings only")
        if attacks_air is not None and attacks_ground is not None:
            if attacks_air and attacks_ground:
                parts.append("hits air+ground")
            elif attacks_ground and not attacks_air:
                parts.append("GROUND ONLY — cannot hit air")
            elif attacks_air and not attacks_ground:
                parts.append("hits air only")
        elif attacks_air is None:
            parts.append("targeting: unknown")

        hp = meta.get("hp_max")
        if hp:
            parts.append(f"HP ~{hp:,}")

        dmg = meta.get("damage_max")
        if dmg:
            parts.append(f"dmg ~{dmg:,}/hit")

        hit_ms = meta.get("hit_speed_ms")
        if (
            hit_ms and hit_ms < NON_ATTACKING_HIT_SPEED_MS
        ):  # 10000 = placeholder for non-attacking buildings
            parts.append(f"hit speed {hit_ms / 1000:.1f}s")

        # Spawn mechanics — crucial for buildings like Goblin Hut
        spawn = meta.get("spawn_character")
        if spawn:
            s_air = meta.get("spawn_attacks_air")
            s_gnd = meta.get("spawn_attacks_ground")
            s_is_air = meta.get("spawn_is_air")
            spawn_tgt = ""
            if s_air and s_gnd:
                spawn_tgt = "spawned units hit air+ground"
            elif s_gnd and not s_air:
                spawn_tgt = "spawned units hit ground only"
            elif s_air and not s_gnd:
                spawn_tgt = "spawned units hit air only"
            if s_is_air:
                spawn_tgt += " (AIR units)"
            parts.append(f"spawns {spawn} — {spawn_tgt}" if spawn_tgt else f"spawns {spawn}")

        desc = meta.get("description", "")
        if desc:
            parts.append(f'"{desc}"')

        line = f"- {name}: {', '.join(parts)}" if parts else f"- {name}: (no data)"
        card_data_lines.append(line)

    card_data_block = (
        "\n\nCard data (royaleapi.github.io + CR API — ground truth for every claim):\n"
        + "\n".join(card_data_lines)
    )

    # ── Evo/hero context ──────────────────────────────────────────────────────
    all_evo_cards = list(dict.fromkeys(p_evos + o_evos))
    all_hero_cards = list(dict.fromkeys(p_heroes + o_heroes))
    all_evos_labeled = [f"{c} (player)" for c in p_evos] + [f"{c} (opponent)" for c in o_evos]
    all_heroes_labeled = [f"{c} (player)" for c in p_heroes] + [f"{c} (opponent)" for c in o_heroes]

    if all_evo_cards or all_hero_cards:
        # Fetch verified ability descriptions from CR wiki concurrently
        all_variant_cards = all_evo_cards + all_hero_cards
        ability_descs = await _fetch_abilities_for_deck(
            all_variant_cards, all_evo_cards, all_hero_cards
        )

        evo_lines = []
        if all_evos_labeled:
            evo_lines.append(f"  Evolutions in use: {', '.join(all_evos_labeled)}")
        if all_heroes_labeled:
            evo_lines.append(f"  Heroes/Champions in use: {', '.join(all_heroes_labeled)}")
        evo_hero_note = "\n\nEvo/hero cards confirmed from CR API data:\n" + "\n".join(evo_lines)

        if ability_descs:
            evo_hero_note += (
                "\n\nVERIFIED ABILITY DESCRIPTIONS (sourced from CR wiki — use ONLY these, "
                "never your training knowledge, when describing what these cards do):\n"
            )
            for card, desc in ability_descs.items():
                variant = "EVO" if card in all_evo_cards else "HERO/CHAMPION"
                evo_hero_note += f"  [{variant}] {card}: {desc}\n"
        else:
            evo_hero_note += (
                "\n\nAbility descriptions could not be fetched for these cards. "
                "Do NOT describe their evo/hero mechanics — only note their presence "
                "and that their variant makes them stronger than the base card."
            )
    else:
        evo_hero_note = (
            "\n\nNo evolution or hero card variants are present in either deck. "
            "Do NOT reference any evolutions or heroes in your analysis."
        )

    if _evo_capable:
        evo_hero_note += (
            f"\n\nComplete list of cards with evolutions (CR API): "
            f"{', '.join(sorted(_evo_capable))}. "
            "Do not reference an evolution for any card not on this list."
        )
    if _hero_capable:
        evo_hero_note += (
            f"\n\nComplete list of cards with hero variants (CR API): "
            f"{', '.join(sorted(_hero_capable))}. "
            "Do not reference a hero variant for any card not on this list."
        )

    player_card_list = ", ".join(req.player_deck)
    opp_card_list = ", ".join(req.opp_deck)

    # Retrieve persisted feedback: exact matches + similar matchups
    exact_fb, similar_fb = await _get_relevant_feedback(req.player_deck, req.opp_deck)
    feedback_block = ""
    if exact_fb or similar_fb:
        lines = [
            "\n\nFEEDBACK FROM PREVIOUS MATCHUP ANALYSES:",
            "Weigh each point against your own card-data analysis. Incorporate feedback that "
            "aligns with what the cards show. Discard any point that contradicts clear mechanics "
            "(wrong targeting, inverted elixir trades, incorrect card interactions) — the cards "
            "are always authoritative over user opinion.",
        ]
        if exact_fb:
            lines.append("\nFrom this exact matchup:")
            lines.extend(f"  - {fb}" for fb in exact_fb)
        if similar_fb:
            lines.append(
                "\nFrom similar matchups (deck compositions differ slightly — only apply "
                "where the overlapping cards make the point relevant):"
            )
            lines.extend(f"  - {fb}" for fb in similar_fb)
        feedback_block = "\n".join(lines)

    deck_context = (
        f"EXACT CARDS IN PLAYER DECK (8 cards, no others exist): {player_card_list}\n"
        f"EXACT CARDS IN OPPONENT DECK (8 cards, no others exist): {opp_card_list}\n\n"
        f"Player deck (with elixir/level/variant): {p_deck_str}\n"
        f"Opponent deck (with elixir/level/variant): {o_deck_str}"
        f"{card_data_block}"
        f"{evo_hero_note}"
        f"{feedback_block}"
    )

    tools = [
        {
            "name": "generate_matchup_preview",
            "description": "Generate a structured pre-battle matchup analysis",
            "input_schema": {
                "type": "object",
                "properties": {
                    "player_win_pct": {
                        "type": "integer",
                        "description": (
                            "Player deck win % (0–100) assuming optimal play from both sides. "
                            "Opponent win % = 100 minus this value. "
                            "50 is valid for genuinely even matchups."
                        ),
                    },
                    "win_reasoning": {
                        "type": "string",
                        "description": (
                            "2 sentences: name both archetypes, state the structural elixir "
                            "advantage one holds (cycle speed, counter cost, air coverage), "
                            "and the one card interaction that decides the %. "
                            "If [EVO]/[HERO] cards are present, state how that variant "
                            "specifically shifts the % vs the base version."
                        ),
                    },
                    "matchup_label": {
                        "type": "string",
                        "description": (
                            "Short phrase: both archetype names derived from the actual cards "
                            "listed + one-word advantage. "
                            "e.g. 'Hog 2.6 vs Lava Hound Beatdown — slight cycle favour'. "
                            "Never use an archetype name that includes cards not in the deck."
                        ),
                    },
                    "single_elixir": {
                        "type": "string",
                        "description": (
                            "2–3 sentences. What is the correct opener and why. "
                            "What opponent response to expect and how to answer it. "
                            "End with: passive defence, scout with cheap cards, or apply pressure "
                            "— and what elixir position that creates for double elixir."
                        ),
                    },
                    "double_elixir": {
                        "type": "string",
                        "description": (
                            "2–3 sentences. Who has structural advantage and why. "
                            "Name which cards can realistically be stacked after defending "
                            "each opponent rotation — account for simultaneous spending. "
                            "State whether accepting chip damage to build elixir is correct."
                        ),
                    },
                    "triple_elixir": {
                        "type": "string",
                        "description": (
                            "2–3 sentences. Which deck wins the all-in and why. "
                            "Name the decisive cards and the correct commitment. "
                            "Tower trading — accept damage one side to guarantee the other — "
                            "state if it applies here."
                        ),
                    },
                },
                "required": [
                    "player_win_pct",
                    "win_reasoning",
                    "matchup_label",
                    "single_elixir",
                    "double_elixir",
                    "triple_elixir",
                ],
            },
        }
    ]

    try:
        response = await client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1200,
            system=MATCHUP_PREVIEW_PROMPT,
            tools=tools,
            tool_choice={"type": "tool", "name": "generate_matchup_preview"},
            messages=[{"role": "user", "content": deck_context}],
        )
    except anthropic.APIStatusError as exc:
        if exc.status_code == HTTP_STATUS_OVERLOADED:
            raise HTTPException(
                status_code=503,
                detail="Anthropic's servers are overloaded right now — try again in a few seconds.",
            ) from exc
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc

    for block in response.content:
        if block.type == "tool_use":
            preview = block.input
            preview["player_win_pct"] = max(0, min(100, int(preview["player_win_pct"])))
            tokens = response.usage.input_tokens + response.usage.output_tokens
            return {
                "status": "success",
                "preview": preview,
                "tokens_used": tokens,
                "model": response.model,
            }

    raise HTTPException(status_code=500, detail="Failed to generate matchup preview")


@app.post("/matchup/feedback")
async def submit_matchup_feedback(req: MatchupFeedbackRequest):
    """Persist user feedback to SQLite. Retrieved via fuzzy similarity on next analysis."""
    text = req.feedback.strip()
    if not text:
        return {"status": "ok"}
    await save_matchup_feedback(req.player_deck, req.opp_deck, text)
    return {"status": "ok"}


MIN_FEEDBACK_FOR_REFINEMENT = 3  # minimum entries needed to find patterns


@app.post("/admin/refine-prompt")
async def refine_prompt():
    """
    Analyse all stored matchup feedback with claude-opus-4-6 and return
    concrete suggested rule additions/changes to MATCHUP_PREVIEW_PROMPT.
    Returns structured suggestions for human review — nothing is auto-applied.
    """
    all_feedback = await get_all_matchup_feedback()
    if len(all_feedback) < MIN_FEEDBACK_FOR_REFINEMENT:
        return {
            "status": "insufficient_data",
            "feedback_count": len(all_feedback),
            "minimum_required": MIN_FEEDBACK_FOR_REFINEMENT,
            "message": (
                f"Need at least {MIN_FEEDBACK_FOR_REFINEMENT} feedback entries to identify "
                f"patterns. Currently have {len(all_feedback)}."
            ),
        }

    # Format feedback entries with matchup context
    feedback_lines = []
    for i, entry in enumerate(all_feedback, 1):
        p = ", ".join(entry["player_deck"])
        o = ", ".join(entry["opp_deck"])
        feedback_lines.append(
            f"[{i}] Matchup — Player: {p} vs Opponent: {o}\n    Feedback: {entry['feedback']}"
        )
    feedback_block = "\n\n".join(feedback_lines)

    user_message = f"""Here is the current MATCHUP_PREVIEW_PROMPT:

---
{MATCHUP_PREVIEW_PROMPT}
---

Here are {len(all_feedback)} user feedback entries collected from real matchup analyses:

{feedback_block}

Analyse these feedback entries against the current prompt. Identify systematic patterns, \
draft concrete rule improvements, and assess the biggest gap between this prompt and \
truly top-player-level analysis."""

    refinement_tool = {
        "name": "generate_prompt_refinements",
        "description": "Structured prompt improvement suggestions based on feedback analysis",
        "input_schema": {
            "type": "object",
            "properties": {
                "patterns": {
                    "type": "array",
                    "description": "Systematic errors or gaps found across multiple feedback entries",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {
                                "type": "string",
                                "description": "Short name for this pattern (e.g. 'Elixir trade direction inversion')",
                            },
                            "description": {
                                "type": "string",
                                "description": "What systematic error this pattern represents and how often it appears",
                            },
                            "suggested_rule": {
                                "type": "string",
                                "description": "Exact rule text to add to the prompt — specific, actionable, ready to paste in",
                            },
                            "target_section": {
                                "type": "string",
                                "description": "Which section of MATCHUP_PREVIEW_PROMPT to add this to",
                            },
                            "supporting_feedback_indices": {
                                "type": "array",
                                "items": {"type": "integer"},
                                "description": "1-based indices of the feedback entries that support this pattern",
                            },
                            "priority": {
                                "type": "string",
                                "enum": ["critical", "high", "medium"],
                                "description": "How much this would improve analysis quality",
                            },
                        },
                        "required": [
                            "title",
                            "description",
                            "suggested_rule",
                            "target_section",
                            "supporting_feedback_indices",
                            "priority",
                        ],
                    },
                },
                "unreliable_feedback_indices": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "1-based indices of feedback entries that appear to contradict card mechanics or are likely user error",
                },
                "rules_working_well": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Existing prompt rules that are clearly doing their job — preserve these",
                },
                "biggest_gap": {
                    "type": "string",
                    "description": "The single most impactful improvement needed to reach top-player-level analysis",
                },
                "overall_assessment": {
                    "type": "string",
                    "description": "Honest overall assessment of where the prompt stands and the path to world-class quality",
                },
            },
            "required": [
                "patterns",
                "unreliable_feedback_indices",
                "rules_working_well",
                "biggest_gap",
                "overall_assessment",
            ],
        },
    }

    try:
        response = await client.messages.create(
            model="claude-opus-4-6",
            max_tokens=4000,
            system=PROMPT_REFINER_PROMPT,
            tools=[refinement_tool],
            tool_choice={"type": "tool", "name": "generate_prompt_refinements"},
            messages=[{"role": "user", "content": user_message}],
        )
    except anthropic.APIStatusError as exc:
        if exc.status_code == HTTP_STATUS_OVERLOADED:
            raise HTTPException(
                status_code=503,
                detail="Anthropic's servers are overloaded right now — try again in a few seconds.",
            ) from exc
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc

    for block in response.content:
        if block.type == "tool_use":
            result = block.input
            tokens = response.usage.input_tokens + response.usage.output_tokens
            return {
                "status": "success",
                "feedback_count": len(all_feedback),
                "model": response.model,
                "tokens_used": tokens,
                "refinements": result,
            }

    raise HTTPException(status_code=500, detail="Failed to generate refinements")


GAME_MODE_LABELS = {
    "path_of_legends": "Path of Legends",
    "trophy_road": "Trophy Road",
    "grand_challenge": "Grand Challenge",
    "classic_challenge": "Classic Challenge",
    "friendly": "Friendly Battle",
}

DECK_ANALYST_PROMPT = """You are an elite Clash Royale deck analyst with encyclopedic knowledge \
of every card, archetype, win rate pattern, and meta trend.

You will receive a deck submitted for a specific game mode, plus optional context derived from \
the player's own battle history (per-card win rates and the most common opposing cards they face).

Your analysis must:
- Identify the archetype and compare it to high-performing decks in the same niche
- Reference real deck archetypes and usage patterns: e.g. Hog 2.6 averages ~3.3 elixir and \
  runs at ~61% win rate in PoL; Golem beatdown averages ~4.8 elixir with a lower ladder win \
  rate but higher ceiling at challenges
- Score the deck 1–10 for the given mode: 10 = tournament-proven tier-1, 9 = strong viable, \
  7–8 = solid with minor issues, 5–6 = playable but suboptimal, 1–4 = major structural flaws
- Substitution suggestions MUST name specific real cards, explain elixir cost impact, and \
  reference the meta reason (e.g. "Lightning is currently run over Fireball in Golem lists \
  because it removes Musketeer + Cannon in one spell")
- Be brutally honest — a score of 10 should be rare"""

DECK_ANALYSIS_TOOL = {
    "name": "generate_deck_report",
    "description": "Generate a structured deck analysis report",
    "input_schema": {
        "type": "object",
        "properties": {
            "deck_score": {
                "type": "integer",
                "description": "Overall deck quality 1–10 for the given game mode",
            },
            "archetype": {
                "type": "string",
                "description": "Deck archetype name, e.g. 'Hog 2.6 Cycle', 'Golem Beatdown'",
            },
            "avg_elixir": {
                "type": "number",
                "description": "Average elixir cost of the 8 cards (1 decimal place)",
            },
            "win_condition": {
                "type": "string",
                "description": "How this deck wins — name the specific win condition card(s) "
                "and the support package that enables it",
            },
            "meta_standing": {
                "type": "string",
                "description": "How this deck compares to popular/high-win-rate decks in the "
                "given mode. Reference actual meta archetypes and usage patterns.",
            },
            "strengths": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Exactly 3 specific strengths — name cards in every point",
            },
            "weaknesses": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Exactly 3 specific weaknesses or counters — name the countering "
                "cards and which popular archetypes run them",
            },
            "substitutions": {
                "type": "array",
                "description": "1–3 card swaps to improve the deck. Empty array if score >= 9.",
                "items": {
                    "type": "object",
                    "properties": {
                        "remove": {"type": "string", "description": "Card to remove"},
                        "add": {"type": "string", "description": "Card to add instead"},
                        "reason": {
                            "type": "string",
                            "description": "Why this swap improves the deck — reference "
                            "meta context, elixir cost, and synergy impact",
                        },
                    },
                    "required": ["remove", "add", "reason"],
                },
            },
        },
        "required": [
            "deck_score",
            "archetype",
            "avg_elixir",
            "win_condition",
            "meta_standing",
            "strengths",
            "weaknesses",
            "substitutions",
        ],
    },
}

MIN_BATTLES_FOR_STATS = 3  # minimum sample size to include per-card stats


def _build_card_meta_context(battles: list[dict], deck: list[str]) -> str:
    """
    Derive per-card win rates and opponent threat frequency from stored battle history.
    Returns a formatted context string to include in the Claude prompt.
    """
    card_wins: dict[str, int] = {}
    card_totals: dict[str, int] = {}
    opp_card_counts: dict[str, int] = {}

    for b in battles:
        raw_deck = b.get("player_deck", [])
        player_cards = json.loads(raw_deck) if isinstance(raw_deck, str) else raw_deck
        raw_opp = b.get("opponent_deck", [])
        opp_cards = json.loads(raw_opp) if isinstance(raw_opp, str) else raw_opp
        won = b.get("result") == "victory"

        for card in player_cards:
            card_totals[card] = card_totals.get(card, 0) + 1
            if won:
                card_wins[card] = card_wins.get(card, 0) + 1
        for card in opp_cards:
            opp_card_counts[card] = opp_card_counts.get(card, 0) + 1

    deck_stats = []
    for card in deck:
        total = card_totals.get(card, 0)
        if total >= MIN_BATTLES_FOR_STATS:
            wins = card_wins.get(card, 0)
            wr = round(wins / total * 100)
            deck_stats.append(f"{card}: {wr}% win rate ({total} battles)")

    top_threats = sorted(opp_card_counts.items(), key=lambda x: -x[1])[:8]
    threat_str = ", ".join(f"{c} ({n}×)" for c, n in top_threats)

    lines = []
    if deck_stats:
        lines.append("Player's per-card win rates from battle history:")
        lines.extend(f"  {s}" for s in deck_stats)
    if threat_str:
        lines.append(f"Most common opponent cards: {threat_str}")
    return "\n".join(lines)


@app.post("/decks/analyze")
async def analyze_deck(
    deck: list[str],
    game_mode: str = "path_of_legends",
    player_tag: str = "",
):
    """Analyze a deck using meta knowledge + player battle history context."""
    mode_label = GAME_MODE_LABELS.get(game_mode, game_mode.replace("_", " ").title())

    # Pull battle history context when player_tag is provided
    meta_context = ""
    if player_tag:
        tag = player_tag if player_tag.startswith("#") else f"#{player_tag}"
        battles = await get_recent_battles(tag, limit=100)
        meta_context = _build_card_meta_context(battles, deck)

    context_section = f"\n\nPlayer battle history context:\n{meta_context}" if meta_context else ""

    prompt = (
        f"Analyze this Clash Royale deck for {mode_label}:\n\n"
        f"Deck: {', '.join(deck)}"
        f"{context_section}"
    )

    try:
        response = await client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1200,
            system=DECK_ANALYST_PROMPT,
            tools=[DECK_ANALYSIS_TOOL],
            tool_choice={"type": "tool", "name": "generate_deck_report"},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIStatusError as exc:
        if exc.status_code == HTTP_STATUS_OVERLOADED:
            raise HTTPException(
                status_code=503,
                detail="Anthropic's servers are overloaded right now — try again in a few seconds.",
            ) from exc
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}") from exc

    for block in response.content:
        if block.type == "tool_use":
            report = block.input
            report["deck_score"] = max(1, min(10, int(report["deck_score"])))
            tokens = response.usage.input_tokens + response.usage.output_tokens
            return {
                "status": "success",
                "deck": deck,
                "report": report,
                "tokens_used": tokens,
                "model": response.model,
            }

    raise HTTPException(status_code=500, detail="Failed to generate deck report")


@app.get("/gdpr/export/{player_tag}")
async def gdpr_export(player_tag: str):
    """GDPR Art. 20 — full data export from SQLite."""
    return await export_player_data(player_tag)


@app.delete("/gdpr/erase/{player_tag}")
async def gdpr_erase(player_tag: str):
    """GDPR Art. 17 — cascade delete all personal data from SQLite."""
    await erase_player_data(player_tag)
    return {
        "player_tag": player_tag,
        "erased_at": datetime.now(UTC).isoformat(),
        "status": "complete",
        "note": "All personal data deleted from local SQLite (battles, coaching, sessions, consent, account).",
    }


@app.post("/gdpr/consent/{player_tag}")
async def gdpr_consent(
    player_tag: str, analytics: bool = False, ai_coaching: bool = True, marketing: bool = False
):
    """Record GDPR consent."""
    await save_consent(player_tag, analytics, ai_coaching, marketing)
    return {"status": "saved", "player_tag": player_tag}


@app.get("/battles/{player_tag}")
async def list_battles(player_tag: str, limit: int = 20):
    """Fetch recent battles for a player from SQLite."""
    battles = await get_recent_battles(player_tag, limit)
    return {"player_tag": player_tag, "battles": battles, "count": len(battles)}


@app.get("/coach/history/{player_tag}")
async def coaching_history(player_tag: str, limit: int = 20):
    """Fetch coaching session history from SQLite."""
    history = await get_session_history(player_tag, limit)
    return {"player_tag": player_tag, "messages": history, "count": len(history)}


# ─── Analytics engine endpoints ────────────────────────────────────────────────


@app.get("/analytics/{player_tag}")
async def get_player_analytics(player_tag: str):
    """
    Compute deterministic player state from battle history.
    This is what Claude receives — no raw logs sent to AI.
    """
    battles = await get_recent_battles(player_tag, limit=100)
    # Get trophies from user record
    user = await get_user(player_tag)
    trophies = user["trophies"] if user else 0

    state = compute_player_state(player_tag, trophies, battles)
    state_dict = asdict(state)

    # Cache in player_analytics table
    await save_player_analytics(player_tag, json.dumps(state_dict, default=str), len(battles))

    return {
        "status": "success",
        "player_state": state_dict,
        "battles_analyzed": len(battles),
    }


# ─── Weekly coaching plan (cached, AI-orchestrated) ────────────────────────────


@app.post("/coach/weekly-plan/{player_tag}")
async def get_weekly_plan(
    player_tag: str,
    force_regenerate: bool = Query(default=False),
):
    """
    Generate (or return cached) weekly coaching plan.
    Claude receives pre-computed player_state — never raw logs.
    Only regenerates when force_regenerate=True or no cache exists for this week.
    """
    user = await get_user(player_tag)
    trophies = user["trophies"] if user else 0

    return await generate_weekly_plan(
        player_tag=player_tag,
        trophies=trophies,
        client=client,
        force_regenerate=force_regenerate,
    )


@app.post("/coach/question/{player_tag}")
async def coaching_question(player_tag: str, question: str = Query(...)):
    """
    Streaming Q&A coaching grounded in player analytics.
    Claude only sees pre-computed player_state, never raw battle logs.
    """
    user = await get_user(player_tag)
    trophies = user["trophies"] if user else 0

    await save_message(player_tag, "user", question)

    async def stream():
        full = ""
        async for chunk in answer_coaching_question(player_tag, trophies, question, client):
            if chunk.startswith("__DONE__"):
                meta = json.loads(chunk[8:])
                await save_message(
                    player_tag, "assistant", full, meta.get("tokens", 0), meta.get("model", "")
                )
                yield f"data: {json.dumps({'type': 'done', **meta})}\n\n"
            else:
                full += chunk
                yield f"data: {json.dumps({'type': 'text', 'content': chunk})}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ─── Config / health ───────────────────────────────────────────────────────────


@app.get("/config")
async def get_config():
    """Returns which API keys are configured — values never exposed."""
    return {
        "royale_api_key": bool(os.environ.get("ROYALE_API_KEY")),
        "anthropic_api_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "environment": os.environ.get("ENVIRONMENT", "development"),
    }


# ─── CR API sync ───────────────────────────────────────────────────────────────


@app.post("/sync/{player_tag}")
async def sync_player(player_tag: str):
    """
    Fetch latest profile + battle log from Clash Royale API.
    Normalises and stores results in SQLite (Tier 1 + Tier 2).
    Returns sync summary including battles_added count.
    """
    royale_key = os.environ.get("ROYALE_API_KEY", "")
    if not royale_key:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "ROYALE_API_KEY not configured",
                "setup": "Get a free key at developer.clashroyale.com → add to prototype/backend/.env",
            },
        )

    tag = player_tag if player_tag.startswith("#") else f"#{player_tag}"

    # 1. Fetch from CR API
    http_not_found, http_forbidden = 404, 403
    try:
        raw_profile = await fetch_player(tag)
        raw_battles = await fetch_battle_log(tag)
    except Exception as exc:  # noqa: BLE001
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status == http_not_found:
            raise HTTPException(status_code=404, detail=f"Player {tag} not found") from exc
        if status == http_forbidden:
            raise HTTPException(
                status_code=403, detail="Invalid or expired Royale API key"
            ) from exc
        raise HTTPException(status_code=502, detail=f"CR API error: {exc}") from exc

    # 2. Persist raw snapshots (Tier 1 — 30 day retention)
    await save_raw_snapshot(tag, "profile", json.dumps(raw_profile))
    await save_raw_snapshot(tag, "battle_log", json.dumps(raw_battles))

    # 3. Normalise + upsert player
    profile = normalise_player(raw_profile)
    await upsert_user(tag, profile["name"], profile["trophies"])

    # 4. Normalise + store battles (Tier 2 — deduped by ID)
    # globalRank is included per team entry in the CR API battle log,
    # so player_pol_rank and opponent_pol_rank come directly from normalise_battle.
    normalised_battles = [normalise_battle(raw, tag) for raw in raw_battles]
    battles_added = 0
    battles_skipped = 0
    for normalised in normalised_battles:
        if normalised is None:
            battles_skipped += 1
            continue
        try:
            await save_battle(
                normalised["id"],
                {
                    "player_tag": normalised["player_tag"],
                    "player_name": normalised.get("player_name", ""),
                    "opponent_tag": normalised.get("opponent_tag", ""),
                    "opponent_name": normalised.get("opponent_name", ""),
                    "player_deck": json.loads(normalised["player_deck"]),
                    "opponent_deck": json.loads(normalised["opponent_deck"]),
                    "player_card_levels": json.loads(normalised.get("player_card_levels", "{}")),
                    "opp_card_levels": json.loads(normalised.get("opp_card_levels", "{}")),
                    "result": normalised["result"],
                    "crowns_earned": normalised["crowns_earned"],
                    "crowns_lost": normalised["crowns_lost"],
                    "duration_seconds": normalised["duration_sec"],
                    "trophy_change": normalised["trophy_change"],
                    "player_trophies": normalised["player_trophies"],
                    "played_at": normalised["played_at"],
                    "game_mode": normalised.get("game_mode", ""),
                    "player_deck_imgs": normalised.get("player_deck_imgs", []),
                    "opp_deck_imgs": normalised.get("opp_deck_imgs", []),
                    "elixir_leaked": normalised.get("elixir_leaked", 0.0),
                    "opp_elixir_leaked": normalised.get("opp_elixir_leaked", 0.0),
                    "player_king_hp": normalised.get("player_king_hp", 0),
                    "player_princess_towers_remaining": normalised.get(
                        "player_princess_towers_remaining", 2
                    ),
                    "player_tower_damage_taken": normalised.get("player_tower_damage_taken", 0),
                    "opp_king_hp": normalised.get("opp_king_hp", 0),
                    "opp_princess_towers_remaining": normalised.get(
                        "opp_princess_towers_remaining", 2
                    ),
                    "opp_tower_damage_taken": normalised.get("opp_tower_damage_taken", 0),
                    "opponent_trophies": normalised.get("opponent_trophies", 0),
                    "player_pol_rank": normalised.get("player_pol_rank"),
                    "opponent_pol_rank": normalised.get("opponent_pol_rank"),
                },
            )
            battles_added += 1
        except Exception:  # noqa: BLE001
            battles_skipped += 1  # likely duplicate

    # 5. Recompute analytics (Tier 3)
    battles = await get_recent_battles(tag, limit=100)
    state = compute_player_state(tag, profile["trophies"], battles)
    await save_player_analytics(tag, json.dumps(asdict(state), default=str), len(battles))

    return {
        "status": "ok",
        "player_tag": tag,
        "name": profile["name"],
        "trophies": profile["trophies"],
        "pol_rank": profile.get("pol_rank"),
        "pol_trophies": profile.get("pol_trophies"),
        "pol_league": profile.get("pol_league"),
        "battles_fetched": len(raw_battles),
        "battles_added": battles_added,
        "battles_skipped": battles_skipped,
        "total_battles_stored": len(battles),
        "analytics_computed": True,
        "synced_at": datetime.now(UTC).isoformat(),
    }


# ─── Card image proxy ─────────────────────────────────────────────────────────
# Proxying through localhost bypasses CDN referrer restrictions that block
# requests from file:// pages in the browser.

import httpx as _httpx  # noqa: E402
from fastapi.responses import Response  # noqa: E402

CARD_CDN_BASE = "https://api-assets.clashroyale.com/cards/300"
CARD_CDN_EVOLUTIONS = "https://api-assets.clashroyale.com/cardevolutions/300"
CARD_CDN_ALT = "https://cdn.royaleapi.com/static/img/cards-150"
PROXY_TIMEOUT = 8


def _royale_slug(name: str) -> str:
    """Convert card name to royaleapi CDN slug."""
    overrides = {
        "p.e.k.k.a": "pekka",
        "mini p.e.k.k.a": "mini-pekka",
        "the log": "the-log",
        "x-bow": "x-bow",
    }
    lower = name.lower().strip()
    return overrides.get(lower, lower.replace(" ", "-").replace(".", "").replace("'", ""))


@app.get("/card-img")
async def proxy_card_image(url: str = Query(default=""), name: str = Query(default="")):
    """
    Proxy card images through localhost to avoid CDN referrer blocks.
    Tries the direct URL first, falls back to royaleapi CDN slug.
    """
    targets = []
    if url:
        targets.append(url)
        # When a hero art URL (cardheroes/300/) 404s — the asset may not be
        # published yet — fall back through the evolution and base CDN paths,
        # which share the same image hash as the hero URL.
        if "/cardheroes/" in url:
            img_hash = url.rsplit("/", 1)[-1]
            targets.append(f"{CARD_CDN_EVOLUTIONS}/{img_hash}")
            targets.append(f"{CARD_CDN_BASE}/{img_hash}")
        elif "/cardevolutions/" in url:
            img_hash = url.rsplit("/", 1)[-1]
            targets.append(f"{CARD_CDN_BASE}/{img_hash}")
    if name:
        targets.append(f"{CARD_CDN_ALT}/{_royale_slug(name)}.png")

    async with _httpx.AsyncClient(timeout=PROXY_TIMEOUT, follow_redirects=True) as client:
        for target in targets:
            try:
                r = await client.get(target)
                if r.status_code == 200:  # noqa: PLR2004
                    return Response(
                        content=r.content,
                        media_type=r.headers.get("content-type", "image/png"),
                        headers={"Cache-Control": "public, max-age=86400"},
                    )
            except Exception:  # noqa: BLE001
                continue

    # Transparent 1×1 pixel fallback so <img> doesn't show broken icon
    transparent_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00"
        b"\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx"
        b"\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    return Response(
        content=transparent_png,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


# ─── Serve frontend at http://localhost:8000 ───────────────────────────────────
# Mounting as catch-all so the API routes above always win.

_FRONTEND_DIR = (Path(__file__).parent / ".." / "frontend").resolve()
_INDEX = _FRONTEND_DIR / "index.html"


@app.get("/")
async def serve_frontend():
    return FileResponse(_INDEX)


if _FRONTEND_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(_FRONTEND_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
