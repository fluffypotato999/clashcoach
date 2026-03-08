"""
ClashCoach AI — SQLite Database Layer (local prototype)
Replaces DynamoDB + Aurora for local dev/testing.
"""

import aiosqlite
import json
from datetime import datetime, UTC
from pathlib import Path

DB_PATH = Path(__file__).parent / "clashcoach_dev.db"


from contextlib import asynccontextmanager

@asynccontextmanager
async def get_db():
    """Async context manager: async with get_db() as db:"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA journal_mode=WAL")
        yield db


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id          TEXT PRIMARY KEY,
                player_tag  TEXT UNIQUE NOT NULL,
                display_name TEXT,
                trophies    INTEGER DEFAULT 0,
                tier        TEXT DEFAULT 'free',
                created_at  TEXT NOT NULL,
                updated_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS battles (
                id              TEXT PRIMARY KEY,
                player_tag      TEXT NOT NULL,
                player_deck     TEXT NOT NULL,  -- JSON array
                opponent_deck   TEXT NOT NULL,  -- JSON array
                result          TEXT NOT NULL,
                crowns_earned   INTEGER DEFAULT 0,
                crowns_lost     INTEGER DEFAULT 0,
                duration_sec    INTEGER DEFAULT 0,
                trophy_change   INTEGER DEFAULT 0,
                player_trophies INTEGER DEFAULT 0,
                played_at       TEXT NOT NULL,
                FOREIGN KEY (player_tag) REFERENCES users(player_tag)
            );

            CREATE TABLE IF NOT EXISTS coaching_reports (
                id                  TEXT PRIMARY KEY,
                battle_id           TEXT,
                player_tag          TEXT NOT NULL,
                biggest_mistake     TEXT,
                best_play           TEXT,
                focus_area          TEXT,
                key_matchup_insight TEXT,
                performance_score   INTEGER,
                elixir_rating       TEXT,
                model_used          TEXT,
                tokens_used         INTEGER,
                created_at          TEXT NOT NULL,
                FOREIGN KEY (battle_id) REFERENCES battles(id)
            );

            CREATE TABLE IF NOT EXISTS coaching_sessions (
                id          TEXT PRIMARY KEY,
                player_tag  TEXT NOT NULL,
                role        TEXT NOT NULL,  -- 'user' or 'assistant'
                content     TEXT NOT NULL,
                tokens      INTEGER DEFAULT 0,
                model_used  TEXT,
                created_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS gdpr_consent (
                player_tag      TEXT PRIMARY KEY,
                analytics       INTEGER DEFAULT 0,
                ai_coaching     INTEGER DEFAULT 1,
                marketing       INTEGER DEFAULT 0,
                consent_version TEXT DEFAULT '1.0',
                consented_at    TEXT NOT NULL,
                updated_at      TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS trend_snapshots (
                id          TEXT PRIMARY KEY,
                archetype   TEXT NOT NULL,
                win_rate    REAL NOT NULL,
                usage_pct   REAL NOT NULL,
                trend_delta REAL DEFAULT 0,
                trophy_range TEXT DEFAULT '7000+',
                season      INTEGER NOT NULL,
                snapshot_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_battles_tag    ON battles(player_tag);
            CREATE INDEX IF NOT EXISTS idx_reports_tag    ON coaching_reports(player_tag);
            CREATE INDEX IF NOT EXISTS idx_sessions_tag   ON coaching_sessions(player_tag);
            CREATE INDEX IF NOT EXISTS idx_trends_season  ON trend_snapshots(season);
        """)
        await db.commit()
        print(f"✅ SQLite DB ready at {DB_PATH}")


# ── User helpers ──────────────────────────────────────────────────────────────

async def upsert_user(player_tag: str, display_name: str = "", trophies: int = 0):
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute("""
            INSERT INTO users (id, player_tag, display_name, trophies, tier, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'pro', ?, ?)
            ON CONFLICT(player_tag) DO UPDATE SET
                display_name = excluded.display_name,
                trophies = excluded.trophies,
                updated_at = excluded.updated_at
        """, (player_tag.lstrip('#'), player_tag, display_name, trophies, now, now))
        await db.commit()


async def get_user(player_tag: str) -> dict | None:
    async with get_db() as db:
        row = await db.execute_fetchall(
            "SELECT * FROM users WHERE player_tag = ?", (player_tag,)
        )
        return dict(row[0]) if row else None


# ── Battle helpers ─────────────────────────────────────────────────────────────

