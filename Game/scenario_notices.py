"""Durable, owner-scoped notices and race-entry acknowledgement checks.

This focused notification mechanism can be reused by future game notifications.
Delivery is at-most-once per revision; an undeliverable DM never prevents
the owner from acknowledging using the game command.
"""
import json
from uuid import uuid4

from .database import database_connection, utc_now_string


RACE_NOTICE_MESSAGE = (
    "A trainer must acknowledge their scenario-link change before racing. "
    "Use !scenarioack if the notification DM is unavailable."
)


def create_notice(connection, user_id, scenario, changes):
    """Write the notice in the same transaction as affected deck changes."""
    notice_id = uuid4().hex
    payload = {"scenario": scenario, "changes": changes}
    connection.execute(
        "INSERT INTO scenario_link_notices(notice_id,user_id,payload_json,created_at) VALUES(?,?,?,?)",
        (notice_id, int(user_id), json.dumps(payload, ensure_ascii=False), utc_now_string()),
    )
    return notice_id


def _notice(row):
    return {
        "notice_id": row["notice_id"], "user_id": int(row["user_id"]),
        "payload": json.loads(row["payload_json"]), "created_at": row["created_at"],
    }


def pending_notice(user_id):
    """The oldest unacknowledged notice, for the DM fallback command."""
    with database_connection() as connection:
        row = connection.execute(
            "SELECT * FROM scenario_link_notices WHERE user_id=? AND acknowledged_at IS NULL "
            "ORDER BY created_at, notice_id LIMIT 1", (int(user_id),),
        ).fetchone()
        return _notice(row) if row is not None else None


def claim_undelivered_notices(limit=30):
    """Claim at most one attempt per notice, including across reconnects."""
    with database_connection() as connection:
        rows = connection.execute(
            """
            UPDATE scenario_link_notices SET delivery_attempted_at=?
            WHERE notice_id IN (
                SELECT notice_id FROM scenario_link_notices
                WHERE acknowledged_at IS NULL AND delivery_attempted_at IS NULL
                ORDER BY created_at, notice_id LIMIT ?
            ) AND acknowledged_at IS NULL AND delivery_attempted_at IS NULL
            RETURNING notice_id, user_id, payload_json, created_at
            """,
            (utc_now_string(), int(limit)),
        ).fetchall()
        return [_notice(row) for row in rows]


def record_delivery_result(notice_id, user_id, result):
    if result not in ("sent", "unavailable", "error"):
        raise ValueError("Unknown scenario-notice delivery result.")
    with database_connection() as connection:
        connection.execute(
            "UPDATE scenario_link_notices SET delivery_result=? WHERE notice_id=? AND user_id=?",
            (result, notice_id, int(user_id)),
        )


def pending_persistent_views():
    """Restore the previously sent DM buttons when Discord reconnects."""
    with database_connection() as connection:
        rows = connection.execute(
            "SELECT notice_id,user_id FROM scenario_link_notices "
            "WHERE acknowledged_at IS NULL AND delivery_attempted_at IS NOT NULL"
        ).fetchall()
    return [(row["notice_id"], int(row["user_id"])) for row in rows]


def acknowledge_notice(notice_id, user_id):
    """Only the exact recipient and revision can acknowledge a notice."""
    # Avoid acknowledging while the same-process reconciliation is still
    # publishing its active link snapshot and recalculating affected builds.
    from .scenario_links import _RECONCILIATION_LOCK
    with _RECONCILIATION_LOCK, database_connection() as connection:
        changed = connection.execute(
            "UPDATE scenario_link_notices SET acknowledged_at=? WHERE notice_id=? AND user_id=? "
            "AND acknowledged_at IS NULL",
            (utc_now_string(), notice_id, int(user_id)),
        )
        if changed.rowcount:
            return True
        row = connection.execute(
            "SELECT 1 FROM scenario_link_notices WHERE notice_id=? AND user_id=?",
            (notice_id, int(user_id)),
        ).fetchone()
        return row is not None


def require_race_acknowledgements(user_ids, *, connection=None):
    """Race setup calls this before charges/attempt consumption; settling an
    already-active race is intentionally unaffected by a later notice."""
    if connection is None:
        with database_connection() as conn:
            return require_race_acknowledgements(user_ids, connection=conn)
    ids = sorted({int(value) for value in user_ids})
    if not ids:
        return
    placeholders = ",".join("?" for _ in ids)
    row = connection.execute(
        f"SELECT 1 FROM scenario_link_notices WHERE user_id IN ({placeholders}) "
        "AND acknowledged_at IS NULL LIMIT 1", tuple(ids),
    ).fetchone()
    if row is not None:
        raise ValueError(RACE_NOTICE_MESSAGE)


def current_scenario_revision(connection=None):
    if connection is None:
        with database_connection() as conn:
            return current_scenario_revision(conn)
    row = connection.execute("SELECT value FROM game_metadata WHERE key=?", ("scenario_linked_support_card_ids",)).fetchone()
    if row is None:
        return None
    try:
        return json.loads(row["value"]).get("source_signature")
    except (ValueError, TypeError, AttributeError):
        return None


def require_current_scenario_revision(expected, *, connection=None):
    if current_scenario_revision(connection) != expected:
        raise ValueError("Scenario links changed after this race preview. Open a fresh race preview before starting.")
