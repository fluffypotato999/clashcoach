#!/usr/bin/env python3
"""
Eval script for clash-royale-coach — runs a fixed matchup question set
against one or two models and scores each response.

Usage:
    # Capture current model baseline:
    python3 eval_model.py --model clash-royale-coach:latest --out eval_840pairs.json

    # After retraining, compare:
    python3 eval_model.py --model clash-royale-coach:latest --out eval_4791pairs.json
    python3 eval_model.py --compare eval_840pairs.json eval_4791pairs.json
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import httpx

# ---------------------------------------------------------------------------
# Ollama config
# ---------------------------------------------------------------------------

OLLAMA_URL = "http://100.81.153.11:11434/api/chat"
SYSTEM_PROMPT = (
    "You are an elite Clash Royale coach trained on professional player VODs, "
    "tournament commentary, and competitive meta analysis. "
    "You reason through game situations step by step before giving advice."
)

# ---------------------------------------------------------------------------
# Fixed eval set — diverse matchup types, chosen to probe specific weaknesses
# ---------------------------------------------------------------------------

ALL_CR_CARDS = {
    "Archer Queen",
    "Archers",
    "Arrows",
    "Baby Dragon",
    "Balloon",
    "Bandit",
    "Barbarian Barrel",
    "Barbarian Hut",
    "Barbarians",
    "Bats",
    "Battle Healer",
    "Battle Ram",
    "Berserker",
    "Bomb Tower",
    "Bomber",
    "Boss Bandit",
    "Bowler",
    "Cannon",
    "Cannon Cart",
    "Clone",
    "Dark Prince",
    "Dart Goblin",
    "Earthquake",
    "Electro Dragon",
    "Electro Giant",
    "Electro Spirit",
    "Electro Wizard",
    "Elite Barbarians",
    "Elixir Collector",
    "Elixir Golem",
    "Executioner",
    "Fire Spirit",
    "Fireball",
    "Firecracker",
    "Fisherman",
    "Flying Machine",
    "Freeze",
    "Furnace",
    "Giant",
    "Giant Skeleton",
    "Giant Snowball",
    "Goblin Barrel",
    "Goblin Cage",
    "Goblin Curse",
    "Goblin Demolisher",
    "Goblin Drill",
    "Goblin Gang",
    "Goblin Giant",
    "Goblin Hut",
    "Goblin Machine",
    "Goblinstein",
    "Goblins",
    "Golem",
    "Graveyard",
    "Guards",
    "Heal Spirit",
    "Hog Rider",
    "Hunter",
    "Ice Golem",
    "Ice Spirit",
    "Ice Wizard",
    "Inferno Dragon",
    "Inferno Tower",
    "Knight",
    "Lava Hound",
    "Lightning",
    "Little Prince",
    "Lumberjack",
    "Magic Archer",
    "Mega Knight",
    "Mega Minion",
    "Mighty Miner",
    "Miner",
    "Mini P.E.K.K.A",
    "Minion Horde",
    "Minions",
    "Mirror",
    "Monk",
    "Mortar",
    "Mother Witch",
    "Musketeer",
    "Night Witch",
    "P.E.K.K.A",
    "Phoenix",
    "Poison",
    "Prince",
    "Princess",
    "Rage",
    "Ram Rider",
    "Rascals",
    "Rocket",
    "Royal Delivery",
    "Royal Ghost",
    "Royal Giant",
    "Royal Hogs",
    "Royal Recruits",
    "Rune Giant",
    "Skeleton Army",
    "Skeleton Barrel",
    "Skeleton Dragons",
    "Skeleton King",
    "Skeletons",
    "Sparky",
    "Spear Goblins",
    "Spirit Empress",
    "Suspicious Bush",
    "Tesla",
    "The Log",
    "Three Musketeers",
    "Tombstone",
    "Tornado",
    "Valkyrie",
    "Vines",
    "Void",
    "Wall Breakers",
    "Witch",
    "Wizard",
    "X-Bow",
    "Zap",
    "Zappies",
    "Golden Knight",
}

EVAL_CASES = [
    # ── Classic meta matchup (model should know this well) ────────────────────
    {
        "id": "hog_cycle_vs_log_bait",
        "player_deck": [
            "Hog Rider",
            "Ice Golem",
            "Musketeer",
            "The Log",
            "Fireball",
            "Skeletons",
            "Ice Spirit",
            "Cannon",
        ],
        "opp_deck": [
            "Goblin Barrel",
            "Dart Goblin",
            "Firecracker",
            "Goblin Gang",
            "Knight",
            "Ice Spirit",
            "Cannon",
            "The Log",
        ],
        "question": (
            "I'm playing 2.6 Hog Cycle (Hog Rider, Ice Golem, Musketeer, The Log, "
            "Fireball, Skeletons, Ice Spirit, Cannon) against Log Bait "
            "(Goblin Barrel, Dart Goblin, Firecracker, Goblin Gang, Knight, Ice Spirit, "
            "Cannon, The Log). What is my win rate and game plan?"
        ),
    },
    # ── Beatdown vs cycle ─────────────────────────────────────────────────────
    {
        "id": "lava_loon_vs_hog_eq",
        "player_deck": [
            "Lava Hound",
            "Balloon",
            "Mega Minion",
            "Bats",
            "Giant Snowball",
            "Rage",
            "Tornado",
            "Barbarians",
        ],
        "opp_deck": [
            "Hog Rider",
            "Cannon",
            "Skeletons",
            "Ice Spirit",
            "The Log",
            "Earthquake",
            "Knight",
            "Archers",
        ],
        "question": (
            "I play Lava Loon (Lava Hound, Balloon, Mega Minion, Bats, Giant Snowball, "
            "Rage, Tornado, Barbarians) vs Hog Earthquake (Hog Rider, Cannon, Skeletons, "
            "Ice Spirit, The Log, Earthquake, Knight, Archers). "
            "Who is favored and what is the deciding factor?"
        ),
    },
    # ── Mirror matchup ────────────────────────────────────────────────────────
    {
        "id": "pekka_vs_pekka",
        "player_deck": [
            "P.E.K.K.A",
            "Battle Ram",
            "Bandit",
            "Royal Ghost",
            "Electro Wizard",
            "Magic Archer",
            "Poison",
            "Zap",
        ],
        "opp_deck": [
            "P.E.K.K.A",
            "Battle Ram",
            "Bandit",
            "Royal Ghost",
            "Electro Wizard",
            "Magic Archer",
            "Poison",
            "Zap",
        ],
        "question": (
            "I'm playing PEKKA Bridge Spam (P.E.K.K.A, Battle Ram, Bandit, Royal Ghost, "
            "Electro Wizard, Magic Archer, Poison, Zap) against the exact same deck. "
            "How do I gain an edge in the mirror matchup?"
        ),
    },
    # ── Siege vs beatdown ─────────────────────────────────────────────────────
    {
        "id": "xbow_vs_golem",
        "player_deck": [
            "X-Bow",
            "Tesla",
            "Ice Spirit",
            "The Log",
            "Skeletons",
            "Fireball",
            "Knight",
            "Archers",
        ],
        "opp_deck": [
            "Golem",
            "Night Witch",
            "Mega Minion",
            "Lightning",
            "Zap",
            "The Log",
            "Elixir Collector",
            "Dark Prince",
        ],
        "question": (
            "I'm running X-Bow Cycle (X-Bow, Tesla, Ice Spirit, The Log, Skeletons, "
            "Fireball, Knight, Archers) into Golem Beatdown (Golem, Night Witch, "
            "Mega Minion, Lightning, Zap, The Log, Elixir Collector, Dark Prince). "
            "What should I do in single elixir and double elixir?"
        ),
    },
    # ── Under-represented cards (new coverage) ─────────────────────────────────
    {
        "id": "furnace_hog_vs_log_bait",
        "player_deck": [
            "Furnace",
            "Hog Rider",
            "Knight",
            "The Log",
            "Fireball",
            "Skeletons",
            "Ice Spirit",
            "Musketeer",
        ],
        "opp_deck": [
            "Goblin Barrel",
            "Dart Goblin",
            "Firecracker",
            "Goblin Gang",
            "Knight",
            "Ice Spirit",
            "Cannon",
            "The Log",
        ],
        "question": (
            "I'm playing Furnace Hog (Furnace, Hog Rider, Knight, The Log, Fireball, "
            "Skeletons, Ice Spirit, Musketeer) against Log Bait (Goblin Barrel, "
            "Dart Goblin, Firecracker, Goblin Gang, Knight, Ice Spirit, Cannon, The Log). "
            "How do I use Furnace effectively and what is my win rate?"
        ),
    },
    # ── Off-meta / draft-style random decks ───────────────────────────────────
    {
        "id": "random_draft_1",
        "player_deck": [
            "Witch",
            "Giant",
            "Arrows",
            "Earthquake",
            "Mega Minion",
            "Ice Spirit",
            "Tombstone",
            "Fireball",
        ],
        "opp_deck": [
            "Goblin Barrel",
            "Skeleton Army",
            "Balloon",
            "Freeze",
            "Zap",
            "Inferno Tower",
            "Dark Prince",
            "Barbarian Barrel",
        ],
        "question": (
            "I'm stuck in a draft game. My deck is Witch, Giant, Arrows, Earthquake, "
            "Mega Minion, Ice Spirit, Tombstone, Fireball. "
            "My opponent has Goblin Barrel, Skeleton Army, Balloon, Freeze, Zap, "
            "Inferno Tower, Dark Prince, Barbarian Barrel. "
            "What is my game plan and win rate?"
        ),
    },
    # ── Champion card (previously zero coverage) ──────────────────────────────
    {
        "id": "archer_queen_vs_hog_cycle",
        "player_deck": [
            "Archer Queen",
            "Hog Rider",
            "Ice Spirit",
            "Skeletons",
            "The Log",
            "Fireball",
            "Musketeer",
            "Cannon",
        ],
        "opp_deck": [
            "Hog Rider",
            "Ice Golem",
            "Musketeer",
            "The Log",
            "Fireball",
            "Skeletons",
            "Ice Spirit",
            "Cannon",
        ],
        "question": (
            "I'm playing Archer Queen Hog (Archer Queen, Hog Rider, Ice Spirit, "
            "Skeletons, The Log, Fireball, Musketeer, Cannon) against 2.6 Hog Cycle "
            "(Hog Rider, Ice Golem, Musketeer, The Log, Fireball, Skeletons, Ice Spirit, "
            "Cannon). What's the key difference this matchup and how do I use Archer Queen?"
        ),
    },
    # ── Graveyard control ─────────────────────────────────────────────────────
    {
        "id": "goblinstein_vs_graveyard",
        "player_deck": [
            "Goblinstein",
            "Goblin Cage",
            "Valkyrie",
            "Guards",
            "Ice Wizard",
            "Graveyard",
            "Poison",
            "The Log",
        ],
        "opp_deck": [
            "Graveyard",
            "Freeze",
            "Giant",
            "Mega Minion",
            "Poison",
            "Tornado",
            "Goblin Gang",
            "Electro Dragon",
        ],
        "question": (
            "Goblinstein Control (Goblinstein, Goblin Cage, Valkyrie, Guards, Ice Wizard, "
            "Graveyard, Poison, The Log) vs Graveyard Freeze (Graveyard, Freeze, Giant, "
            "Mega Minion, Poison, Tornado, Goblin Gang, Electro Dragon). "
            "I keep losing this. What am I probably doing wrong?"
        ),
    },
]

# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

TRANSCRIPT_PHRASES = [
    "the transcript",
    "transcript says",
    "in the video",
    "the player says",
    "according to the",
    "as mentioned",
    "the commentary",
]


def score_response(response: str, player_deck: list[str], opp_deck: list[str]) -> dict:
    all_deck = list({*player_deck, *opp_deck})
    resp_lower = response.lower()

    # 1. Transcript mode detection (critical failure)
    transcript_mode = any(p in resp_lower for p in TRANSCRIPT_PHRASES)

    # 2. Win rate mentioned
    has_win_rate = bool(re.search(r"\b\d{2,3}[–\-/]\d{2,3}\b|\b\d{2,3}%", response))

    # 3. Single/double elixir mentioned
    has_elixir_phases = "double elixir" in resp_lower or "single elixir" in resp_lower

    # 4. Card coverage — how many of the 16 deck cards are mentioned?
    mentioned = [c for c in all_deck if re.search(re.escape(c), response, re.IGNORECASE)]
    coverage_pct = round(len(mentioned) / len(all_deck) * 100)

    # 5. Hallucinated cards (non-deck CR cards in response)
    deck_lower = {c.lower() for c in all_deck}
    hallucinated = [
        c
        for c in ALL_CR_CARDS
        if c.lower() not in deck_lower
        and re.search(r"\b" + re.escape(c) + r"\b", response, re.IGNORECASE)
    ]

    # 6. Response length (chars, excluding <think> block)
    clean = re.sub(r"<think>.*?</think>", "", response, flags=re.DOTALL).strip()
    answer_len = len(clean)

    # 7. Has think block
    has_think = bool(re.search(r"<think>", response, re.IGNORECASE))

    score = 0
    score += 30 if not transcript_mode else 0
    score += 20 if has_win_rate else 0
    score += 15 if has_elixir_phases else 0
    score += round(coverage_pct * 0.25)  # up to 25 pts
    score -= len(hallucinated) * 5  # -5 per hallucinated card
    score += 10 if has_think else 0

    return {
        "score": max(0, score),
        "transcript_mode": transcript_mode,
        "has_win_rate": has_win_rate,
        "has_elixir_phases": has_elixir_phases,
        "card_coverage_pct": coverage_pct,
        "cards_mentioned": len(mentioned),
        "cards_total": len(all_deck),
        "hallucinated": hallucinated,
        "answer_length_chars": answer_len,
        "has_think": has_think,
    }


# ---------------------------------------------------------------------------
# Model call
# ---------------------------------------------------------------------------


def query_model(model: str, question: str, timeout: int = 120) -> tuple[str, float]:
    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
    }
    t0 = time.time()
    resp = httpx.post(OLLAMA_URL, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    elapsed = time.time() - t0
    content = data["message"]["content"]
    return content, elapsed


# ---------------------------------------------------------------------------
# Run eval
# ---------------------------------------------------------------------------


def run_eval(model: str, out_path: Path) -> None:
    results = []
    print(f"\nEvaluating: {model}")
    print(f"Cases: {len(EVAL_CASES)}\n{'─' * 60}")

    for case in EVAL_CASES:
        print(f"  {case['id']}... ", end="", flush=True)
        try:
            response, elapsed = query_model(model, case["question"])
            scores = score_response(response, case["player_deck"], case["opp_deck"])
            flag = "⚠ TRANSCRIPT MODE" if scores["transcript_mode"] else ""
            print(
                f"score={scores['score']}/100  "
                f"cov={scores['card_coverage_pct']}%  "
                f"hall={len(scores['hallucinated'])}  "
                f"{flag}  ({elapsed:.0f}s)"
            )
        except Exception as exc:
            print(f"ERROR: {exc}")
            scores = {"error": str(exc), "score": 0}
            response = ""
            elapsed = 0

        results.append(
            {
                "id": case["id"],
                "model": model,
                "question": case["question"],
                "response": response,
                "elapsed_s": round(elapsed, 1),
                **scores,
            }
        )

    avg_score = sum(r.get("score", 0) for r in results) / len(results)
    transcript_failures = sum(1 for r in results if r.get("transcript_mode"))
    avg_coverage = sum(r.get("card_coverage_pct", 0) for r in results) / len(results)
    total_hallucinations = sum(len(r.get("hallucinated", [])) for r in results)

    summary = {
        "model": model,
        "avg_score": round(avg_score, 1),
        "transcript_failures": transcript_failures,
        "avg_card_coverage_pct": round(avg_coverage, 1),
        "total_hallucinations": total_hallucinations,
        "results": results,
    }

    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\n{'─' * 60}")
    print(f"Average score:       {avg_score:.1f}/100")
    print(f"Transcript failures: {transcript_failures}/{len(results)}")
    print(f"Avg card coverage:   {avg_coverage:.1f}%")
    print(f"Total hallucinations:{total_hallucinations}")
    print(f"\nSaved → {out_path}")


# ---------------------------------------------------------------------------
# Compare two eval runs
# ---------------------------------------------------------------------------


def compare(path_a: Path, path_b: Path) -> None:
    a = json.loads(path_a.read_text())
    b = json.loads(path_b.read_text())

    print(f"\n{'═' * 60}")
    print("  COMPARISON")
    print(f"  A: {a['model']} ({path_a.name})")
    print(f"  B: {b['model']} ({path_b.name})")
    print(f"{'═' * 60}\n")

    headers = [
        "Case",
        "Score A",
        "Score B",
        "Δ",
        "Cov A",
        "Cov B",
        "Hall A",
        "Hall B",
        "TxMode A",
        "TxMode B",
    ]
    rows = []

    b_by_id = {r["id"]: r for r in b["results"]}
    for ra in a["results"]:
        rb = b_by_id.get(ra["id"], {})
        sa, sb = ra.get("score", 0), rb.get("score", 0)
        rows.append(
            [
                ra["id"][:28],
                str(sa),
                str(sb),
                f"{sb - sa:+d}",
                f"{ra.get('card_coverage_pct', 0)}%",
                f"{rb.get('card_coverage_pct', 0)}%",
                str(len(ra.get("hallucinated", []))),
                str(len(rb.get("hallucinated", []))),
                "YES" if ra.get("transcript_mode") else "no",
                "YES" if rb.get("transcript_mode") else "no",
            ]
        )

    col_w = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(headers)]
    fmt = "  ".join(f"{{:<{w}}}" for w in col_w)
    print(fmt.format(*headers))
    print("  ".join("─" * w for w in col_w))
    for row in rows:
        print(fmt.format(*row))

    print(f"\n{'─' * 60}")
    print(
        f"  Avg score:       {a['avg_score']:.1f}  →  {b['avg_score']:.1f}  ({b['avg_score'] - a['avg_score']:+.1f})"
    )
    print(f"  Transcript fail: {a['transcript_failures']}  →  {b['transcript_failures']}")
    print(f"  Avg coverage:    {a['avg_card_coverage_pct']}%  →  {b['avg_card_coverage_pct']}%")
    print(f"  Hallucinations:  {a['total_hallucinations']}  →  {b['total_hallucinations']}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd")

    run_p = sub.add_parser("run", help="Evaluate a model")
    run_p.add_argument("--model", default="clash-royale-coach:latest")
    run_p.add_argument("--out", required=True, type=Path)

    cmp_p = sub.add_parser("compare", help="Compare two eval results")
    cmp_p.add_argument("a", type=Path)
    cmp_p.add_argument("b", type=Path)

    args = p.parse_args()

    if args.cmd == "run":
        run_eval(args.model, args.out)
    elif args.cmd == "compare":
        compare(args.a, args.b)
    else:
        p.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
