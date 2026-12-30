import json

from .carat_balance import lock_carat_balance
from . import database
from .database import (
    database_connection,
    table_exists,
    utc_now_string,
)
from .monthly_economy import claim_pending_historical_monthly_rewards


def _replace_active_trainer_link(connection, user_id, viewer_id, now):
    connection.execute(
        """
        UPDATE trainer_links
        SET unlinked_at = ?
        WHERE unlinked_at IS NULL
          AND user_id = ?
        """,
        (now, int(user_id)),
    )
    connection.execute(
        """
        INSERT INTO trainer_links (user_id, viewer_id, linked_at)
        VALUES (?, ?, ?)
        """,
        (int(user_id), str(viewer_id), now),
    )


def link_player_identity(
    discord_user_id: int,
    viewer_id: str | int,
    *,
    club_id=None,
) -> None:
    discord_user_id = int(discord_user_id)
    viewer_id = str(viewer_id)
    now = utc_now_string()
    with database_connection() as connection:
        if database.DATABASE_ENGINE == "sqlite":
            # Acquire the write lock before reading identities, not after a stale snapshot.
            connection.execute("BEGIN IMMEDIATE")
        #
        # The Discord account being linked must already
        # have a player row.
        #
        new_player = connection.execute(
            """
            SELECT *
            FROM players
            WHERE user_id = ?
            """,
            (discord_user_id,),
        ).fetchone()
        if new_player is None:
            raise ValueError("That Discord user does not have a game account.")
        if club_id is not None and connection.execute(
            "SELECT 1 FROM club_memberships WHERE club_id=? AND viewer_id=? AND left_at IS NULL",
            (int(club_id), viewer_id),
        ).fetchone() is None:
            raise ValueError("That trainer is not an active member of this club.")
        #
        # First check whether this club identity is currently
        # linked to another Discord account.
        #
        current_owner = connection.execute(
            """
            SELECT user_id
            FROM players
            WHERE
                club_viewer_id = ?
                AND user_id != ?
            """,
            (viewer_id, discord_user_id),
        ).fetchone()
        if current_owner is not None:
            raise ValueError(
                "That club identity is already linked "
                "to another Discord account. Unlink the "
                "old Discord account first."
            )
        #
        # Now check whether this club identity previously
        # belonged to another game account.
        #
        # This is what allows a player who changed Discord
        # accounts to recover their original game progress.
        #
        previous_owners = connection.execute(
            """
            SELECT user_id
            FROM players
            WHERE
                last_viewer_id = ?
                AND user_id != ?
            """,
            (viewer_id, discord_user_id),
        ).fetchall()
        if len(previous_owners) > 1:
            raise ValueError("Multiple prior game accounts match that trainer; manual review is required.")
        if previous_owners:
            previous_owner = previous_owners[0]
            transfer_game_account(
                connection=connection,
                old_user_id=(previous_owner["user_id"]),
                new_user_id=discord_user_id,
                new_display_name=(new_player["display_name"]),
                viewer_id=viewer_id,
            )
            _replace_active_trainer_link(
                connection,
                discord_user_id,
                viewer_id,
                now,
            )
        else:
            if lock_carat_balance(connection, discord_user_id) is None:
                raise ValueError("That Discord user does not have a game account.")
            #
            # Do not allow an officer in one club to overwrite an
            # existing trainer link from another club.
            active_viewer = connection.execute(
                "SELECT club_viewer_id FROM players WHERE user_id=?", (discord_user_id,)
            ).fetchone()["club_viewer_id"]
            if active_viewer not in (None, viewer_id):
                raise ValueError("Unlink the existing trainer identity before linking a different one.")
            # No previous game account exists for this identity.
            # Revoke any representative card inherited from a different profile.
            from .displayed_support_cards import revoke_stale_displayed_support_card
            revoke_stale_displayed_support_card(connection, discord_user_id, viewer_id)
            connection.execute(
                """
                UPDATE players
                SET
                    club_viewer_id = ?,
                    last_viewer_id = ?,
                    updated_at = ?
                WHERE user_id = ?
                """,
                (viewer_id, viewer_id, now, discord_user_id),
            )
            _replace_active_trainer_link(
                connection,
                discord_user_id,
                viewer_id,
                now,
            )
    # A historical club onboarding pass can predate this Discord account.
    # Claim its immutable queued rewards only after the identity link commits.
    claim_pending_historical_monthly_rewards(
        user_id=discord_user_id,
        viewer_id=viewer_id,
    )


