import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .migrations import apply_schema_migrations
from .postgres_migrations import apply_postgresql_migrations

GAME_DIR = os.path.dirname(os.path.abspath(__file__))

PROJECT_ROOT = os.path.abspath(os.path.join(GAME_DIR, ".."))

DATABASE_ENGINE = os.environ.get("UMACLUB_DATABASE_ENGINE", "sqlite").lower()
if DATABASE_ENGINE not in {"sqlite", "postgresql"}:
    raise RuntimeError(
        "UMACLUB_DATABASE_ENGINE must be either 'sqlite' or 'postgresql'."
    )

DATABASE_URL = os.environ.get("DATABASE_URL")

DATABASE_PATH = os.path.abspath(
    os.environ.get("UMACLUB_DATABASE_PATH")
    or os.path.join(PROJECT_ROOT, "game_data.db")
)


def utc_now_string():
    return datetime.now(timezone.utc).isoformat()


def connect_database():
    if DATABASE_ENGINE == "postgresql":
        if not DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL is required when UMACLUB_DATABASE_ENGINE=postgresql."
            )
        from .postgres_database import connect_postgresql

        return connect_postgresql(DATABASE_URL)
    database_parent = os.path.dirname(DATABASE_PATH)
    if database_parent:
        os.makedirs(database_parent, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 30000")
    except BaseException:
        connection.close()
        raise
    return connection


@contextmanager
def database_connection():
    connection = connect_database()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def table_exists(connection, table_name):
    """Return whether a table exists in the active database schema."""
    if DATABASE_ENGINE == "postgresql":
        return connection.execute(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = current_schema()
              AND table_name = ?
            """,
            (str(table_name),),
        ).fetchone() is not None
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (str(table_name),),
    ).fetchone() is not None


def _legacy_create_tables():
    """Pre-Phase-1 bootstrap retained for explicit recovery only."""
    with database_connection() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS players (
                user_id INTEGER PRIMARY KEY,
                club_viewer_id TEXT,
                display_name TEXT NOT NULL,
                -- Ordinary spending still rejects insufficient balances.
                -- A negative value is reserved for audited reversals when
                -- incorrectly granted Carats have already been spent.
                carats INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                economy_started_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                races_played INTEGER NOT NULL DEFAULT 0
                    CHECK (races_played >= 0),
                races_won INTEGER NOT NULL DEFAULT 0
                    CHECK (races_won >= 0),
                races_lost INTEGER NOT NULL DEFAULT 0
                    CHECK (races_lost >= 0),
                races_drawn INTEGER NOT NULL DEFAULT 0
                    CHECK (races_drawn >= 0)
            );


            CREATE TABLE IF NOT EXISTS carat_transactions (
                transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                balance_before INTEGER NOT NULL,
                balance_after INTEGER NOT NULL,
                reason TEXT NOT NULL,
                reference_type TEXT,
                reference_id TEXT,
                created_at TEXT NOT NULL,

                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS
                idx_carat_transactions_user
            ON carat_transactions(
                user_id,
                transaction_id DESC
            );

            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_unique_carat_reward_reference
            ON carat_transactions(
                user_id,
                reference_type,
                reference_id
            )
            WHERE
                reference_type IS NOT NULL
                AND reference_id IS NOT NULL;


            CREATE TABLE IF NOT EXISTS trainee_inventory (
                user_id INTEGER NOT NULL,
                card_id INTEGER NOT NULL,
                copies_owned INTEGER NOT NULL DEFAULT 0
                    CHECK (copies_owned >= 0),
                duplicates_spent INTEGER NOT NULL DEFAULT 0
                    CHECK (duplicates_spent >= 0),
                current_stars INTEGER NOT NULL
                    CHECK (
                        current_stars >= 1
                        AND current_stars <= 5
                    ),
                base_stars INTEGER NOT NULL
                    CHECK (
                        base_stars >= 1
                        AND base_stars <= 3
                    ),
                first_obtained_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,

                PRIMARY KEY (
                    user_id,
                    card_id
                ),

                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );


            CREATE TABLE IF NOT EXISTS support_inventory (
                user_id INTEGER NOT NULL,
                support_id INTEGER NOT NULL,
                copies_owned INTEGER NOT NULL DEFAULT 0
                    CHECK (copies_owned >= 0),
                crystal_uncaps_used INTEGER NOT NULL DEFAULT 0
                    CHECK (crystal_uncaps_used >= 0),
                first_obtained_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,

                PRIMARY KEY (
                    user_id,
                    support_id
                ),

                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );


            CREATE TABLE IF NOT EXISTS items (
                user_id INTEGER NOT NULL,
                item_key TEXT NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 0
                    CHECK (quantity >= 0),
                updated_at TEXT NOT NULL,

                PRIMARY KEY (
                    user_id,
                    item_key
                ),

                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );


            CREATE TABLE IF NOT EXISTS teams (
                user_id INTEGER NOT NULL,
                slot_number INTEGER NOT NULL
                    CHECK (
                        slot_number >= 1
                        AND slot_number <= 3
                    ),
                trainee_card_id INTEGER,
                updated_at TEXT NOT NULL,

                PRIMARY KEY (
                    user_id,
                    slot_number
                ),

                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE,

                FOREIGN KEY (
                    user_id,
                    trainee_card_id
                )
                    REFERENCES trainee_inventory(
                        user_id,
                        card_id
                    )
                    ON DELETE SET NULL
            );


            CREATE TABLE IF NOT EXISTS support_decks (
                user_id INTEGER NOT NULL,
                team_slot INTEGER NOT NULL
                    CHECK (
                        team_slot >= 1
                        AND team_slot <= 3
                    ),
                deck_slot INTEGER NOT NULL
                    CHECK (
                        deck_slot >= 1
                        AND deck_slot <= 6
                    ),
                support_id INTEGER,
                limit_break INTEGER
                    CHECK (
                        limit_break IS NULL
                        OR (
                            limit_break >= 0
                            AND limit_break <= 4
                        )
                    ),
                updated_at TEXT NOT NULL,

                PRIMARY KEY (
                    user_id,
                    team_slot,
                    deck_slot
                ),

                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE,

                FOREIGN KEY (
                    user_id,
                    support_id
                )
                    REFERENCES support_inventory(
                        user_id,
                        support_id
                    )
                    ON DELETE SET NULL
            );


            CREATE TABLE IF NOT EXISTS exchange_points (
                user_id INTEGER NOT NULL,
                gacha_type TEXT NOT NULL
                    CHECK (
                        gacha_type IN (
                            'trainee',
                            'support'
                        )
                    ),
                banner_number INTEGER NOT NULL
                    CHECK (banner_number >= 1),
                points INTEGER NOT NULL DEFAULT 0
                    CHECK (points >= 0),
                updated_at TEXT NOT NULL,

                PRIMARY KEY (
                    user_id,
                    gacha_type,
                    banner_number
                ),

                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );


            CREATE TABLE IF NOT EXISTS daily_claims (
                user_id INTEGER NOT NULL,
                data_date TEXT NOT NULL,
                fan_gain INTEGER NOT NULL,
                reward_tier TEXT NOT NULL,
                reward_data TEXT NOT NULL,
                claimed_at TEXT NOT NULL,

                PRIMARY KEY (
                    user_id,
                    data_date
                ),

                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );


            CREATE TABLE IF NOT EXISTS reward_history (
                reward_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                reward_type TEXT NOT NULL,
                reward_key TEXT NOT NULL,
                reward_data TEXT,
                granted_at TEXT NOT NULL,

                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE,

                UNIQUE (
                    user_id,
                    reward_type,
                    reward_key
                )
            );


            CREATE TABLE IF NOT EXISTS challenges (
                challenge_id INTEGER PRIMARY KEY AUTOINCREMENT,
                challenger_id INTEGER NOT NULL,
                opponent_id INTEGER NOT NULL,
                wager INTEGER NOT NULL DEFAULT 0
                    CHECK (wager >= 0),
                challenge_type TEXT NOT NULL DEFAULT 'race',
                practice_surface TEXT,
                practice_distance INTEGER,
                practice_venue TEXT,
                status TEXT NOT NULL
                    CHECK (
                        status IN (
                            'pending',
                            'accepted',
                            'declined',
                            'cancelled',
                            'expired',
                            'completed'
                        )
                    ),
                created_at TEXT NOT NULL,
                expires_at TEXT,
                resolved_at TEXT,

                FOREIGN KEY (challenger_id)
                    REFERENCES players(user_id),

                FOREIGN KEY (opponent_id)
                    REFERENCES players(user_id),

                CHECK (
                    challenger_id != opponent_id
                )
            );


            CREATE TABLE IF NOT EXISTS races (
                race_id INTEGER PRIMARY KEY AUTOINCREMENT,
                challenge_id INTEGER,
                player_one_id INTEGER NOT NULL,
                player_two_id INTEGER NOT NULL,
                winner_id INTEGER,
                wager INTEGER NOT NULL DEFAULT 0
                    CHECK (wager >= 0),
                surface TEXT,
                venue TEXT,
                distance_category TEXT,
                distance_meters INTEGER,
                race_data TEXT,
                status TEXT NOT NULL
                    CHECK (
                        status IN (
                            'preparing',
                            'active',
                            'completed',
                            'cancelled'
                        )
                    ),
                started_at TEXT,
                completed_at TEXT,

                FOREIGN KEY (challenge_id)
                    REFERENCES challenges(challenge_id),

                FOREIGN KEY (player_one_id)
                    REFERENCES players(user_id),

                FOREIGN KEY (player_two_id)
                    REFERENCES players(user_id),

                FOREIGN KEY (winner_id)
                    REFERENCES players(user_id)
            );
            """)


def column_exists(connection, table_name, column_name):
    if DATABASE_ENGINE == "postgresql":
        return connection.execute(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = ?
              AND column_name = ?
            """,
            (str(table_name), str(column_name)),
        ).fetchone() is not None
    rows = connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    return any(row["name"] == column_name for row in rows)


def _legacy_run_migrations():
    """Pre-Phase-1 ALTER routine retained for explicit recovery only."""
    with database_connection() as connection:
        if not column_exists(connection, "trainee_inventory", "duplicates_spent"):
            connection.execute("""
                ALTER TABLE trainee_inventory
                ADD COLUMN duplicates_spent INTEGER
                NOT NULL DEFAULT 0
                CHECK (duplicates_spent >= 0)
                """)
        cached_columns = {
            "cached_speed": "INTEGER NOT NULL DEFAULT 0",
            "cached_stamina": "INTEGER NOT NULL DEFAULT 0",
            "cached_power": "INTEGER NOT NULL DEFAULT 0",
            "cached_guts": "INTEGER NOT NULL DEFAULT 0",
            "cached_wit": "INTEGER NOT NULL DEFAULT 0",
        }
        for column_name, definition in cached_columns.items():
            if not column_exists(connection, "teams", column_name):
                connection.execute(f"""
                    ALTER TABLE teams
                    ADD COLUMN {column_name}
                    {definition}
                    """)
        if not column_exists(connection, "players", "last_viewer_id"):
            connection.execute("""
                ALTER TABLE players
                ADD COLUMN last_viewer_id TEXT
                """)
            # Preserve the identity of every account
            # that is currently linked.
            connection.execute("""
                UPDATE players
                SET last_viewer_id = club_viewer_id
                WHERE
                    club_viewer_id IS NOT NULL
                    AND last_viewer_id IS NULL
                """)
        if not column_exists(connection, "challenges", "challenge_type"):
            connection.execute("""
                ALTER TABLE challenges
                ADD COLUMN challenge_type TEXT
                NOT NULL DEFAULT 'race'
                """)
        if not column_exists(connection, "challenges", "practice_surface"):
            connection.execute("""
                ALTER TABLE challenges
                ADD COLUMN practice_surface TEXT
                """)
        if not column_exists(connection, "challenges", "practice_distance"):
            connection.execute("""
                ALTER TABLE challenges
                ADD COLUMN practice_distance INTEGER
                """)
        if not column_exists(connection, "challenges", "practice_venue"):
            connection.execute("""
                ALTER TABLE challenges
                ADD COLUMN practice_venue TEXT
                """)
        if not column_exists(connection, "races", "venue"):
            connection.execute("""
                ALTER TABLE races
                ADD COLUMN venue TEXT
                """)
        league_challenge_columns = {
            "league_month": "TEXT",
            "league_series_id": "INTEGER",
            "league_game_number": "INTEGER",
            "league_challenger_game_number": "INTEGER",
            "league_opponent_game_number": "INTEGER",
        }
        for column_name, definition in league_challenge_columns.items():
            if not column_exists(connection, "challenges", column_name):
                connection.execute(f"""
                    ALTER TABLE challenges
                    ADD COLUMN {column_name} {definition}
                    """)
        player_league_columns = {
            "tournament_games": "INTEGER NOT NULL DEFAULT 0",
            "tournament_wins": "INTEGER NOT NULL DEFAULT 0",
            "tournament_losses": "INTEGER NOT NULL DEFAULT 0",
            "championships": "INTEGER NOT NULL DEFAULT 0",
        }
        for column_name, definition in player_league_columns.items():
            if not column_exists(connection, "players", column_name):
                connection.execute(f"""
                    ALTER TABLE players
                    ADD COLUMN {column_name} {definition}
                    """)


def initialize_database():
    if DATABASE_ENGINE == "postgresql":
        if not DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL is required when UMACLUB_DATABASE_ENGINE=postgresql."
            )
        version = apply_postgresql_migrations(DATABASE_URL)
        print(f"[GAME DATABASE] Ready: PostgreSQL (schema v{version})")
        return version
    connection = connect_database()
    try:
        version = apply_schema_migrations(connection)
    finally:
        connection.close()
    print(f"[GAME DATABASE] Ready: {DATABASE_PATH} (schema v{version})")
    return version


if __name__ == "__main__":
    initialize_database()


def initialize_extended_feature_tables():
    if DATABASE_ENGINE == "postgresql":
        return
    with database_connection() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS pal_support_allocations (
                user_id INTEGER NOT NULL, team_slot INTEGER NOT NULL, deck_slot INTEGER NOT NULL,
                support_id INTEGER NOT NULL, speed INTEGER NOT NULL DEFAULT 0, stamina INTEGER NOT NULL DEFAULT 0,
                power INTEGER NOT NULL DEFAULT 0, guts INTEGER NOT NULL DEFAULT 0, wit INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL, PRIMARY KEY (user_id, team_slot, deck_slot)
            );
            CREATE TABLE IF NOT EXISTS raid_rotation (week_key TEXT PRIMARY KEY, boss_id TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS world_boss_rotation (month_key TEXT PRIMARY KEY, boss_id TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS raid_attempts (user_id INTEGER NOT NULL, raid_date TEXT NOT NULL, attempts_used INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, raid_date));
            CREATE TABLE IF NOT EXISTS raid_first_clears (user_id INTEGER NOT NULL, boss_id TEXT NOT NULL, cleared_at TEXT NOT NULL, PRIMARY KEY (user_id, boss_id));
            CREATE TABLE IF NOT EXISTS player_titles (user_id INTEGER NOT NULL, title_key TEXT NOT NULL, display_name TEXT NOT NULL, image_filename TEXT, unlock_requirement TEXT, unlocked_at TEXT NOT NULL, PRIMARY KEY (user_id, title_key));
            CREATE TABLE IF NOT EXISTS equipped_titles (user_id INTEGER PRIMARY KEY, title_key TEXT, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS bot_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                updated_by INTEGER
            );
            """)
        connection.execute("""
            INSERT INTO player_titles (
                user_id,
                title_key,
                display_name,
                image_filename,
                unlocked_at
            )
            SELECT
                user_id,
                'shatterer_of_the_37-year_record',
                display_name,
                image_filename,
                unlocked_at
            FROM player_titles
            WHERE title_key = 'shatterer_37_year_record'
            ON CONFLICT (user_id, title_key)
            DO UPDATE SET
                display_name = excluded.display_name,
                image_filename = COALESCE(
                    excluded.image_filename,
                    player_titles.image_filename
                ),
                unlocked_at = MIN(
                    player_titles.unlocked_at,
                    excluded.unlocked_at
                )
            """)
        connection.execute("""
            UPDATE equipped_titles
            SET title_key = 'shatterer_of_the_37-year_record'
            WHERE title_key = 'shatterer_37_year_record'
            """)
        connection.execute("""
            DELETE FROM player_titles
            WHERE title_key = 'shatterer_37_year_record'
            """)
        connection.execute("""
            UPDATE player_titles
            SET unlock_requirement = COALESCE(
                unlock_requirement,
                'Clear the Weekly Raid against Dicta Striker.'
            )
            WHERE title_key = 'shatterer_of_the_37-year_record'
            """)
        title_migrations = (
            (
                "a_princesss_first_crown",
                "the_princess_in_pandoras_box",
                "The Princess in Pandora's Box",
                "Defeat Kawakami Princess's 2006 Japanese Oaks Legend using "
                "Fusaichi Pandora.",
            ),
            (
                "the_strongest_generation_rewritten",
                "the_road_past_the_cafe",
                "The Road Past the Cafe",
                "Defeat Manhattan Cafe's 2001 Kikuka Sho Legend using "
                "Jungle Pocket or Dantsu Flame.",
            ),
            (
                "monster_of_local_racing",
                "the_monster_of_local_racing",
                "The Monster of Local Racing",
                "Clear the Weekly Raid against Haiseiko.",
            ),
        )
        for old_key, new_key, display_name, requirement in title_migrations:
            connection.execute(
                """
                INSERT INTO player_titles (
                    user_id,
                    title_key,
                    display_name,
                    image_filename,
                    unlock_requirement,
                    unlocked_at
                )
                SELECT
                    user_id,
                    ?,
                    ?,
                    ?,
                    ?,
                    unlocked_at
                FROM player_titles
                WHERE title_key = ?
                ON CONFLICT (user_id, title_key)
                DO UPDATE SET
                    display_name = excluded.display_name,
                    image_filename = excluded.image_filename,
                    unlock_requirement = COALESCE(
                        player_titles.unlock_requirement,
                        excluded.unlock_requirement
                    ),
                    unlocked_at = MIN(
                        player_titles.unlocked_at,
                        excluded.unlocked_at
                    )
                """,
                (
                    new_key,
                    display_name,
                    f"{display_name}.png",
                    requirement,
                    old_key,
                ),
            )
            connection.execute(
                """
                UPDATE equipped_titles
                SET title_key = ?
                WHERE title_key = ?
                """,
                (new_key, old_key),
            )
            connection.execute(
                "DELETE FROM player_titles WHERE title_key = ?",
                (old_key,),
            )
        connection.execute("""
            UPDATE player_titles
            SET image_filename = 'Monster of Local Racing.png'
            WHERE title_key = 'the_monster_of_local_racing'
            """)
