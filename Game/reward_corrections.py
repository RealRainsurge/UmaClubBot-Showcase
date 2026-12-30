import sqlite3
from collections import Counter, defaultdict

from . import database
from .club_state import load_historical_months, load_weekly_results
from .carat_balance import apply_carat_delta
from .database import utc_now_string
from .reward_periods import (
    monthly_period_completed_at,
    parse_timestamp,
    weekly_period_completed_at,
)

MONTHLY_REWARD_TYPES = {
    "monthly_club_tier",
    "monthly_mvp",
    "monthly_special_award",
}
WEEKLY_REWARD_TYPES = {
    "weekly_quota",
    "weekly_placement",
}
REVERSAL_REFERENCE_TYPE = "invalid_reward_reversal"


def _connect():
    connection = sqlite3.connect(database.DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _viewer_id_from_reference(reference_id):
    marker = "viewer-"
    if marker not in reference_id:
        return None
    return reference_id.rsplit(marker, 1)[1]


def _period_from_transaction(transaction):
    reference_type = str(transaction["reference_type"])
    reference_id = str(transaction["reference_id"] or "")
    parts = reference_id.split(":")
    try:
        if reference_type in MONTHLY_REWARD_TYPES and len(parts) >= 2:
            month_key = parts[1]
            return month_key, None, monthly_period_completed_at(month_key)
        if reference_type in WEEKLY_REWARD_TYPES and len(parts) >= 3:
            month_key = parts[1]
            week_key = parts[2]
            return (
                month_key,
                week_key,
                weekly_period_completed_at(month_key, week_key),
            )
    except ValueError:
        return None
    return None


def _historical_month_member_ids(historical_months, month_key):
    history = historical_months.get(month_key, {})
    return {
        str(member["viewer_id"])
        for member in history.get("members", [])
        if member.get("viewer_id") is not None
    }


def _weekly_member_ids(weekly_results, month_key, week_key):
    return {
        str(viewer_id)
        for viewer_id in weekly_results.get(month_key, {}).get(week_key, {})
    }


def _invalid_reason(
    transaction,
    launch_timestamp,
    historical_months,
    weekly_results,
):
    period = _period_from_transaction(transaction)
    if period is None:
        return None
    month_key, week_key, completed_at = period
    if completed_at < launch_timestamp:
        return "The reward period completed before the economy launched."
    viewer_id = _viewer_id_from_reference(str(transaction["reference_id"] or ""))
    if viewer_id is None:
        return None
    if week_key is None:
        eligible_ids = _historical_month_member_ids(historical_months, month_key)
        period_name = month_key
    else:
        eligible_ids = _weekly_member_ids(weekly_results, month_key, week_key)
        period_name = f"{month_key}-{week_key}"
    if eligible_ids and viewer_id not in eligible_ids:
        return f"The player was not a club member in {period_name}."
    return None


def _players_table_blocks_negative_balances(connection):
    row = connection.execute(
        """
        SELECT sql
        FROM sqlite_master
        WHERE type = 'table' AND name = 'players'
        """
    ).fetchone()
    if row is None:
        raise ValueError("The players table does not exist.")
    compact_sql = "".join(str(row["sql"]).lower().split())
    return "check(carats>=0)" in compact_sql


def _rebuild_players_table_without_balance_check():
    connection = sqlite3.connect(database.DATABASE_PATH)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.executescript(
            """
            BEGIN IMMEDIATE;

            CREATE TABLE players_reward_fix (
                user_id INTEGER PRIMARY KEY,
                club_viewer_id TEXT,
                display_name TEXT NOT NULL,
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
                    CHECK (races_drawn >= 0),
                viewer_id TEXT,
                last_viewer_id TEXT
            );

            INSERT INTO players_reward_fix (
                user_id,
                club_viewer_id,
                display_name,
                carats,
                created_at,
                updated_at,
                economy_started_at,
                last_seen_at,
                races_played,
                races_won,
                races_lost,
                races_drawn,
                viewer_id,
                last_viewer_id
            )
            SELECT
                user_id,
                club_viewer_id,
                display_name,
                carats,
                created_at,
                updated_at,
                economy_started_at,
                last_seen_at,
                races_played,
                races_won,
                races_lost,
                races_drawn,
                viewer_id,
                last_viewer_id
            FROM players;

            DROP TABLE players;
            ALTER TABLE players_reward_fix RENAME TO players;

            COMMIT;
            """
        )
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _pending_invalid_transactions(connection, launch_timestamp, club_id):
    historical_months = load_historical_months(club_id)
    weekly_results = load_weekly_results(club_id)
    reward_types = sorted(MONTHLY_REWARD_TYPES | WEEKLY_REWARD_TYPES)
    placeholders = ", ".join("?" for _ in reward_types)
    transactions = connection.execute(
        f"""
        SELECT
            transaction_id,
            user_id,
            amount,
            reason,
            reference_type,
            reference_id
        FROM carat_transactions
        WHERE reference_type IN ({placeholders})
        ORDER BY transaction_id
        """,
        reward_types,
    ).fetchall()
    corrected_ids = {
        int(str(row["reference_id"]).split(":", 1)[1])
        for row in connection.execute(
            """
            SELECT reference_id
            FROM carat_transactions
            WHERE reference_type = ?
            """,
            (REVERSAL_REFERENCE_TYPE,),
        )
        if str(row["reference_id"] or "").startswith("transaction:")
    }
    pending = []
    for transaction in transactions:
        transaction_id = int(transaction["transaction_id"])
        if transaction_id in corrected_ids:
            continue
        reason = _invalid_reason(
            transaction,
            launch_timestamp,
            historical_months,
            weekly_results,
        )
        if reason:
            pending.append((transaction, reason))
    return pending


def repair_invalid_reward_transactions(project_root=None, *, club_id=1):
    if database.DATABASE_ENGINE != "sqlite":
        raise RuntimeError(
            "The historical invalid-reward repair is SQLite-only. Run and "
            "verify it before PostgreSQL cutover; do not run it on production "
            "after cutover."
        )
    # project_root remains accepted for compatibility with the original
    # one-time repair command. Phase 4 eligibility comes exclusively from the
    # imported, club-scoped database state.
    del project_root
    connection = _connect()
    try:
        metadata = connection.execute(
            """
            SELECT value
            FROM game_metadata
            WHERE key = 'economy_launch_timestamp'
            """
        ).fetchone()
        launch_timestamp = parse_timestamp(metadata["value"] if metadata else None)
        if launch_timestamp is None:
            raise ValueError("The economy launch timestamp is missing or invalid.")
        pending = _pending_invalid_transactions(
            connection,
            launch_timestamp,
            int(club_id),
        )
        totals_by_user = defaultdict(int)
        for transaction, _ in pending:
            totals_by_user[int(transaction["user_id"])] += int(transaction["amount"])
        requires_negative_balance = any(
            int(
                connection.execute(
                    "SELECT carats FROM players WHERE user_id = ?",
                    (user_id,),
                ).fetchone()["carats"]
            )
            - invalid_total
            < 0
            for user_id, invalid_total in totals_by_user.items()
        )
        if requires_negative_balance and _players_table_blocks_negative_balances(
            connection
        ):
            connection.close()
            _rebuild_players_table_without_balance_check()
            connection = _connect()
            pending = _pending_invalid_transactions(
                connection,
                launch_timestamp,
                int(club_id),
            )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS reward_corrections (
                original_transaction_id INTEGER PRIMARY KEY,
                reversal_transaction_id INTEGER NOT NULL UNIQUE,
                correction_reason TEXT NOT NULL,
                corrected_at TEXT NOT NULL,
                FOREIGN KEY (original_transaction_id)
                    REFERENCES carat_transactions(transaction_id),
                FOREIGN KEY (reversal_transaction_id)
                    REFERENCES carat_transactions(transaction_id)
            )
            """
        )
        now = utc_now_string()
        affected_users = set()
        corrected_by_type = Counter()
        invalid_net_removed = 0
        for transaction, correction_reason in pending:
            user_id = int(transaction["user_id"])
            original_amount = int(transaction["amount"])
            reversal_amount = -original_amount
            balances = apply_carat_delta(connection, user_id, reversal_amount, now)
            if balances is None:
                continue
            balance_before, balance_after = balances
            cursor = connection.execute(
                """
                INSERT INTO carat_transactions (
                    user_id,
                    amount,
                    balance_before,
                    balance_after,
                    reason,
                    reference_type,
                    reference_id,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    reversal_amount,
                    balance_before,
                    balance_after,
                    (
                        f"Invalid reward reversal for transaction "
                        f"#{int(transaction['transaction_id'])}"
                    ),
                    REVERSAL_REFERENCE_TYPE,
                    f"transaction:{int(transaction['transaction_id'])}",
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO reward_corrections (
                    original_transaction_id,
                    reversal_transaction_id,
                    correction_reason,
                    corrected_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    int(transaction["transaction_id"]),
                    int(cursor.lastrowid),
                    correction_reason,
                    now,
                ),
            )
            affected_users.add(user_id)
            corrected_by_type[str(transaction["reference_type"])] += 1
            invalid_net_removed += original_amount
        connection.commit()
        foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_errors:
            raise RuntimeError("Reward repair left invalid database references.")
        return {
            "corrected_transactions": len(pending),
            "affected_users": len(affected_users),
            "invalid_net_removed": invalid_net_removed,
            "corrected_by_type": dict(sorted(corrected_by_type.items())),
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


if __name__ == "__main__":
    print(
        json.dumps(
            repair_invalid_reward_transactions(),
            indent=2,
            sort_keys=True,
        )
    )