# Direct game-account data, including tables added after the initial
# account-transfer implementation. Identity-specific audit records are excluded.
_TRANSFER_PROGRESS_TABLES = (
    "items", "trainee_star_pieces", "star_piece_transactions",
    "gacha_pull_history", "exchange_points", "daily_claims", "reward_history",
    "carat_transactions", "ura_participants", "ura_rewards", "ura_uma_stats",
    "displayed_support_cards", "pal_support_allocations", "trainee_held_items",
    "player_titles", "equipped_titles", "daily_legend_progress",
    "legend_matchup_clears", "raid_attempts", "raid_first_clears",
    "outing_fan_exchange", "fish_inventory", "fishing_stats", "fishing_sessions",
    "club_reward_entitlements", "scenario_link_notices",
)


def account_has_meaningful_progress(connection, user_id):
    """Never overwrite a destination with existing gameplay or history."""
    user_id = int(user_id)
    row = connection.execute(
        "SELECT carats FROM players WHERE user_id=?", (user_id,)
    ).fetchone()
    if row is not None and int(row["carats"]) != 0:
        return True
    for table in ("trainee_inventory", "support_inventory", *_TRANSFER_PROGRESS_TABLES):
        # Displayed card placeholders can exist without owned copies.
        if table == "displayed_support_cards":
            continue
        if not table_exists(connection, table):
            continue
        condition = " AND (copies_owned > 0 OR crystal_uncaps_used > 0)" if table == "support_inventory" else ""
        if connection.execute(
            f"SELECT 1 FROM {table} WHERE user_id=?{condition} LIMIT 1", (user_id,)
        ).fetchone():
            return True
    for table, columns in (
        ("races", ("player_one_id", "player_two_id", "winner_id")),
        ("challenges", ("challenger_id", "opponent_id")),
        ("ura_games", ("player_one_id", "player_two_id", "winner_id")),
        ("ura_series", ("player_one_id", "player_two_id", "winner_id")),
        ("ura_nonresponses", ("challenger_id", "opponent_id")),
        ("ura_seasons", ("champion_id",)),
    ):
        if table_exists(connection, table) and connection.execute(
            f"SELECT 1 FROM {table} WHERE " + " OR ".join(f"{column}=?" for column in columns) + " LIMIT 1",
            (user_id,) * len(columns),
        ).fetchone():
            return True
    return False


def _replace_snapshot_identity(value, old_user_id, new_user_id):
    """Change exactly the owner ID, not unrelated IDs sharing its prefix."""
    if isinstance(value, list):
        return [_replace_snapshot_identity(item, old_user_id, new_user_id) for item in value]
    if isinstance(value, dict):
        return {
            key: (new_user_id if item == old_user_id else str(new_user_id))
            if key == "user_id" and str(item) == str(old_user_id)
            else _replace_snapshot_identity(item, old_user_id, new_user_id)
            for key, item in value.items()
        }
    return value


