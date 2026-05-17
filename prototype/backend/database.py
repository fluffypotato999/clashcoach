"""
ClashCoach AI — SQLite Database Layer (local prototype)
Replaces DynamoDB + Aurora for local dev/testing.
"""

import json
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiosqlite

DB_PATH = Path(__file__).parent / "clashcoach_dev.db"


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
                player_name     TEXT DEFAULT "",
                opponent_tag    TEXT DEFAULT "",
                opponent_name   TEXT DEFAULT "",
                player_deck     TEXT NOT NULL,  -- JSON array
                opponent_deck   TEXT NOT NULL,  -- JSON array
                result          TEXT NOT NULL,
                crowns_earned   INTEGER DEFAULT 0,
                crowns_lost     INTEGER DEFAULT 0,
                duration_sec    INTEGER DEFAULT 0,
                trophy_change   INTEGER DEFAULT 0,
                player_trophies INTEGER DEFAULT 0,
                game_mode       TEXT DEFAULT "",
                player_deck_imgs TEXT DEFAULT "[]",
                opp_deck_imgs    TEXT DEFAULT "[]",
                player_card_levels TEXT DEFAULT "{}",
                opp_card_levels    TEXT DEFAULT "{}",
                elixir_leaked              REAL DEFAULT 0.0,
                opp_elixir_leaked          REAL DEFAULT 0.0,
                player_king_hp             INTEGER DEFAULT 0,
                player_princess_towers_remaining INTEGER DEFAULT 2,
                player_tower_damage_taken  INTEGER DEFAULT 0,
                opp_king_hp                INTEGER DEFAULT 0,
                opp_princess_towers_remaining    INTEGER DEFAULT 2,
                opp_tower_damage_taken     INTEGER DEFAULT 0,
                opponent_trophies          INTEGER DEFAULT 0,
                player_pol_rank            INTEGER DEFAULT NULL,
                opponent_pol_rank          INTEGER DEFAULT NULL,
                played_at       TEXT NOT NULL,
                FOREIGN KEY (player_tag) REFERENCES users(player_tag)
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

            -- Tier 1: raw API snapshots (short retention, 30d TTL)
            CREATE TABLE IF NOT EXISTS raw_snapshots (
                id          TEXT PRIMARY KEY,
                player_tag  TEXT NOT NULL,
                snapshot_type TEXT NOT NULL,  -- 'profile' | 'battle_log'
                raw_json    TEXT NOT NULL,
                fetched_at  TEXT NOT NULL,
                expires_at  TEXT NOT NULL     -- 30d from fetched_at
            );

            -- Tier 3: computed aggregates + cached coaching outputs
            CREATE TABLE IF NOT EXISTS player_analytics (
                player_tag      TEXT PRIMARY KEY,
                state_json      TEXT NOT NULL,   -- serialized PlayerState
                computed_at     TEXT NOT NULL,
                battles_count   INTEGER DEFAULT 0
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

            -- Matchup feedback: persisted across restarts, used for fuzzy retrieval
            CREATE TABLE IF NOT EXISTS matchup_feedback (
                id           TEXT PRIMARY KEY,
                player_deck  TEXT NOT NULL,  -- JSON array, sorted
                opp_deck     TEXT NOT NULL,  -- JSON array, sorted
                feedback     TEXT NOT NULL,
                source       TEXT DEFAULT 'human',  -- 'human' | 'opus_critique'
                created_at   TEXT NOT NULL
            );

            -- Layer 1: matchup doctrine — one row per canonical archetype pair
            CREATE TABLE IF NOT EXISTS matchup_doctrine (
                id               TEXT PRIMARY KEY,
                player_archetype TEXT NOT NULL,
                opp_archetype    TEXT NOT NULL,
                archetype_pair   TEXT NOT NULL,
                favorability     TEXT CHECK(favorability IN ('favored','unfavored','even','skill_dependent')),
                must_save_cards  TEXT DEFAULT '[]',  -- JSON array
                punish_windows   TEXT DEFAULT '[]',  -- JSON array
                key_lose_conditions TEXT DEFAULT '[]',
                single_elixir_plan  TEXT DEFAULT '',
                double_elixir_plan  TEXT DEFAULT '',
                triple_elixir_plan  TEXT DEFAULT '',
                confidence       REAL DEFAULT 0.5,
                source           TEXT DEFAULT 'transcript',
                patch_version    TEXT DEFAULT '',
                created_at       TEXT NOT NULL,
                updated_at       TEXT NOT NULL
            );

            -- Layer 2: structured tactical primitives (replaces freeform matchup_feedback)
            CREATE TABLE IF NOT EXISTS tactical_primitives (
                id               TEXT PRIMARY KEY,
                player_archetype TEXT NOT NULL,
                opp_archetype    TEXT NOT NULL DEFAULT '',
                archetype_pair   TEXT NOT NULL DEFAULT '',
                game_phase       TEXT NOT NULL DEFAULT 'any'
                    CHECK(game_phase IN ('single','double','triple','overtime','any')),
                tempo_state      TEXT DEFAULT 'any'
                    CHECK(tempo_state IN ('ahead','even','behind','any')),
                mistake_type     TEXT DEFAULT '',
                correct_principle TEXT NOT NULL,
                trigger_condition TEXT NOT NULL,
                confidence       REAL NOT NULL DEFAULT 0.5,
                source           TEXT NOT NULL DEFAULT 'transcript',
                patch_version    TEXT DEFAULT '',
                embedding        BLOB,
                created_at       TEXT NOT NULL
            );

            -- Layer 2b: video evidence clips (populated by ingest_video.py)
            CREATE TABLE IF NOT EXISTS evidence_clips (
                id               TEXT PRIMARY KEY,
                source_url       TEXT DEFAULT '',
                source_file      TEXT DEFAULT '',
                timestamp_start  REAL DEFAULT 0,
                timestamp_end    REAL DEFAULT 0,
                player_archetype TEXT DEFAULT '',
                opp_archetype    TEXT DEFAULT '',
                game_phase       TEXT DEFAULT '',
                vl_analysis      TEXT DEFAULT '',
                doctrine_id      TEXT REFERENCES matchup_doctrine(id),
                created_at       TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_battles_tag       ON battles(player_tag);
            CREATE INDEX IF NOT EXISTS idx_snapshots_tag     ON raw_snapshots(player_tag);
            CREATE INDEX IF NOT EXISTS idx_trends_season     ON trend_snapshots(season);
            CREATE INDEX IF NOT EXISTS idx_primitives_pair   ON tactical_primitives(player_archetype, opp_archetype);
            CREATE INDEX IF NOT EXISTS idx_doctrine_pair     ON matchup_doctrine(archetype_pair);
        """)
        await db.commit()

        # Migrations: add columns that may not exist in older DBs
        for col, definition in [
            ("player_name", "TEXT DEFAULT ''"),
            ("opponent_tag", "TEXT DEFAULT ''"),
            ("opponent_name", "TEXT DEFAULT ''"),
            ("player_card_levels", "TEXT DEFAULT '{}'"),
            ("opp_card_levels", "TEXT DEFAULT '{}'"),
            ("elixir_leaked", "REAL DEFAULT 0.0"),
            ("opp_elixir_leaked", "REAL DEFAULT 0.0"),
            ("player_king_hp", "INTEGER DEFAULT 0"),
            ("player_princess_towers_remaining", "INTEGER DEFAULT 2"),
            ("player_tower_damage_taken", "INTEGER DEFAULT 0"),
            ("opp_king_hp", "INTEGER DEFAULT 0"),
            ("opp_princess_towers_remaining", "INTEGER DEFAULT 2"),
            ("opp_tower_damage_taken", "INTEGER DEFAULT 0"),
            ("opponent_trophies", "INTEGER DEFAULT 0"),
            ("player_pol_rank", "INTEGER DEFAULT NULL"),
            ("opponent_pol_rank", "INTEGER DEFAULT NULL"),
        ]:
            try:
                await db.execute(f"ALTER TABLE battles ADD COLUMN {col} {definition}")
                await db.commit()
            except Exception:  # noqa: BLE001
                pass  # column already exists

        # Migrations for matchup_feedback table
        try:
            await db.execute("ALTER TABLE matchup_feedback ADD COLUMN source TEXT DEFAULT 'human'")
            await db.commit()
        except Exception:  # noqa: BLE001, SIM105
            pass  # column already exists

        # Migration: add UNIQUE index on matchup_doctrine.archetype_pair (required for upsert)
        try:
            await db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_doctrine_archetype_pair "
                "ON matchup_doctrine(archetype_pair)"
            )
            await db.commit()
        except Exception:  # noqa: BLE001, SIM105
            pass

        print(f"✅ SQLite DB ready at {DB_PATH}")


# ── User helpers ──────────────────────────────────────────────────────────────


async def upsert_user(player_tag: str, display_name: str = "", trophies: int = 0):
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO users (id, player_tag, display_name, trophies, tier, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'pro', ?, ?)
            ON CONFLICT(player_tag) DO UPDATE SET
                display_name = excluded.display_name,
                trophies = excluded.trophies,
                updated_at = excluded.updated_at
        """,
            (player_tag.lstrip("#"), player_tag, display_name, trophies, now, now),
        )
        await db.commit()


async def get_user(player_tag: str) -> dict | None:
    async with get_db() as db:
        row = await db.execute_fetchall("SELECT * FROM users WHERE player_tag = ?", (player_tag,))
        return dict(row[0]) if row else None


# ── Battle helpers ─────────────────────────────────────────────────────────────


async def save_battle(battle_id: str, battle_data: dict) -> str:
    now = datetime.now(UTC).isoformat()
    played_at = battle_data.get("played_at") or now
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO battles
            (id, player_tag, player_name, opponent_tag, opponent_name,
             player_deck, opponent_deck, result,
             crowns_earned, crowns_lost, duration_sec, trophy_change,
             player_trophies, game_mode, player_deck_imgs, opp_deck_imgs,
             player_card_levels, opp_card_levels,
             elixir_leaked, opp_elixir_leaked,
             player_king_hp, player_princess_towers_remaining, player_tower_damage_taken,
             opp_king_hp, opp_princess_towers_remaining, opp_tower_damage_taken,
             opponent_trophies, player_pol_rank, opponent_pol_rank, played_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                player_pol_rank   = excluded.player_pol_rank,
                opponent_pol_rank = excluded.opponent_pol_rank
        """,
            (
                battle_id,
                battle_data["player_tag"],
                battle_data.get("player_name", ""),
                battle_data.get("opponent_tag", ""),
                battle_data.get("opponent_name", ""),
                json.dumps(battle_data["player_deck"]),
                json.dumps(battle_data["opponent_deck"]),
                battle_data["result"],
                battle_data.get("crowns_earned", 0),
                battle_data.get("crowns_lost", 0),
                battle_data.get("duration_seconds", 0),
                battle_data.get("trophy_change", 0),
                battle_data.get("player_trophies", 0),
                battle_data.get("game_mode", ""),
                json.dumps(battle_data.get("player_deck_imgs", [])),
                json.dumps(battle_data.get("opp_deck_imgs", [])),
                json.dumps(battle_data.get("player_card_levels", {})),
                json.dumps(battle_data.get("opp_card_levels", {})),
                battle_data.get("elixir_leaked", 0.0),
                battle_data.get("opp_elixir_leaked", 0.0),
                battle_data.get("player_king_hp", 0),
                battle_data.get("player_princess_towers_remaining", 2),
                battle_data.get("player_tower_damage_taken", 0),
                battle_data.get("opp_king_hp", 0),
                battle_data.get("opp_princess_towers_remaining", 2),
                battle_data.get("opp_tower_damage_taken", 0),
                battle_data.get("opponent_trophies", 0),
                battle_data.get("player_pol_rank"),
                battle_data.get("opponent_pol_rank"),
                played_at,
            ),
        )
        await db.commit()
    return battle_id


async def get_recent_battles(player_tag: str, limit: int = 25) -> list[dict]:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT * FROM battles WHERE player_tag = ? ORDER BY played_at DESC LIMIT ?",
            (player_tag, limit),
        )
        return [dict(r) for r in rows]


# ── GDPR helpers ───────────────────────────────────────────────────────────────


async def save_consent(player_tag: str, analytics: bool, ai_coaching: bool, marketing: bool):
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO gdpr_consent (player_tag, analytics, ai_coaching, marketing, consented_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(player_tag) DO UPDATE SET
                analytics = excluded.analytics,
                ai_coaching = excluded.ai_coaching,
                marketing = excluded.marketing,
                updated_at = excluded.updated_at
        """,
            (player_tag, int(analytics), int(ai_coaching), int(marketing), now, now),
        )
        await db.commit()


async def erase_player_data(player_tag: str):
    """GDPR Art. 17 — cascade delete all personal data.

    Tables are hardcoded (not user-supplied) to prevent SQL injection.
    """
    # nosec B608 — table names are hardcoded literals, not user input
    delete_statements = [
        "DELETE FROM player_analytics WHERE player_tag = ?",
        "DELETE FROM raw_snapshots WHERE player_tag = ?",
        "DELETE FROM battles WHERE player_tag = ?",
        "DELETE FROM gdpr_consent WHERE player_tag = ?",
        "DELETE FROM users WHERE player_tag = ?",
    ]
    async with get_db() as db:
        for stmt in delete_statements:
            await db.execute(stmt, (player_tag,))
        await db.commit()
    return True


# ── Player analytics cache ─────────────────────────────────────────────────────


async def save_player_analytics(player_tag: str, state_json: str, battles_count: int):
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO player_analytics (player_tag, state_json, computed_at, battles_count)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(player_tag) DO UPDATE SET
                state_json = excluded.state_json,
                computed_at = excluded.computed_at,
                battles_count = excluded.battles_count
        """,
            (player_tag, state_json, now, battles_count),
        )
        await db.commit()


# ── Raw snapshot (Tier 1) ──────────────────────────────────────────────────────


async def save_raw_snapshot(player_tag: str, snapshot_type: str, raw_json: str):
    now = datetime.now(UTC)
    expires = (now + timedelta(days=30)).isoformat()
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO raw_snapshots (id, player_tag, snapshot_type, raw_json, fetched_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (str(uuid.uuid4()), player_tag, snapshot_type, raw_json, now.isoformat(), expires),
        )
        await db.commit()


async def purge_expired_snapshots():
    """Call periodically to clean up raw snapshots past 30d retention."""
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute("DELETE FROM raw_snapshots WHERE expires_at < ?", (now,))
        await db.commit()


async def save_matchup_feedback(
    player_deck: list, opp_deck: list, feedback: str, source: str = "human"
):
    """Persist a single matchup feedback entry. Decks are sorted before storage."""
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute(
            "INSERT INTO matchup_feedback (id, player_deck, opp_deck, feedback, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                json.dumps(sorted(player_deck)),
                json.dumps(sorted(opp_deck)),
                feedback,
                source,
                now,
            ),
        )
        await db.commit()


async def get_all_matchup_feedback() -> list[dict]:
    """Return all stored feedback rows as dicts with parsed deck lists."""
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT player_deck, opp_deck, feedback, source FROM matchup_feedback ORDER BY created_at"
        )
    return [
        {
            "player_deck": json.loads(r["player_deck"]),
            "opp_deck": json.loads(r["opp_deck"]),
            "feedback": r["feedback"],
            "source": r["source"] if r["source"] else "human",
        }
        for r in rows
    ]


async def upsert_matchup_doctrine(doctrine: dict) -> None:
    """Insert or update a matchup doctrine entry (upsert by archetype_pair)."""
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO matchup_doctrine
              (id, player_archetype, opp_archetype, archetype_pair,
               favorability, must_save_cards, punish_windows, key_lose_conditions,
               single_elixir_plan, double_elixir_plan, triple_elixir_plan,
               confidence, source, patch_version, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(archetype_pair) DO UPDATE SET
               favorability         = excluded.favorability,
               must_save_cards      = excluded.must_save_cards,
               punish_windows       = excluded.punish_windows,
               key_lose_conditions  = excluded.key_lose_conditions,
               single_elixir_plan   = excluded.single_elixir_plan,
               double_elixir_plan   = excluded.double_elixir_plan,
               triple_elixir_plan   = excluded.triple_elixir_plan,
               confidence           = MAX(matchup_doctrine.confidence, excluded.confidence),
               updated_at           = excluded.updated_at
            """,
            (
                str(uuid.uuid4()),
                doctrine["player_archetype"],
                doctrine["opp_archetype"],
                doctrine["archetype_pair"],
                doctrine.get("favorability", "even"),
                json.dumps(doctrine.get("must_save_cards", [])),
                json.dumps(doctrine.get("punish_windows", [])),
                json.dumps(doctrine.get("key_lose_conditions", [])),
                doctrine.get("single_elixir_plan", ""),
                doctrine.get("double_elixir_plan", ""),
                doctrine.get("triple_elixir_plan", ""),
                doctrine.get("confidence", 0.5),
                doctrine.get("source", "transcript"),
                doctrine.get("patch_version", ""),
                now,
                now,
            ),
        )
        await db.commit()


