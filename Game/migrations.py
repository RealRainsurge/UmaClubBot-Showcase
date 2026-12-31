"""Numbered, checksummed, transactional database migrations."""

import hashlib
import inspect
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from .migration_sql import (
    SQLITE_BASELINE_SQL,
    SQLITE_CLUB_STATE_SQL,
    SQLITE_CLUB_SNAPSHOT_MIGRATIONS_SQL,
    SQLITE_CLUB_ONBOARDING_STATE_SQL,
    SQLITE_HISTORICAL_ONBOARDING_REWARDS_SQL,
    SQLITE_DISPLAYED_SUPPORT_CARDS_SQL,
    SQLITE_GAME_COMMAND_CHANNEL_SQL,
    SQLITE_CLUB_REWARD_MARKERS_SQL,
    SQLITE_CLUB_POLICY_SQL,
    SQLITE_CLUB_VERIFICATION_SQL,
    SQLITE_MULTI_CLUB_CORE_SQL,
    SQLITE_PHASE4_LEGACY_COMPLETENESS_SQL,
    SQLITE_PROVIDER_ARCHIVE_ALERTS_SQL,
    SQLITE_STAR_PIECES_SQL,
    SQLITE_UMA_MOE_PROVIDER_SQL,
    SQLITE_URA_REPORT_DELIVERY_SQL,
    SQLITE_WARNING_ZONE_MODE_SQL,
)


LEGACY_CLUB_ID = 1


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str
    apply_extra: object = None

    @property
    def checksum(self):
        extra_source = ""
        if self.apply_extra is not None:
            extra_source = inspect.getsource(self.apply_extra)
        material = (
            f"{self.version}:{self.name}\n{self.sql}\n{extra_source}"
        ).encode("utf-8")
        return hashlib.sha256(material).hexdigest()


def _utc_now_string():
    return datetime.now(timezone.utc).isoformat()


def _execute_script(connection, script):
    """Execute a SQL script without sqlite3.executescript's implicit commit."""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            if statement.strip():
                connection.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError("Migration SQL ended with an incomplete statement.")


def _table_exists(connection, table_name):
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone() is not None


def _column_exists(connection, table_name, column_name):
    rows = connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    return any(row[1] == column_name for row in rows)


def _add_column(connection, table_name, column_name, definition):
    if not _column_exists(connection, table_name, column_name):
        connection.execute(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}"
        )


def _replace_table(connection, table_name, create_sql, copy_sql):
    old_name = f"{table_name}__before_phase1"
    connection.execute(f"ALTER TABLE {table_name} RENAME TO {old_name}")
    connection.execute(create_sql)
    connection.execute(copy_sql.format(old_table=old_name))
    connection.execute(f"DROP TABLE {old_name}")


def _apply_two_held_item_slots(connection):
    if not _table_exists(connection, "trainee_held_items"):
        return
    if _column_exists(connection, "trainee_held_items", "slot_number"):
        return
    _replace_table(
        connection,
        "trainee_held_items",
        """
        CREATE TABLE trainee_held_items (
            user_id INTEGER NOT NULL,
            card_id INTEGER NOT NULL,
            item_key TEXT NOT NULL,
            item_data TEXT,
            equipped_at TEXT NOT NULL,
            slot_number INTEGER NOT NULL DEFAULT 1
                CHECK (slot_number BETWEEN 1 AND 2),
            PRIMARY KEY (user_id, card_id, slot_number)
        )
        """,
        """
        INSERT INTO trainee_held_items (
            user_id, card_id, item_key, item_data, equipped_at, slot_number
        )
        SELECT user_id, card_id, item_key, item_data, equipped_at, 1
        FROM {old_table}
        """,
    )


