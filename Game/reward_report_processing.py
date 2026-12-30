from .database import database_connection, utc_now_string


def initialize_processed_reward_reports():
    with database_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS club_processed_reward_reports (
                club_id INTEGER NOT NULL REFERENCES clubs(club_id),
                report_key TEXT NOT NULL,
                report_type TEXT NOT NULL,
                processed_at TEXT NOT NULL,
                PRIMARY KEY (club_id, report_key)
            )
            """)


def reward_report_is_processed(report_key, club_id=1):
    # The transactional-club-state migrations own the table schema.
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT report_key
            FROM club_processed_reward_reports
            WHERE club_id = ? AND report_key = ?
            """,
            (int(club_id), str(report_key)),
        ).fetchone()
    return row is not None


def list_processed_reward_report_keys(club_id=1):
    """Read processed keys once per club batch; no write or schema work."""
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT report_key FROM club_processed_reward_reports
            WHERE club_id = ?
            """,
            (int(club_id),),
        ).fetchall()
    return {str(row["report_key"]) for row in rows}


def mark_reward_report_processed(
    connection,
    *,
    report_key,
    report_type,
    club_id=1,
):
    connection.execute(
        """
        INSERT OR IGNORE INTO club_processed_reward_reports (
            club_id,
            report_key,
            report_type,
            processed_at
        )
        VALUES (?, ?, ?, ?)
        """,
        (
            int(club_id),
            str(report_key),
            str(report_type),
            utc_now_string(),
        ),
    )