async def save_battle(battle_id: str, battle_data: dict) -> str:
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute("""
            INSERT OR IGNORE INTO battles
            (id, player_tag, player_deck, opponent_deck, result,
             crowns_earned, crowns_lost, duration_sec, trophy_change,
             player_trophies, played_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            battle_id,
            battle_data["player_tag"],
            json.dumps(battle_data["player_deck"]),
            json.dumps(battle_data["opponent_deck"]),
            battle_data["result"],
            battle_data.get("crowns_earned", 0),
            battle_data.get("crowns_lost", 0),
            battle_data.get("duration_seconds", 0),
            battle_data.get("trophy_change", 0),
            battle_data.get("player_trophies", 0),
            now,
        ))
        await db.commit()
    return battle_id


async def get_recent_battles(player_tag: str, limit: int = 20) -> list[dict]:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT * FROM battles WHERE player_tag = ? ORDER BY played_at DESC LIMIT ?",
            (player_tag, limit)
        )
        return [dict(r) for r in rows]


# ── Coaching report helpers ────────────────────────────────────────────────────

async def save_coaching_report(report_id: str, battle_id: str, player_tag: str, report: dict, model: str, tokens: int):
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute("""
            INSERT OR IGNORE INTO coaching_reports
            (id, battle_id, player_tag, biggest_mistake, best_play, focus_area,
             key_matchup_insight, performance_score, elixir_rating, model_used, tokens_used, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            report_id, battle_id, player_tag,
            report.get("biggest_mistake"), report.get("best_play"),
            report.get("focus_area"), report.get("key_matchup_insight"),
            report.get("performance_score"), report.get("elixir_efficiency_rating"),
            model, tokens, now,
        ))
        await db.commit()


# ── Coaching session history ───────────────────────────────────────────────────

async def save_message(player_tag: str, role: str, content: str, tokens: int = 0, model: str = ""):
    import uuid
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute("""
            INSERT INTO coaching_sessions (id, player_tag, role, content, tokens, model_used, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (str(uuid.uuid4()), player_tag, role, content, tokens, model, now))
        await db.commit()


async def get_session_history(player_tag: str, limit: int = 20) -> list[dict]:
    async with get_db() as db:
        rows = await db.execute_fetchall("""
            SELECT role, content FROM coaching_sessions
            WHERE player_tag = ?
            ORDER BY created_at DESC LIMIT ?
        """, (player_tag, limit))
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


# ── GDPR helpers ───────────────────────────────────────────────────────────────

async def save_consent(player_tag: str, analytics: bool, ai_coaching: bool, marketing: bool):
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute("""
            INSERT INTO gdpr_consent (player_tag, analytics, ai_coaching, marketing, consented_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(player_tag) DO UPDATE SET
                analytics = excluded.analytics,
                ai_coaching = excluded.ai_coaching,
                marketing = excluded.marketing,
                updated_at = excluded.updated_at
        """, (player_tag, int(analytics), int(ai_coaching), int(marketing), now, now))
        await db.commit()


async def erase_player_data(player_tag: str):
    """GDPR Art. 17 — cascade delete all personal data."""
    async with get_db() as db:
        await db.execute("DELETE FROM coaching_sessions WHERE player_tag = ?", (player_tag,))
        await db.execute("DELETE FROM coaching_reports WHERE player_tag = ?", (player_tag,))
        await db.execute("DELETE FROM battles WHERE player_tag = ?", (player_tag,))
        await db.execute("DELETE FROM gdpr_consent WHERE player_tag = ?", (player_tag,))
        await db.execute("DELETE FROM users WHERE player_tag = ?", (player_tag,))
        await db.commit()
    return True


async def export_player_data(player_tag: str) -> dict:
    """GDPR Art. 20 — return all data for a player."""
    async with get_db() as db:
        user_rows = await db.execute_fetchall("SELECT * FROM users WHERE player_tag = ?", (player_tag,))
        battle_rows = await db.execute_fetchall("SELECT * FROM battles WHERE player_tag = ?", (player_tag,))
        report_rows = await db.execute_fetchall("SELECT * FROM coaching_reports WHERE player_tag = ?", (player_tag,))
        session_rows = await db.execute_fetchall("SELECT * FROM coaching_sessions WHERE player_tag = ?", (player_tag,))
        consent_rows = await db.execute_fetchall("SELECT * FROM gdpr_consent WHERE player_tag = ?", (player_tag,))

    return {
        "player_tag": player_tag,
        "exported_at": datetime.now(UTC).isoformat(),
        "account": [dict(r) for r in user_rows],
        "battles": [dict(r) for r in battle_rows],
        "coaching_reports": [dict(r) for r in report_rows],
        "coaching_sessions": [dict(r) for r in session_rows],
        "consent_records": [dict(r) for r in consent_rows],
    }