def transfer_game_account(
    connection, old_user_id, new_user_id, new_display_name, viewer_id
):
    old_user_id = int(old_user_id)
    new_user_id = int(new_user_id)
    viewer_id = str(viewer_id)
    if old_user_id == new_user_id:
        return
    #
    # Never silently merge two developed accounts.
    #
    for user_id in sorted((old_user_id, new_user_id)):
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("The game account could not be found.")
    old_identity = connection.execute(
        "SELECT club_viewer_id,last_viewer_id FROM players WHERE user_id=?", (old_user_id,)
    ).fetchone()
    if old_identity["club_viewer_id"] is not None or old_identity["last_viewer_id"] != viewer_id:
        raise ValueError("The previous account identity changed. Please try again.")
    destination = connection.execute(
        "SELECT club_viewer_id FROM players WHERE user_id=?", (new_user_id,)
    ).fetchone()
    if destination["club_viewer_id"] not in (None, viewer_id):
        raise ValueError("Unlink the destination account before recovering another identity.")
    if account_has_meaningful_progress(connection, new_user_id):
        raise ValueError(
            "That Discord account already has game progress. "
            "The accounts cannot be merged automatically."
        )
    for table, predicate, parameters in (
        ("active_attempt_reservations", "user_id IN (?,?)", (old_user_id, new_user_id)),
        ("fishing_sessions", "user_id=? AND status='pending'", (old_user_id,)),
        ("challenges", "(challenger_id=? OR opponent_id=?) AND status IN ('pending','accepted')", (old_user_id,old_user_id)),
        ("races", "(player_one_id=? OR player_two_id=?) AND status IN ('preparing','active')", (old_user_id,old_user_id)),
    ):
        if table_exists(connection, table) and connection.execute(
            f"SELECT 1 FROM {table} WHERE {predicate} LIMIT 1", parameters,
        ).fetchone():
            raise ValueError("Finish or cancel any active race, challenge, or fishing session before transferring.")
    now = utc_now_string()

    # Clear old composite-FK references before changing inventory ownership.
    # Restore each exact slot and limit break after the new inventory exists.
    team_cards = connection.execute(
        "SELECT slot_number, trainee_card_id FROM teams WHERE user_id=?", (old_user_id,)
    ).fetchall()
    deck_cards = connection.execute(
        "SELECT team_slot, deck_slot, support_id, limit_break FROM support_decks WHERE user_id=?", (old_user_id,)
    ).fetchall()
    connection.execute("UPDATE teams SET trainee_card_id=NULL WHERE user_id=?", (old_user_id,))
    connection.execute("UPDATE support_decks SET support_id=NULL, limit_break=NULL WHERE user_id=?", (old_user_id,))

    #
    # The destination player row must already exist because
    # every child table references players(user_id).
    #
    # Remove disposable placeholder rows belonging to the
    # newly created account before moving the real account.
    #
    connection.execute(
        """
        DELETE FROM support_decks
        WHERE user_id = ?
        """,
        (new_user_id,),
    )
    connection.execute(
        """
        DELETE FROM teams
        WHERE user_id = ?
        """,
        (new_user_id,),
    )
    connection.execute(
        """
        DELETE FROM carat_transactions
        WHERE user_id = ?
        """,
        (new_user_id,),
    )
    if table_exists(connection, "displayed_support_cards"):
        connection.execute(
            "DELETE FROM displayed_support_cards WHERE user_id = ?",
            (new_user_id,),
        )
    #
    # Move inventories first. Empty profile-card placeholders are not
    # progress and otherwise conflict with the recovered support rows.
    #
    connection.execute(
        "DELETE FROM support_inventory WHERE user_id=? AND copies_owned=0 AND crystal_uncaps_used=0",
        (new_user_id,),
    )
    connection.execute(
        """
        UPDATE trainee_inventory
        SET user_id = ?
        WHERE user_id = ?
        """,
        (new_user_id, old_user_id),
    )
    connection.execute(
        """
        UPDATE support_inventory
        SET user_id = ?
        WHERE user_id = ?
        """,
        (new_user_id, old_user_id),
    )
    #
    # Now teams/decks can safely reference the inventories
    # under the new owner ID.
    #
    connection.execute(
        """
        UPDATE teams
        SET user_id = ?
        WHERE user_id = ?
        """,
        (new_user_id, old_user_id),
    )
    connection.execute(
        """
        UPDATE support_decks
        SET user_id = ?
        WHERE user_id = ?
        """,
        (new_user_id, old_user_id),
    )
    connection.executemany(
        "UPDATE teams SET trainee_card_id=? WHERE user_id=? AND slot_number=?",
        [(row["trainee_card_id"], new_user_id, row["slot_number"]) for row in team_cards],
    )
    connection.executemany(
        "UPDATE support_decks SET support_id=?, limit_break=? WHERE user_id=? AND team_slot=? AND deck_slot=?",
        [(row["support_id"], row["limit_break"], new_user_id, row["team_slot"], row["deck_slot"])
         for row in deck_cards],
    )
    # Other directly-owned account data.
    for table_name in _TRANSFER_PROGRESS_TABLES:
        if not table_exists(connection, table_name):
            continue
        connection.execute(
            f"""
            UPDATE {table_name}
            SET user_id = ?
            WHERE user_id = ?
            """,
            (new_user_id, old_user_id),
        )
    # A pending notice follows the recovered account but needs delivery to
    # the new Discord recipient. Old buttons cannot acknowledge for them.
    if table_exists(connection,"scenario_link_notices"):
        connection.execute(
            "UPDATE scenario_link_notices SET delivery_attempted_at=NULL, delivery_result=NULL "
            "WHERE user_id=? AND acknowledged_at IS NULL", (new_user_id,),
        )

    #
    # Preserve race/challenge history.
    #
    connection.execute(
        """
        UPDATE challenges
        SET challenger_id = ?
        WHERE challenger_id = ?
        """,
        (new_user_id, old_user_id),
    )
    connection.execute(
        """
        UPDATE challenges
        SET opponent_id = ?
        WHERE opponent_id = ?
        """,
        (new_user_id, old_user_id),
    )
    connection.execute(
        """
        UPDATE races
        SET player_one_id = ?
        WHERE player_one_id = ?
        """,
        (new_user_id, old_user_id),
    )
    league_id_columns = (
        ("ura_games", "player_one_id"),
        ("ura_games", "player_two_id"),
        ("ura_games", "winner_id"),
        ("ura_series", "player_one_id"),
        ("ura_series", "player_two_id"),
        ("ura_series", "winner_id"),
        ("ura_nonresponses", "challenger_id"),
        ("ura_nonresponses", "opponent_id"),
        ("ura_seasons", "champion_id"),
    )
    for table_name, column_name in league_id_columns:
        if not table_exists(connection, table_name):
            continue
        connection.execute(
            f"UPDATE {table_name} SET {column_name} = ? WHERE {column_name} = ?",
            (new_user_id, old_user_id),
        )
    if table_exists(connection, "ura_series"):
        rows = connection.execute(
            """
            SELECT series_id, snapshot_one_json, snapshot_two_json FROM ura_series
            WHERE player_one_id=? OR player_two_id=?
            """, (new_user_id, new_user_id),
        ).fetchall()
        for row in rows:
            updates = []
            for column in ("snapshot_one_json", "snapshot_two_json"):
                raw = row[column]
                if raw is None:
                    updates.append(None)
                else:
                    parsed = json.loads(raw) if isinstance(raw, str) else raw
                    updates.append(json.dumps(_replace_snapshot_identity(parsed, old_user_id, new_user_id)))
            connection.execute(
                "UPDATE ura_series SET snapshot_one_json=?, snapshot_two_json=? WHERE series_id=?",
                (*updates, row["series_id"]),
            )
    connection.execute(
        """
        UPDATE races
        SET player_two_id = ?
        WHERE player_two_id = ?
        """,
        (new_user_id, old_user_id),
    )
    connection.execute(
        """
        UPDATE races
        SET winner_id = ?
        WHERE winner_id = ?
        """,
        (new_user_id, old_user_id),
    )
    #
    # Copy the actual account-level information from the old
    # player row onto the destination Discord account.
    #
    old_player = connection.execute(
        """
        SELECT *
        FROM players
        WHERE user_id = ?
        """,
        (old_user_id,),
    ).fetchone()
    if old_player is None:
        raise ValueError("The previous game account could not be found.")
    connection.execute(
        """
        UPDATE players
        SET
            club_viewer_id = ?,
            last_viewer_id = ?,
            display_name = ?,
            carats = ?,
            created_at = ?,
            updated_at = ?,
            economy_started_at = ?,
            last_seen_at = ?,
            races_played = ?,
            races_won = ?,
            races_lost = ?,
            races_drawn = ?
            , tournament_games = ?
            , tournament_wins = ?
            , tournament_losses = ?
            , championships = ?
        WHERE user_id = ?
        """,
        (
            viewer_id,
            viewer_id,
            str(new_display_name),
            int(old_player["carats"]),
            old_player["created_at"],
            now,
            old_player["economy_started_at"],
            now,
            int(old_player["races_played"]),
            int(old_player["races_won"]),
            int(old_player["races_lost"]),
            int(old_player["races_drawn"]),
            int(old_player["tournament_games"]),
            int(old_player["tournament_wins"]),
            int(old_player["tournament_losses"]),
            int(old_player["championships"]),
            new_user_id,
        ),
    )
    #
    # The old Discord account no longer owns a game account.
    #
    connection.execute(
        """
        DELETE FROM players
        WHERE user_id = ?
        """,
        (old_user_id,),
    )


