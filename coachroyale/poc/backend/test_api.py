"""
ClashCoach AI — API Test Script
Run: python test_api.py
Requires: ANTHROPIC_API_KEY in .env
"""

import asyncio
import json
import os

import httpx
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "http://localhost:8000"


async def test_health():
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{BASE_URL}/health")
        print("✅ Health:", r.json())


async def test_battle_analysis():
    battle = {
        "player_tag": "#ZK2026",
        "player_deck": [
            "Hog Rider",
            "Skeletons",
            "Cannon",
            "Fireball",
            "Ice Golem",
            "Musketeer",
            "Arrows",
            "Balloon",
        ],
        "opponent_deck": [
            "Golem",
            "Night Witch",
            "Baby Dragon",
            "Tornado",
            "Lightning",
            "Mega Minion",
            "Lava Hound",
            "Balloon",
        ],
        "result": "defeat",
        "crowns_earned": 1,
        "crowns_lost": 2,
        "duration_seconds": 178,
        "trophy_change": -18,
        "player_trophies": 7842,
    }

    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{BASE_URL}/battles/analyze", json=battle)
        result = r.json()
        print("\n🎮 Battle Analysis Report:")
        print(json.dumps(result["report"], indent=2))
        print(f"   Tokens: {result['tokens_used']} | Model: {result['model']}")


async def test_coaching_chat():
    payload = {
        "message": "I keep losing to Lava Hound decks with my Hog 2.6. What am I doing wrong?",
        "player_tag": "#ZK2026",
        "player_trophies": 7842,
        "current_deck": [
            "Hog Rider",
            "Skeletons",
            "Cannon",
            "Fireball",
            "Ice Golem",
            "Musketeer",
            "Arrows",
            "Balloon",
        ],
    }

    print("\n💬 Coaching Chat (streaming):")
    async with httpx.AsyncClient(timeout=60) as client:
        async with client.stream("POST", f"{BASE_URL}/coach/chat", json=payload) as r:
            async for line in r.aiter_lines():
                if line.startswith("data: "):
                    data = json.loads(line[6:])
                    if data["type"] == "text":
                        print(data["content"], end="", flush=True)
                    elif data["type"] == "done":
                        print(f"\n   [Tokens: {data['tokens']}]")


async def test_deck_analysis():
    deck = [
        "Hog Rider",
        "Skeletons",
        "Cannon",
        "Fireball",
        "Ice Golem",
        "Musketeer",
        "Arrows",
        "Balloon",
    ]

    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            f"{BASE_URL}/decks/analyze",
            json=deck,
            params={"player_trophies": 7842, "playstyle": "aggressive"},
        )
        result = r.json()
        print("\n🃏 Deck Analysis:")
        print(result["analysis"])


async def test_meta_trends():
    data = {
        "archetypes": [
            {"name": "Hog 2.6 Cycle", "win_rate": 61.2, "usage": 18.4, "trend": 2.1},
            {"name": "Golem Night Witch", "win_rate": 54.8, "usage": 12.1, "trend": -1.3},
            {"name": "Miner Wall Breakers", "win_rate": 58.6, "usage": 9.8, "trend": 0.2},
            {"name": "Lava Loon", "win_rate": 59.1, "usage": 8.3, "trend": 3.8},
            {"name": "3 Musketeers", "win_rate": 52.1, "usage": 7.2, "trend": -0.8},
        ],
        "season": 62,
        "trophy_range": "7000+",
    }

    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(f"{BASE_URL}/trends/analyze", json=data)
        result = r.json()
        print("\n📈 Meta Analysis:")
        print(result["analysis"])


async def main():
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("❌ ANTHROPIC_API_KEY not set. Add it to prototype/backend/.env")
        return

    print("🚀 ClashCoach AI — API Tests")
    print("=" * 50)

    await test_health()
    await test_battle_analysis()
    await test_coaching_chat()
    await test_deck_analysis()
    # await test_meta_trends()  # Extended thinking — uncomment to test


if __name__ == "__main__":
    asyncio.run(main())