async def insert_tactical_primitive(primitive: dict) -> None:
    """Insert a single tactical primitive row."""
    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO tactical_primitives
              (id, player_archetype, opp_archetype, archetype_pair,
               game_phase, tempo_state, mistake_type,
               correct_principle, trigger_condition,
               confidence, source, patch_version, embedding, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                str(uuid.uuid4()),
                primitive["player_archetype"],
                primitive.get("opp_archetype", ""),
                primitive.get("archetype_pair", ""),
                primitive.get("game_phase", "any"),
                primitive.get("tempo_state", "any"),
                primitive.get("mistake_type", ""),
                primitive["correct_principle"],
                primitive["trigger_condition"],
                primitive.get("confidence", 0.5),
                primitive.get("source", "transcript"),
                primitive.get("patch_version", ""),
                primitive.get("embedding"),
                now,
            ),
        )
        await db.commit()


async def delete_primitives_by_source(source: str) -> int:
    """Delete all primitives from a given source (used by --force)."""
    async with get_db() as db:
        cur = await db.execute("DELETE FROM tactical_primitives WHERE source = ?", (source,))
        await db.commit()
        return cur.rowcount


async def delete_doctrine_by_source(source: str) -> int:
    """Delete all doctrine rows from a given source (used by --force)."""
    async with get_db() as db:
        cur = await db.execute("DELETE FROM matchup_doctrine WHERE source = ?", (source,))
        await db.commit()
        return cur.rowcount


async def get_all_battles_for_calibration(limit: int = 2000) -> list[dict]:
    """Return recent battles (cross-player) for empirical win rate computation."""
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT player_deck, opponent_deck, result FROM battles "
            "ORDER BY played_at DESC LIMIT ?",
            (limit,),
        )
    return [dict(r) for r in rows]


async def export_player_data(player_tag: str) -> dict:
    """GDPR Art. 20 — return all data for a player."""
    async with get_db() as db:
        user_rows = await db.execute_fetchall(
            "SELECT * FROM users WHERE player_tag = ?", (player_tag,)
        )
        battle_rows = await db.execute_fetchall(
            "SELECT * FROM battles WHERE player_tag = ?", (player_tag,)
        )
        consent_rows = await db.execute_fetchall(
            "SELECT * FROM gdpr_consent WHERE player_tag = ?", (player_tag,)
        )

    return {
        "player_tag": player_tag,
        "exported_at": datetime.now(UTC).isoformat(),
        "account": [dict(r) for r in user_rows],
        "battles": [dict(r) for r in battle_rows],
        "consent_records": [dict(r) for r in consent_rows],
    }
