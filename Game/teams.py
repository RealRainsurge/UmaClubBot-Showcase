from .carat_balance import lock_carat_balance
from .database import database_connection, utc_now_string
from .game_config import TEAM_SIZE
from .held_items import (
    return_held_item_to_inventory,
)


def validate_team_slot(slot_number):
    try:
        slot_number = int(slot_number)
    except (TypeError, ValueError):
        raise ValueError("Team slot must be a whole number.")
    if slot_number < 1 or slot_number > TEAM_SIZE:
        raise ValueError(f"Team slot must be between 1 and {TEAM_SIZE}.")
    return slot_number


def get_team(user_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                slot_number,
                trainee_card_id,
                cached_speed,
                cached_stamina,
                cached_power,
                cached_guts,
                cached_wit
            FROM teams
            WHERE user_id = ?
            ORDER BY slot_number
            """,
            (int(user_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def get_team_slot(user_id, slot_number):
    slot_number = validate_team_slot(slot_number)
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT
                slot_number,
                trainee_card_id,
                cached_speed,
                cached_stamina,
                cached_power,
                cached_guts,
                cached_wit
            FROM teams
            WHERE
                user_id = ?
                AND slot_number = ?
            """,
            (int(user_id), slot_number),
        ).fetchone()
    if row is None:
        return None
    return dict(row)


def equip_trainee(user_id, slot_number, trainee_card_id):
    user_id = int(user_id)
    slot_number = validate_team_slot(slot_number)
    trainee_card_id = int(trainee_card_id)
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        owned = connection.execute(
            """
            SELECT card_id
            FROM trainee_inventory
            WHERE
                user_id = ?
                AND card_id = ?
            """,
            (user_id, trainee_card_id),
        ).fetchone()
        if owned is None:
            raise ValueError("You do not own that trainee.")
        duplicate_slot = connection.execute(
            """
            SELECT slot_number
            FROM teams
            WHERE
                user_id = ?
                AND trainee_card_id = ?
                AND slot_number != ?
            """,
            (user_id, trainee_card_id, slot_number),
        ).fetchone()
        if duplicate_slot is not None:
            raise ValueError(
                "That trainee is already equipped "
                f"in slot {duplicate_slot['slot_number']}."
            )
        from .stats import get_character_id

        new_character_id = get_character_id(trainee_card_id)
        equipped_rows = connection.execute(
            """
            SELECT
                slot_number,
                trainee_card_id
            FROM teams
            WHERE
                user_id = ?
                AND trainee_card_id IS NOT NULL
                AND slot_number != ?
            """,
            (user_id, slot_number),
        ).fetchall()
        for equipped_row in equipped_rows:
            equipped_card_id = int(equipped_row["trainee_card_id"])
            equipped_character_id = get_character_id(equipped_card_id)
            if equipped_character_id == new_character_id:
                raise ValueError(
                    "You cannot equip two versions of the same Umamusume on one team."
                )
        current_slot = connection.execute(
            """
            SELECT trainee_card_id
            FROM teams
            WHERE
                user_id = ?
                AND slot_number = ?
            """,
            (
                int(user_id),
                int(slot_number),
            ),
        ).fetchone()
        old_card_id = None
        if current_slot is not None and current_slot["trainee_card_id"] is not None:
            old_card_id = int(current_slot["trainee_card_id"])

        if old_card_id is not None and old_card_id != trainee_card_id:
            old_item = connection.execute(
                """
                SELECT item_key, item_data
                FROM trainee_held_items
                WHERE
                    user_id = ?
                    AND card_id = ?
                """,
                (user_id, old_card_id),
            ).fetchone()

            if old_item is not None:
                # If the incoming Uma already has an item, do not delete it.
                # Return it to inventory before transferring the old Uma's item.
                return_held_item_to_inventory(
                    connection=connection,
                    user_id=user_id,
                    card_id=trainee_card_id,
                )
                connection.execute(
                    """
                    UPDATE trainee_held_items
                    SET
                        card_id = ?,
                        equipped_at = ?
                    WHERE
                        user_id = ?
                        AND card_id = ?
                    """,
                    (trainee_card_id, now, user_id, old_card_id),
                )

        connection.execute(
            """
            UPDATE teams
            SET
                trainee_card_id = ?,
                updated_at = ?
            WHERE
                user_id = ?
                AND slot_number = ?
            """,
            (trainee_card_id, now, user_id, slot_number),
        )
    from .stats import cache_uma_stats

    return cache_uma_stats(user_id, slot_number)


def unequip_trainee(user_id, slot_number):
    user_id = int(user_id)
    slot_number = validate_team_slot(slot_number)
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        #
        # Get the trainee before removing them.
        #
        current_slot = connection.execute(
            """
            SELECT trainee_card_id
            FROM teams
            WHERE
                user_id = ?
                AND slot_number = ?
            """,
            (
                user_id,
                slot_number,
            ),
        ).fetchone()
        #
        # If the trainee has a held item,
        # automatically return it to inventory.
        #
        if current_slot is not None and current_slot["trainee_card_id"] is not None:
            return_held_item_to_inventory(
                connection=connection,
                user_id=user_id,
                card_id=int(current_slot["trainee_card_id"]),
            )
        #
        # Remove the trainee and clear
        # their cached stats.
        #
        connection.execute(
            """
            UPDATE teams
            SET
                trainee_card_id = NULL,
                cached_speed = 0,
                cached_stamina = 0,
                cached_power = 0,
                cached_guts = 0,
                cached_wit = 0,
                updated_at = ?
            WHERE
                user_id = ?
                AND slot_number = ?
            """,
            (now, user_id, slot_number),
        )
        #
        # Removing a trainee also clears
        # that slot's support deck.
        #
        connection.execute(
            """
            UPDATE support_decks
            SET
                support_id = NULL,
                limit_break = NULL,
                updated_at = ?
            WHERE
                user_id = ?
                AND team_slot = ?
            """,
            (now, user_id, slot_number),
        )
        connection.execute(
            "DELETE FROM pal_support_allocations WHERE user_id=? AND team_slot=?",
            (user_id, slot_number),
        )


def team_is_complete(user_id):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT COUNT(*) AS equipped_count
            FROM teams
            WHERE
                user_id = ?
                AND trainee_card_id IS NOT NULL
            """,
            (int(user_id),),
        ).fetchone()
    return int(row["equipped_count"]) == TEAM_SIZE