def _apply_historical_title_corrections(connection):
    """Keep already-earned Legend titles aligned with corrected history data."""
    if not _table_exists(connection, "player_titles"):
        return

    autumn_requirement = (
        "Defeat Special Week's 1999 Tenno Sho (Autumn) Legend using "
        "Seiun Sky, King Halo, Tsurumaru Tsuyoshi, Mejiro Bright, or Stay Gold."
    )
    ticket_requirement = (
        "Defeat Nice Nature's 1994 Takamatsunomiya Hai Legend using Winning Ticket."
    )

    connection.execute(
        """
        UPDATE player_titles
        SET unlock_requirement = ?
        WHERE title_key = 'the_autumn_crown_for_japan'
        """,
        (autumn_requirement,),
    )
    # Preserve an already-issued corrected copy if a user somehow owns both
    # keys, then rename the legacy title without violating the composite key.
    connection.execute(
        """
        DELETE FROM player_titles
        WHERE title_key = 'a_ticket_past_the_supporting_cast'
        AND EXISTS (
            SELECT 1
            FROM player_titles AS legacy
            WHERE legacy.user_id = player_titles.user_id
              AND legacy.title_key = 'the_supporting_star_takes_center_stage'
        )
        """
    )
    connection.execute(
        """
        DELETE FROM player_titles
        WHERE title_key IN (
            'the_supporting_star_takes_center_stage',
            'a_ticket_past_the_supporting_cast'
        )
        AND EXISTS (
            SELECT 1
            FROM player_titles AS corrected
            WHERE corrected.user_id = player_titles.user_id
              AND corrected.title_key = 'a_ticket_past_the_support_cast'
        )
        """
    )
    connection.execute(
        """
        UPDATE player_titles
        SET
            title_key = 'a_ticket_past_the_support_cast',
            display_name = 'A Ticket Past the Support Cast',
            image_filename = 'A Ticket Past the Support Cast.png',
            unlock_requirement = ?
        WHERE title_key IN (
            'the_supporting_star_takes_center_stage',
            'a_ticket_past_the_supporting_cast'
        )
        """,
        (ticket_requirement,),
    )
    if _table_exists(connection, "equipped_titles"):
        connection.execute(
            """
            UPDATE equipped_titles
            SET title_key = 'a_ticket_past_the_support_cast'
            WHERE title_key IN (
                'the_supporting_star_takes_center_stage',
                'a_ticket_past_the_supporting_cast'
            )
            """
        )


