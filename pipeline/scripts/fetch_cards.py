#!/usr/bin/env python3
"""
fetch_cards.py — Populate /data/knowledge/cards.json from the official
Clash Royale API. Run on first setup and automatically via n8n Workflow C
(weekly cron). Diffs against previous version to detect balance patches
and new cards.

Requires: CR_API_KEY env var (get from developer.clashroyale.com)
"""

import os, json, sys, requests
from datetime import datetime, UTC
from pathlib import Path

API_KEY   = os.environ.get("CR_API_KEY", "")
CARDS_URL = "https://api.clashroyale.com/v1/cards"
OUT_PATH  = Path("/data/knowledge/cards.json")
PREV_PATH = Path("/data/knowledge/cards_prev.json")

if not API_KEY:
    print("ERROR: CR_API_KEY not set. Export it before running.")
    sys.exit(1)

response = requests.get(CARDS_URL, headers={
    "Authorization": f"Bearer {API_KEY}",
    "Accept": "application/json",
}, timeout=10)
response.raise_for_status()

new_cards = [
    {
        "id":           item.get("id"),
        "name":         item.get("name"),
        "elixir":       item.get("elixirCost"),
        "rarity":       item.get("rarity", {}).get("name"),
        "type":         item.get("cardCategory", {}).get("name"),
        "max_level":    item.get("maxLevel"),
        "icon_url":     item.get("iconUrls", {}).get("medium"),
        "evolution":    None,   # Populated manually when evolutions release
        "last_updated": datetime.now(UTC).isoformat(),
    }
    for item in response.json().get("items", [])
]

# Diff against previous version
changes = []
if OUT_PATH.exists():
    prev_map = {c["name"]: c for c in json.loads(OUT_PATH.read_text())}
    OUT_PATH.rename(PREV_PATH)
    for card in new_cards:
        prev = prev_map.get(card["name"])
        if not prev:
            changes.append({"type": "NEW_CARD",      "card": card["name"]})
        elif prev.get("elixir") != card.get("elixir"):
            changes.append({"type": "ELIXIR_CHANGE", "card": card["name"],
                            "from": prev["elixir"], "to": card["elixir"]})

OUT_PATH.write_text(json.dumps(new_cards, indent=2))
print(f"✓ {len(new_cards)} cards saved to {OUT_PATH}")

if changes:
    print(f"\n⚠ {len(changes)} change(s) detected:")
    for c in changes:
        print(f"  {c['type']}: {c['card']}")
    print("\nAction required:")
    print("  NEW_CARD   → add to /data/knowledge/counters.json + push to Qdrant")
    print("  ELIXIR_CHANGE → cards.json already updated; will inject correctly at query time")
else:
    print("No changes detected since last run.")
