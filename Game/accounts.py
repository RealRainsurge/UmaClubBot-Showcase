from .database import database_connection, utc_now_string
from .game_config import STARTING_CARATS


def _upsert_player(user_id, new_display_name, existing_display_name, club_viewer_id):
    """Create or refresh an account and its slots in a single transaction.

    The unique user key resolves concurrent first use. Never read the account
    through a second connection before the current transaction commits.
    """
    user_id = int(user_id)
    now = utc_now_string()
    with database_connection() as connection:
        inserted = connection.execute(
            """
            INSERT INTO players (
                user_id, club_viewer_id, display_name, carats, created_at,
                updated_at, economy_started_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (user_id) DO NOTHING
            """,
            (user_id, club_viewer_id, new_display_name, STARTING_CARATS,
             now, now, now, now),
        ).rowcount
        if inserted:
            connection.executemany(
                """
                INSERT INTO teams (user_id, slot_number, trainee_card_id, updated_at)
                VALUES (?, ?, NULL, ?)
                """,
                [(user_id, slot, now) for slot in range(1, 4)],
            )
            connection.executemany(
                """
                INSERT INTO support_decks (
                    user_id, team_slot, deck_slot, support_id, limit_break, updated_at
                ) VALUES (?, ?, ?, NULL, NULL, ?)
                """,
                [(user_id, slot, deck_slot, now)
                 for slot in range(1, 4) for deck_slot in range(1, 7)],
            )
        else:
            connection.execute(
                """
                UPDATE players
                SET display_name = ?,
                    club_viewer_id = COALESCE(?, club_viewer_id),
                    updated_at = ?, last_seen_at = ?
                WHERE user_id = ?
                """,
                (existing_display_name, club_viewer_id, now, now, user_id),
            )
        row = connection.execute(
            "SELECT * FROM players WHERE user_id = ?", (user_id,)
        ).fetchone()
        return dict(row)


def create_player(user_id, display_name, club_viewer_id=None):
    user_id = int(user_id)
    display_name = str(display_name).strip() or f"User {user_id}"
    return _upsert_player(user_id, display_name, display_name, club_viewer_id)


def get_player(user_id):
    with database_connection() as connection:
        row = connection.execute(
            "SELECT * FROM players WHERE user_id = ?", (int(user_id),)
        ).fetchone()
    return dict(row) if row is not None else None


def get_or_create_player(user_id, display_name, club_viewer_id=None):
    user_id = int(user_id)
    raw_name = str(display_name)
    new_name = raw_name.strip() or f"User {user_id}"
    return _upsert_player(user_id, new_name, raw_name, club_viewer_id)


def link_club_viewer_id(user_id, viewer_id):
    now = utc_now_string()
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE players
            SET
                club_viewer_id = ?,
                updated_at = ?
            WHERE user_id = ?
            """,
            (str(viewer_id), now, int(user_id)),
        )
        if cursor.rowcount == 0:
            raise ValueError("Player account does not exist.")
    return get_player(user_id)


def get_player_by_viewer_id(viewer_id):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT *
            FROM players
            WHERE club_viewer_id = ?
            """,
            (str(viewer_id),),
        ).fetchone()
    if row is None:
        return None
    return dict(row)


def list_players():
    with database_connection() as connection:
        rows = connection.execute("""
            SELECT *
            FROM players
            ORDER BY lower(display_name)
            """).fetchall()
    return [dict(row) for row in rows]


def get_club_trainer_name(user_id, fallback_name):
    fallback_name = str(fallback_name).strip() or f"User {int(user_id)}"
    player = get_player(user_id)

    if player is None:
        return fallback_name

    viewer_id = player.get("club_viewer_id")
    if viewer_id is None or not str(viewer_id).strip():
        return fallback_name

    with database_connection() as connection:
        member = connection.execute(
            """
            SELECT state.trainer_name
            FROM club_memberships AS membership
            JOIN club_member_state AS state
              ON state.club_id = membership.club_id
             AND state.viewer_id = membership.viewer_id
            WHERE membership.viewer_id = ?
              AND membership.left_at IS NULL
            ORDER BY membership.joined_at DESC
            LIMIT 1
            """,
            (str(viewer_id),),
        ).fetchone()
    club_name = "" if member is None else str(member["trainer_name"] or "").strip()
    return club_name or fallback_name