def unlink_player_identity(discord_user_id: int, *, expected_viewer_id=None, club_id=None) -> None:
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, discord_user_id) is None:
            raise ValueError("The game account could not be found.")
        player = connection.execute(
            "SELECT club_viewer_id FROM players WHERE user_id=?", (int(discord_user_id),)
        ).fetchone()
        viewer_id = player["club_viewer_id"]
        if expected_viewer_id is not None and viewer_id != str(expected_viewer_id):
            raise ValueError("The linked identity changed. Please try again.")
        if club_id is not None and connection.execute(
            "SELECT 1 FROM club_memberships WHERE club_id=? AND viewer_id=? AND left_at IS NULL",
            (int(club_id), viewer_id),
        ).fetchone() is None:
            raise ValueError("That account is not linked to this club.")
        from .displayed_support_cards import revoke_stale_displayed_support_card
        revoke_stale_displayed_support_card(connection, discord_user_id, None)
        connection.execute(
            """
            UPDATE players
            SET
                last_viewer_id = COALESCE(
                    club_viewer_id,
                    last_viewer_id
                ),
                club_viewer_id = NULL,
                updated_at = ?
            WHERE user_id = ?
            """,
            (now, int(discord_user_id)),
        )
        connection.execute(
            """
            UPDATE trainer_links
            SET unlinked_at = ?
            WHERE user_id = ? AND unlinked_at IS NULL
            """,
            (now, int(discord_user_id)),
        )


def get_linked_viewer_id(
    discord_user_id: int,
) -> str | None:
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT club_viewer_id
            FROM players
            WHERE user_id = ?
            """,
            (int(discord_user_id),),
        ).fetchone()
    if row is None or row["club_viewer_id"] is None:
        return None
    return str(row["club_viewer_id"])


def get_linked_user_id(viewer_id):
    with database_connection() as connection:
        row = connection.execute(
            "SELECT user_id FROM players WHERE club_viewer_id=?", (str(viewer_id),)
        ).fetchone()
    return int(row["user_id"]) if row is not None else None


def list_linked_players():
    """Return active account links for club-management matching."""
    with database_connection() as connection:
        rows = connection.execute(
            "SELECT user_id, club_viewer_id FROM players WHERE club_viewer_id IS NOT NULL"
        ).fetchall()
    return {str(row["club_viewer_id"]): int(row["user_id"]) for row in rows}