def _scope_ura_tables(connection):
    _replace_table(
        connection,
        "ura_seasons",
        """
        CREATE TABLE ura_seasons (
            club_id INTEGER NOT NULL DEFAULT 1 REFERENCES clubs(club_id),
            month_key TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'regular_season',
            started_at TEXT NOT NULL,
            suspended_at TEXT,
            regular_finalized_at TEXT,
            tournament_created_at TEXT,
            completed_at TEXT,
            champion_id INTEGER,
            tournament_cancelled INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (club_id, month_key)
        )
        """,
        """
        INSERT INTO ura_seasons (
            club_id, month_key, status, started_at, suspended_at,
            regular_finalized_at, tournament_created_at, completed_at,
            champion_id, tournament_cancelled
        )
        SELECT 1, month_key, status, started_at, suspended_at,
               regular_finalized_at, tournament_created_at, completed_at,
               champion_id, tournament_cancelled
        FROM {old_table}
        """,
    )
    _replace_table(
        connection,
        "ura_participants",
        """
        CREATE TABLE ura_participants (
            club_id INTEGER NOT NULL DEFAULT 1,
            month_key TEXT NOT NULL,
            user_id INTEGER NOT NULL REFERENCES players(user_id),
            wins INTEGER NOT NULL DEFAULT 0,
            losses INTEGER NOT NULL DEFAULT 0,
            distance_total REAL NOT NULL DEFAULT 0,
            turn_total INTEGER NOT NULL DEFAULT 0,
            current_streak INTEGER NOT NULL DEFAULT 0,
            seed INTEGER,
            joined_at TEXT NOT NULL,
            PRIMARY KEY (club_id, month_key, user_id),
            FOREIGN KEY (club_id, month_key)
                REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
        )
        """,
        """
        INSERT INTO ura_participants (
            club_id, month_key, user_id, wins, losses, distance_total,
            turn_total, current_streak, seed, joined_at
        )
        SELECT 1, month_key, user_id, wins, losses, distance_total,
               turn_total, current_streak, seed, joined_at
        FROM {old_table}
        """,
    )
    _replace_table(
        connection,
        "ura_games",
        """
        CREATE TABLE ura_games (
            club_id INTEGER NOT NULL DEFAULT 1,
            race_id INTEGER NOT NULL,
            month_key TEXT NOT NULL,
            game_type TEXT NOT NULL,
            series_id INTEGER,
            player_one_id INTEGER NOT NULL,
            player_two_id INTEGER NOT NULL,
            winner_id INTEGER NOT NULL,
            player_one_game_number INTEGER,
            player_two_game_number INTEGER,
            metrics_json TEXT,
            completed_at TEXT NOT NULL,
            PRIMARY KEY (club_id, race_id),
            FOREIGN KEY (club_id, month_key)
                REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
        )
        """,
        """
        INSERT INTO ura_games (
            club_id, race_id, month_key, game_type, series_id,
            player_one_id, player_two_id, winner_id,
            player_one_game_number, player_two_game_number,
            metrics_json, completed_at
        )
        SELECT 1, race_id, month_key, game_type, series_id,
               player_one_id, player_two_id, winner_id,
               player_one_game_number, player_two_game_number,
               metrics_json, completed_at
        FROM {old_table}
        """,
    )
    _replace_table(
        connection,
        "ura_series",
        """
        CREATE TABLE ura_series (
            series_id INTEGER PRIMARY KEY AUTOINCREMENT,
            club_id INTEGER NOT NULL DEFAULT 1,
            month_key TEXT NOT NULL,
            round_key TEXT NOT NULL,
            bracket_slot INTEGER NOT NULL,
            player_one_id INTEGER NOT NULL,
            player_two_id INTEGER NOT NULL,
            player_one_seed INTEGER NOT NULL,
            player_two_seed INTEGER NOT NULL,
            player_one_wins INTEGER NOT NULL DEFAULT 0,
            player_two_wins INTEGER NOT NULL DEFAULT 0,
            player_one_present INTEGER NOT NULL DEFAULT 0,
            player_two_present INTEGER NOT NULL DEFAULT 0,
            winner_id INTEGER,
            status TEXT NOT NULL DEFAULT 'active',
            snapshot_one_json TEXT,
            snapshot_two_json TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE (club_id, month_key, round_key, bracket_slot),
            FOREIGN KEY (club_id, month_key)
                REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
        )
        """,
        """
        INSERT INTO ura_series (
            series_id, club_id, month_key, round_key, bracket_slot,
            player_one_id, player_two_id, player_one_seed, player_two_seed,
            player_one_wins, player_two_wins, player_one_present,
            player_two_present, winner_id, status, snapshot_one_json,
            snapshot_two_json, created_at, completed_at
        )
        SELECT series_id, 1, month_key, round_key, bracket_slot,
               player_one_id, player_two_id, player_one_seed, player_two_seed,
               player_one_wins, player_two_wins, player_one_present,
               player_two_present, winner_id, status, snapshot_one_json,
               snapshot_two_json, created_at, completed_at
        FROM {old_table}
        """,
    )
    _replace_table(
        connection,
        "ura_nonresponses",
        """
        CREATE TABLE ura_nonresponses (
            club_id INTEGER NOT NULL DEFAULT 1,
            challenge_id INTEGER NOT NULL,
            month_key TEXT NOT NULL,
            series_id INTEGER NOT NULL,
            challenger_id INTEGER NOT NULL,
            opponent_id INTEGER NOT NULL,
            expired_at TEXT NOT NULL,
            PRIMARY KEY (club_id, challenge_id),
            FOREIGN KEY (club_id, month_key)
                REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
        )
        """,
        """
        INSERT INTO ura_nonresponses (
            club_id, challenge_id, month_key, series_id,
            challenger_id, opponent_id, expired_at
        )
        SELECT 1, challenge_id, month_key, series_id,
               challenger_id, opponent_id, expired_at
        FROM {old_table}
        """,
    )
    _replace_table(
        connection,
        "ura_rewards",
        """
        CREATE TABLE ura_rewards (
            club_id INTEGER NOT NULL DEFAULT 1,
            month_key TEXT NOT NULL,
            user_id INTEGER NOT NULL REFERENCES players(user_id),
            reward_key TEXT NOT NULL,
            amount INTEGER NOT NULL DEFAULT 0,
            granted_at TEXT NOT NULL,
            PRIMARY KEY (club_id, month_key, user_id, reward_key),
            FOREIGN KEY (club_id, month_key)
                REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
        )
        """,
        """
        INSERT INTO ura_rewards (
            club_id, month_key, user_id, reward_key, amount, granted_at
        )
        SELECT 1, month_key, user_id, reward_key, amount, granted_at
        FROM {old_table}
        """,
    )
    _replace_table(
        connection,
        "ura_reports",
        """
        CREATE TABLE ura_reports (
            club_id INTEGER NOT NULL DEFAULT 1,
            report_key TEXT NOT NULL,
            month_key TEXT NOT NULL,
            report_type TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            posted_at TEXT,
            PRIMARY KEY (club_id, report_key),
            FOREIGN KEY (club_id, month_key)
                REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
        )
        """,
        """
        INSERT INTO ura_reports (
            club_id, report_key, month_key, report_type,
            content, created_at, posted_at
        )
        SELECT 1, report_key, month_key, report_type,
               content, created_at, posted_at
        FROM {old_table}
        """,
    )
    _replace_table(
        connection,
        "ura_uma_stats",
        """
        CREATE TABLE ura_uma_stats (
            club_id INTEGER NOT NULL DEFAULT 1,
            month_key TEXT NOT NULL,
            stage TEXT NOT NULL,
            user_id INTEGER NOT NULL REFERENCES players(user_id),
            trainee_card_id INTEGER NOT NULL,
            display_name TEXT NOT NULL,
            appearances INTEGER NOT NULL DEFAULT 0,
            individual_wins INTEGER NOT NULL DEFAULT 0,
            finish_total REAL NOT NULL DEFAULT 0,
            distance_total REAL NOT NULL DEFAULT 0,
            turn_total INTEGER NOT NULL DEFAULT 0,
            push_impact INTEGER NOT NULL DEFAULT 0,
            successful_actions INTEGER NOT NULL DEFAULT 0,
            comeback_wins INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (club_id, month_key, stage, user_id, trainee_card_id),
            FOREIGN KEY (club_id, month_key)
                REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
        )
        """,
        """
        INSERT INTO ura_uma_stats (
            club_id, month_key, stage, user_id, trainee_card_id, display_name,
            appearances, individual_wins, finish_total, distance_total,
            turn_total, push_impact, successful_actions, comeback_wins
        )
        SELECT 1, month_key, stage, user_id, trainee_card_id, display_name,
               appearances, individual_wins, finish_total, distance_total,
               turn_total, push_impact, successful_actions, comeback_wins
        FROM {old_table}
        """,
    )
    connection.execute(
        "CREATE INDEX idx_ura_games_month "
        "ON ura_games(club_id, month_key, game_type)"
    )
    connection.execute(
        "CREATE INDEX idx_ura_series_month_round "
        "ON ura_series(club_id, month_key, round_key, bracket_slot)"
    )


