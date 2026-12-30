"""Crash-safe attempt reservations for Daily Legend and PvE Raid races."""

from __future__ import annotations

from .carat_balance import lock_carat_balance
from .database import database_connection, utc_now_string
from .scenario_notices import require_race_acknowledgements, require_current_scenario_revision

MODES = {
    "legend": {
        "table": "daily_legend_progress",
        "date_column": "legend_date",
        "maximum": 3,
    },
    "raid": {
        "table": "raid_attempts",
        "date_column": "raid_date",
        "maximum": 1,
    },
}


def initialize_attempt_reservation_table() -> None:
    with database_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS active_attempt_reservations (
                mode TEXT NOT NULL
                    CHECK (mode IN ('legend', 'raid')),
                session_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                attempt_date TEXT NOT NULL,
                consumed_at TEXT NOT NULL,
                PRIMARY KEY (mode, session_id, user_id)
            )
            """)


def _mode_config(mode: str) -> dict:
    normalized = str(mode).strip().lower()
    if normalized not in MODES:
        raise ValueError("Unknown attempt-reservation mode.")
    return MODES[normalized]


def reserve_attempts(
    *,
    mode: str,
    session_id: str,
    user_ids,
    attempt_date: str,
    expected_scenario_revision=Ellipsis,
) -> None:
    """Consume attempts and persist the unfinished-race reservation atomically."""
    initialize_attempt_reservation_table()
    mode = str(mode).strip().lower()
    config = _mode_config(mode)
    session_id = str(session_id).strip()
    attempt_date = str(attempt_date)
    normalized_users = sorted({int(user_id) for user_id in user_ids})
    if not session_id:
        raise ValueError("Attempt reservations require a session ID.")
    if not normalized_users:
        raise ValueError("Attempt reservations require at least one player.")
    maximum = int(config["maximum"])
    now = utc_now_string()
    with database_connection() as connection:
        for user_id in normalized_users:
            lock_carat_balance(connection,user_id)
        require_race_acknowledgements(normalized_users,connection=connection)
        if expected_scenario_revision is not Ellipsis:
            require_current_scenario_revision(expected_scenario_revision, connection=connection)
        # Conditional upserts enforce limits for concurrent requests.
        # Any ineligible participant rolls back the entire party.
        for user_id in normalized_users:
            if mode == "legend":
                changed = connection.execute(
                    """
                    INSERT INTO daily_legend_progress (
                        user_id,
                        legend_date,
                        attempts_used,
                        cleared,
                        reward_claimed,
                        updated_at
                    )
                    VALUES (?, ?, 1, 0, 0, ?)
                    ON CONFLICT (user_id, legend_date)
                    DO UPDATE SET
                        attempts_used = daily_legend_progress.attempts_used + 1,
                        updated_at = excluded.updated_at
                    WHERE daily_legend_progress.attempts_used < ?
                    """,
                    (user_id, attempt_date, now, maximum),
                )
            else:
                changed = connection.execute(
                    """
                    INSERT INTO raid_attempts (
                        user_id,
                        raid_date,
                        attempts_used
                    )
                    VALUES (?, ?, 1)
                    ON CONFLICT (user_id, raid_date)
                    DO UPDATE SET
                        attempts_used = raid_attempts.attempts_used + 1
                    WHERE raid_attempts.attempts_used < ?
                    """,
                    (user_id, attempt_date, maximum),
                )
            if not changed.rowcount:
                raise ValueError(
                    "A participant already used their Raid attempt today."
                    if mode == "raid"
                    else "You have already used all 3 Daily Legend attempts today."
                )
            connection.execute(
                """
                INSERT INTO active_attempt_reservations (
                    mode,
                    session_id,
                    user_id,
                    attempt_date,
                    consumed_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (mode, session_id, user_id, attempt_date, now),
            )


def claim_attempt_session(connection, *, mode: str, session_id: str):
    """Claim the reservation in the caller's settlement transaction."""
    mode = str(mode).strip().lower()
    _mode_config(mode)
    return connection.execute(
        """
        DELETE FROM active_attempt_reservations
        WHERE mode = ? AND session_id = ?
        RETURNING user_id, attempt_date
        """,
        (mode, str(session_id)),
    ).fetchall()


def complete_attempt_session(*, mode: str, session_id: str) -> int:
    """Mark a race complete while leaving its consumed attempts intact."""
    initialize_attempt_reservation_table()
    with database_connection() as connection:
        return len(claim_attempt_session(connection, mode=mode, session_id=session_id))


def refund_attempt_session(*, mode: str, session_id: str) -> int:
    """Refund one unfinished session. Repeated calls are safe no-ops."""
    return _refund(mode=str(mode), session_id=str(session_id))


def restore_interrupted_attempts(mode: str | None = None) -> int:
    """Refund every reservation left behind by a previous bot process."""
    return _refund(mode=mode, session_id=None)


def _refund(*, mode: str | None, session_id: str | None) -> int:
    initialize_attempt_reservation_table()
    normalized_mode = None
    if mode is not None:
        normalized_mode = str(mode).strip().lower()
        _mode_config(normalized_mode)
    clauses = []
    parameters = []
    if normalized_mode is not None:
        clauses.append("mode = ?")
        parameters.append(normalized_mode)
    if session_id is not None:
        clauses.append("session_id = ?")
        parameters.append(str(session_id))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    restored = 0
    with database_connection() as connection:
        rows = connection.execute(
            """
            DELETE FROM active_attempt_reservations
            """
            + where + " RETURNING mode, session_id, user_id, attempt_date",
            tuple(parameters),
        ).fetchall()
        for row in sorted(rows, key=lambda row: (row["mode"], row["user_id"], row["attempt_date"])):
            config = _mode_config(row["mode"])
            table = config["table"]
            date_column = config["date_column"]
            connection.execute(
                f"""
                UPDATE {table}
                SET attempts_used = MAX(0, attempts_used - 1)
                WHERE user_id = ? AND {date_column} = ?
                """,
                (int(row["user_id"]), str(row["attempt_date"])),
            )
            restored += 1
    return restored