def _apply_multi_club_extra(connection):
    now = _utc_now_string()
    connection.execute(
        """
        INSERT OR IGNORE INTO clubs (
            club_id, club_name, status, created_at, updated_at
        ) VALUES (?, 'Legacy club awaiting verification',
                  'migration_pending', ?, ?)
        """,
        (LEGACY_CLUB_ID, now, now),
    )

    _add_column(connection, "challenges", "club_id", "INTEGER NOT NULL DEFAULT 1")
    _add_column(connection, "races", "club_id", "INTEGER NOT NULL DEFAULT 1")
    _add_column(
        connection,
        "processed_reward_reports",
        "source_club_id",
        "INTEGER NOT NULL DEFAULT 1",
    )
    _add_column(
        connection,
        "daily_claims",
        "source_club_id",
        "INTEGER NOT NULL DEFAULT 1",
    )
    _add_column(connection, "daily_claims", "source_period_key", "TEXT")
    _add_column(connection, "reward_history", "source_club_id", "INTEGER")
    _add_column(connection, "reward_history", "source_period_key", "TEXT")
    _add_column(connection, "carat_transactions", "source_club_id", "INTEGER")
    _add_column(connection, "carat_transactions", "source_period_key", "TEXT")
    _add_column(
        connection,
        "outing_fan_exchange",
        "source_club_id",
        "INTEGER NOT NULL DEFAULT 1",
    )

    connection.execute(
        "CREATE INDEX idx_challenges_club_status "
        "ON challenges(club_id, status, created_at)"
    )
    connection.execute(
        "CREATE INDEX idx_races_club_status "
        "ON races(club_id, status, started_at)"
    )

    connection.execute(
        """
        INSERT OR IGNORE INTO trainer_links (
            user_id, viewer_id, linked_at, unlinked_at
        )
        SELECT user_id, COALESCE(last_viewer_id, club_viewer_id),
               COALESCE(created_at, ?),
               CASE WHEN club_viewer_id IS NULL THEN COALESCE(updated_at, ?)
                    ELSE NULL END
        FROM players
        WHERE COALESCE(last_viewer_id, club_viewer_id) IS NOT NULL
        """,
        (now, now),
    )
    connection.execute(
        """
        INSERT OR IGNORE INTO club_memberships (
            club_id, viewer_id, trainer_name, joined_at, last_synced_at
        )
        SELECT ?, club_viewer_id, display_name, COALESCE(created_at, ?), ?
        FROM players
        WHERE club_viewer_id IS NOT NULL
        """,
        (LEGACY_CLUB_ID, now, now),
    )

    _scope_ura_tables(connection)


def _grant_migrated_star_pieces(
    connection,
    *,
    user_id,
    card_id,
    amount,
    reason,
    reference_type,
    reference_id,
    now,
):
    amount = int(amount)
    if amount <= 0:
        return 0
    row = connection.execute(
        """
        SELECT quantity
        FROM trainee_star_pieces
        WHERE user_id = ? AND card_id = ?
        """,
        (int(user_id), int(card_id)),
    ).fetchone()
    balance_before = int(row[0]) if row is not None else 0
    balance_after = balance_before + amount
    connection.execute(
        """
        INSERT INTO trainee_star_pieces (
            user_id, card_id, quantity, updated_at
        ) VALUES (?, ?, ?, ?)
        ON CONFLICT (user_id, card_id)
        DO UPDATE SET
            quantity = excluded.quantity,
            updated_at = excluded.updated_at
        """,
        (int(user_id), int(card_id), balance_after, now),
    )
    connection.execute(
        """
        INSERT INTO star_piece_transactions (
            user_id, card_id, amount, balance_before, balance_after,
            reason, reference_type, reference_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(user_id),
            int(card_id),
            amount,
            balance_before,
            balance_after,
            str(reason),
            str(reference_type),
            str(reference_id),
            now,
        ),
    )
    return amount


def _apply_star_piece_conversion(connection):
    """Convert reconstructable legacy rewards without double-paying upgrades."""
    now = _utc_now_string()
    summary = {
        "legacy_duplicate_pieces": 0,
        "daily_legend_pieces": 0,
        "secret_legend_pieces": 0,
    }
    duplicate_piece_values = {1: 5, 2: 10, 3: 60}
    inventory_rows = connection.execute(
        """
        SELECT
            user_id,
            card_id,
            copies_owned,
            duplicates_spent,
            base_stars
        FROM trainee_inventory
        """
    ).fetchall()
    for row in inventory_rows:
        unspent_duplicates = max(0, int(row[2]) - 1 - int(row[3]))
        amount = unspent_duplicates * duplicate_piece_values[int(row[4])]
        summary["legacy_duplicate_pieces"] += _grant_migrated_star_pieces(
            connection,
            user_id=row[0],
            card_id=row[1],
            amount=amount,
            reason="Legacy unspent duplicate conversion",
            reference_type="legacy_duplicate_conversion",
            reference_id=str(row[1]),
            now=now,
        )

    # A single stored copy now represents ownership. Previously spent copies
    # already produced their Star level, which is deliberately preserved.
    connection.execute(
        """
        UPDATE trainee_inventory
        SET copies_owned = 1, duplicates_spent = 0, updated_at = ?
        """,
        (now,),
    )

    daily_rows = connection.execute(
        """
        SELECT progress.user_id, progress.legend_date, rotation.card_id
        FROM daily_legend_progress AS progress
        JOIN daily_legend_rotation AS rotation
          ON rotation.legend_date = progress.legend_date
        WHERE progress.reward_claimed = 1
        """
    ).fetchall()
    for row in daily_rows:
        summary["daily_legend_pieces"] += _grant_migrated_star_pieces(
            connection,
            user_id=row[0],
            card_id=row[2],
            amount=10,
            reason="Retroactive Daily Legend clear",
            reference_type="daily_legend_clear",
            reference_id=str(row[1]),
            now=now,
        )

    secret_rows = connection.execute(
        """
        SELECT user_id, legend_card_id, challenger_char_id
        FROM legend_matchup_clears
        """
    ).fetchall()
    for row in secret_rows:
        summary["secret_legend_pieces"] += _grant_migrated_star_pieces(
            connection,
            user_id=row[0],
            card_id=row[1],
            amount=15,
            reason="Retroactive Secret Legend first clear",
            reference_type="legend_matchup_first_clear",
            reference_id=f"{row[1]}:{row[2]}",
            now=now,
        )

    connection.execute(
        """
        INSERT INTO data_migration_log (
            migration_key, summary_json, applied_at
        ) VALUES (?, ?, ?)
        """,
        (
            "legacy_trainee_copies_to_star_pieces_v1",
            json.dumps(summary, sort_keys=True),
            now,
        ),
    )


def _adjust_corrected_star_pieces(
    connection,
    *,
    user_id,
    card_id,
    amount,
    reason,
    reference_id,
    now,
):
    amount = int(amount)
    if amount == 0:
        return 0
    row = connection.execute(
        """
        SELECT quantity
        FROM trainee_star_pieces
        WHERE user_id = ? AND card_id = ?
        """,
        (int(user_id), int(card_id)),
    ).fetchone()
    balance_before = int(row[0]) if row is not None else 0
    balance_after = balance_before + amount
    if balance_after < 0:
        raise RuntimeError(
            "The Star Piece correction would create a negative balance for "
            f"user {user_id}, trainee {card_id}."
        )
    connection.execute(
        """
        INSERT INTO trainee_star_pieces (
            user_id, card_id, quantity, updated_at
        ) VALUES (?, ?, ?, ?)
        ON CONFLICT (user_id, card_id)
        DO UPDATE SET quantity = excluded.quantity, updated_at = excluded.updated_at
        """,
        (int(user_id), int(card_id), balance_after, now),
    )
    connection.execute(
        """
        INSERT INTO star_piece_transactions (
            user_id, card_id, amount, balance_before, balance_after,
            reason, reference_type, reference_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'star_piece_rules_correction', ?, ?)
        """,
        (
            int(user_id),
            int(card_id),
            amount,
            balance_before,
            balance_after,
            str(reason),
            str(reference_id),
            now,
        ),
    )
    return amount


def _apply_star_piece_acquisition_correction(connection):
    """Repair acquisitions recorded before all pulls awarded Star Pieces."""
    from gacha.gacha_banners import get_banner
    from gacha.gacha_engine import get_pickup_ids

    now = _utc_now_string()
    piece_values = {1: 5, 2: 10, 3: 60}
    summary = {
        "corrected_pull_rows": 0,
        "pull_piece_delta": 0,
        "unrecorded_first_acquisition_pieces": 0,
        "exchange_piece_delta": 0,
    }

    first_acquisitions_in_history = set()
    pull_rows = connection.execute(
        """
        SELECT pull_id, user_id, banner_number, card_id, rarity,
               is_spotlight, was_duplicate, star_pieces_awarded
        FROM gacha_pull_history
        WHERE gacha_type = 'trainee'
        ORDER BY pull_id
        """
    ).fetchall()
    for row in pull_rows:
        pull_id = int(row[0])
        user_id = int(row[1])
        banner_number = int(row[2])
        card_id = int(row[3])
        rarity = int(row[4])
        if not bool(row[6]):
            first_acquisitions_in_history.add((user_id, card_id))
        banner = get_banner("trainee", banner_number)
        is_spotlight = bool(
            banner is not None and card_id in get_pickup_ids(banner)
        )
        expected = 90 if rarity == 3 and is_spotlight else piece_values[rarity]
        previous = int(row[7])
        delta = expected - previous
        if delta:
            summary["pull_piece_delta"] += _adjust_corrected_star_pieces(
                connection,
                user_id=user_id,
                card_id=card_id,
                amount=delta,
                reason="Corrected historical trainee pull reward",
                reference_id=f"gacha-pull:{pull_id}",
                now=now,
            )
        if delta or bool(row[5]) != is_spotlight:
            summary["corrected_pull_rows"] += 1
            connection.execute(
                """
                UPDATE gacha_pull_history
                SET is_spotlight = ?, star_pieces_awarded = ?
                WHERE pull_id = ?
                """,
                (int(is_spotlight), expected, pull_id),
            )

    inventory_rows = connection.execute(
        """
        SELECT user_id, card_id, base_stars
        FROM trainee_inventory
        ORDER BY user_id, card_id
        """
    ).fetchall()
    for row in inventory_rows:
        user_id = int(row[0])
        card_id = int(row[1])
        if (user_id, card_id) in first_acquisitions_in_history:
            continue
        amount = piece_values[int(row[2])]
        summary["unrecorded_first_acquisition_pieces"] += (
            _adjust_corrected_star_pieces(
                connection,
                user_id=user_id,
                card_id=card_id,
                amount=amount,
                reason="Retroactive first trainee acquisition reward",
                reference_id=f"first-acquisition:{user_id}:{card_id}",
                now=now,
            )
        )

    exchange_rows = connection.execute(
        """
        SELECT transaction_id, user_id, card_id, amount
        FROM star_piece_transactions
        WHERE reference_id LIKE 'exchange:%'
          AND reference_type = 'trainee_acquisition'
          AND amount < 90
        ORDER BY transaction_id
        """
    ).fetchall()
    for row in exchange_rows:
        delta = 90 - int(row[3])
        summary["exchange_piece_delta"] += _adjust_corrected_star_pieces(
            connection,
            user_id=row[1],
            card_id=row[2],
            amount=delta,
            reason="Corrected permanent exchange reward",
            reference_id=f"exchange-transaction:{row[0]}",
            now=now,
        )

    connection.execute(
        """
        INSERT INTO data_migration_log (
            migration_key, summary_json, applied_at
        ) VALUES (?, ?, ?)
        """,
        (
            "star_piece_acquisition_rules_v2",
            json.dumps(summary, sort_keys=True),
            now,
        ),
    )


def _apply_enhanced_spotlight_first_acquisition_correction(connection):
    """Add the missing spotlight portion to historical enhanced first pulls."""
    from gacha.gacha_banners import get_numbered_banners
    from gacha.gacha_engine import get_pickup_ids

    migration_key = "enhanced_spotlight_first_acquisitions_v1"
    if connection.execute(
        "SELECT 1 FROM data_migration_log WHERE migration_key = ?",
        (migration_key,),
    ).fetchone() is not None:
        return

    now = _utc_now_string()
    corrected = 0
    rows = connection.execute(
        """
        SELECT inventory.user_id, inventory.card_id,
               inventory.first_obtained_at
        FROM trainee_inventory AS inventory
        WHERE inventory.base_stars = 3
          AND NOT EXISTS (
              SELECT 1
              FROM gacha_pull_history AS history
              WHERE history.gacha_type = 'trainee'
                AND history.user_id = inventory.user_id
                AND history.card_id = inventory.card_id
                AND history.was_duplicate = 0
          )
          AND EXISTS (
              SELECT 1
              FROM star_piece_transactions AS transaction_row
              WHERE transaction_row.user_id = inventory.user_id
                AND transaction_row.reference_type =
                    'enhanced_daily_trainee_pull'
                AND transaction_row.created_at = inventory.first_obtained_at
          )
        ORDER BY inventory.user_id, inventory.card_id
        """
    ).fetchall()
    banners = get_numbered_banners("trainee")
    for user_id, card_id, obtained_at in rows:
        try:
            acquired_timestamp = datetime.fromisoformat(
                str(obtained_at).replace("Z", "+00:00")
            ).timestamp()
        except (TypeError, ValueError):
            continue
        active_banners = [
            banner
            for banner in banners
            if int(banner.get("start", 0) or 0) <= acquired_timestamp
            <= int(banner.get("end", 0) or 0)
        ]
        if not active_banners:
            continue
        active_banner = active_banners[-1]
        if int(card_id) not in get_pickup_ids(active_banner):
            continue
        _adjust_corrected_star_pieces(
            connection,
            user_id=user_id,
            card_id=card_id,
            amount=30,
            reason="Corrected historical enhanced spotlight acquisition",
            reference_id=f"enhanced-first-acquisition:{user_id}:{card_id}",
            now=now,
        )
        corrected += 1

    connection.execute(
        """
        INSERT INTO data_migration_log (
            migration_key, summary_json, applied_at
        ) VALUES (?, ?, ?)
        """,
        (
            migration_key,
            json.dumps({"corrected_rows": corrected}, sort_keys=True),
            now,
        ),
    )


def _apply_phase4_source_columns(connection):
    """Guarantee source metadata exists on every supported legacy database."""
    _add_column(
        connection,
        "outing_fan_exchange",
        "source_club_id",
        "INTEGER NOT NULL DEFAULT 1",
    )


def _apply_race_origin_columns(connection):
    """Add the Phase 6 guild origin without re-adding Phase 1 club scope."""
    for table_name in ("challenges", "races"):
        _add_column(connection, table_name, "installation_id", "INTEGER")
        _add_column(connection, table_name, "guild_id", "TEXT")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_challenges_origin_status "
        "ON challenges(club_id, guild_id, status, challenge_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_races_origin_status "
        "ON races(club_id, guild_id, status, race_id)"
    )


MIGRATIONS = (
    Migration(1, "single_club_baseline", SQLITE_BASELINE_SQL),
    Migration(
        2,
        "multi_club_foundation",
        SQLITE_MULTI_CLUB_CORE_SQL,
        _apply_multi_club_extra,
    ),
    Migration(
        3,
        "trainee_star_pieces",
        SQLITE_STAR_PIECES_SQL,
        _apply_star_piece_conversion,
    ),
    Migration(
        4,
        "star_piece_acquisition_rewards",
        "",
        _apply_star_piece_acquisition_correction,
    ),
    Migration(
        5,
        "ura_report_delivery_claims",
        SQLITE_URA_REPORT_DELIVERY_SQL,
    ),
    Migration(
        6,
        "enhanced_spotlight_first_acquisitions",
        "",
        _apply_enhanced_spotlight_first_acquisition_correction,
    ),
    Migration(
        7,
        "uma_moe_provider_cache",
        SQLITE_UMA_MOE_PROVIDER_SQL,
    ),
    Migration(
        8,
        "transactional_club_state",
        SQLITE_CLUB_STATE_SQL,
    ),
    Migration(
        9,
        "club_scoped_reward_report_markers",
        SQLITE_CLUB_REWARD_MARKERS_SQL,
    ),
    Migration(
        10,
        "phase4_club_source_hardening",
        "",
        _apply_phase4_source_columns,
    ),
    Migration(
        11,
        "phase4_legacy_state_completeness",
        SQLITE_PHASE4_LEGACY_COMPLETENESS_SQL,
    ),
    Migration(
        12,
        "club_approval_and_ownership_verification",
        SQLITE_CLUB_VERIFICATION_SQL,
    ),
    Migration(
        13,
        "optional_warning_zone",
        SQLITE_WARNING_ZONE_MODE_SQL,
    ),
    Migration(
        14,
        "club_policy_configuration",
        SQLITE_CLUB_POLICY_SQL,
    ),
    Migration(
        15,
        "club_and_guild_race_origin",
        "",
        _apply_race_origin_columns,
    ),
    Migration(
        16,
        "provider_archive_alert_delivery",
        SQLITE_PROVIDER_ARCHIVE_ALERTS_SQL,
    ),
    Migration(
        17,
        "club_snapshot_migration_receipts",
        SQLITE_CLUB_SNAPSHOT_MIGRATIONS_SQL,
    ),
    Migration(
        18,
        "displayed_support_cards",
        SQLITE_DISPLAYED_SUPPORT_CARDS_SQL,
    ),
    Migration(
        19,
        "two_held_item_slots",
        "",
        _apply_two_held_item_slots,
    ),
    Migration(
        20,
        "historical_title_corrections",
        "",
        _apply_historical_title_corrections,
    ),
    Migration(
        21,
        "separate_game_command_channel",
        SQLITE_GAME_COMMAND_CHANNEL_SQL,
    ),
    Migration(
        22,
        "club_onboarding_baseline_and_history_backfill",
        SQLITE_CLUB_ONBOARDING_STATE_SQL,
    ),
    Migration(
        23,
        "pending_historical_onboarding_rewards",
        SQLITE_HISTORICAL_ONBOARDING_REWARDS_SQL,
    ),
    Migration(24, "club_verification_applicant_claim", """
ALTER TABLE club_verification_claims ADD COLUMN applicant_discord_id TEXT;
CREATE UNIQUE INDEX club_verification_claim_applicant
ON club_verification_claims(applicant_discord_id)
WHERE applicant_discord_id IS NOT NULL;
    """),
    Migration(25, "scenario_link_notices", """
CREATE TABLE scenario_link_notices (
    notice_id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acknowledged_at TEXT,
    delivery_attempted_at TEXT,
    delivery_result TEXT
);

CREATE INDEX scenario_link_notices_pending_user
ON scenario_link_notices(user_id, acknowledged_at);
CREATE INDEX scenario_link_notices_pending_delivery
ON scenario_link_notices(created_at)
WHERE acknowledged_at IS NULL AND delivery_attempted_at IS NULL;
    """),
)


def _ensure_migration_table(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            checksum TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )


def _adopt_pre_migration_database(connection):
    if not _table_exists(connection, "players"):
        return
    row = connection.execute(
        "SELECT 1 FROM schema_migrations WHERE version = 1"
    ).fetchone()
    if row is None:
        baseline = MIGRATIONS[0]
        connection.execute(
            """
            INSERT INTO schema_migrations (
                version, name, checksum, applied_at
            ) VALUES (?, ?, ?, ?)
            """,
            (
                baseline.version,
                baseline.name,
                baseline.checksum,
                _utc_now_string(),
            ),
        )
        connection.commit()


def apply_schema_migrations(connection):
    """Bring an empty or legacy SQLite database to the latest schema."""
    _ensure_migration_table(connection)
    _adopt_pre_migration_database(connection)

    applied = {
        row[0]: (row[1], row[2])
        for row in connection.execute(
            "SELECT version, name, checksum FROM schema_migrations"
        ).fetchall()
    }
    for migration in MIGRATIONS:
        if migration.version in applied:
            name, checksum = applied[migration.version]
            if name != migration.name or checksum != migration.checksum:
                raise RuntimeError(
                    f"Migration {migration.version} does not match its "
                    "recorded checksum. Never edit an applied migration."
                )
            continue

        try:
            connection.execute("BEGIN IMMEDIATE")
            _execute_script(connection, migration.sql)
            if migration.apply_extra is not None:
                migration.apply_extra(connection)
            connection.execute(
                """
                INSERT INTO schema_migrations (
                    version, name, checksum, applied_at
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    migration.version,
                    migration.name,
                    migration.checksum,
                    _utc_now_string(),
                ),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    return MIGRATIONS[-1].version
