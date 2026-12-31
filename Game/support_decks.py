from gacha.gacha_names import build_support_name_lookup, build_trainee_name_lookup

from .carat_balance import lock_carat_balance
from .database import database_connection, utc_now_string
from .game_config import COPIES_REQUIRED_PER_LIMIT_BREAK, SUPPORTS_PER_TRAINEE
from .pal_allocations import clear_pal_allocation
from .stats import get_character_id
from .teams import validate_team_slot


def validate_deck_slot(deck_slot):
    try:
        deck_slot = int(deck_slot)
    except (TypeError, ValueError):
        raise ValueError("Deck slot must be a whole number.")
    if deck_slot < 1 or deck_slot > SUPPORTS_PER_TRAINEE:
        raise ValueError(f"Deck slot must be between 1 and {SUPPORTS_PER_TRAINEE}.")
    return deck_slot


def validate_limit_break(limit_break):
    try:
        limit_break = int(limit_break)
    except (TypeError, ValueError):
        raise ValueError("Limit break must be between 0 and 4.")
    if limit_break not in (0, 1, 2, 3, 4):
        raise ValueError("Limit break must be between 0 and 4.")
    return limit_break


def get_support_deck(user_id, team_slot):
    team_slot = validate_team_slot(team_slot)
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                deck_slot,
                support_id,
                limit_break
            FROM support_decks
            WHERE
                user_id = ?
                AND team_slot = ?
            ORDER BY deck_slot
            """,
            (int(user_id), team_slot),
        ).fetchall()
    return [dict(row) for row in rows]


def get_effective_support_copies(user_id, support_id, connection=None):
    owns_connection = connection is None
    if owns_connection:
        context = database_connection()
        connection = context.__enter__()
    try:
        row = connection.execute(
            """
            SELECT
                copies_owned,
                crystal_uncaps_used
            FROM support_inventory
            WHERE
                user_id = ?
                AND support_id = ?
            """,
            (int(user_id), int(support_id)),
        ).fetchone()
        owned_copies = (
            0
            if row is None
            else int(row["copies_owned"]) + int(row["crystal_uncaps_used"])
        )
        displayed = connection.execute(
            """
            SELECT limit_break
            FROM displayed_support_cards
            WHERE user_id = ? AND support_id = ?
            """,
            (int(user_id), int(support_id)),
        ).fetchone()
        displayed_copies = (
            0 if displayed is None else int(displayed["limit_break"]) + 1
        )
        return owned_copies + displayed_copies
    finally:
        if owns_connection:
            context.__exit__(None, None, None)


def get_allocated_support_copies(
    user_id, support_id, exclude_team_slot=None, exclude_deck_slot=None, connection=None
):
    owns_connection = connection is None
    if owns_connection:
        context = database_connection()
        connection = context.__enter__()
    try:
        query = """
            SELECT
                team_slot,
                deck_slot,
                limit_break
            FROM support_decks
            WHERE
                user_id = ?
                AND support_id = ?
        """
        parameters = [int(user_id), int(support_id)]
        rows = connection.execute(query, parameters).fetchall()
        total = 0
        for row in rows:
            if (
                exclude_team_slot is not None
                and exclude_deck_slot is not None
                and int(row["team_slot"]) == int(exclude_team_slot)
                and int(row["deck_slot"]) == int(exclude_deck_slot)
            ):
                continue
            limit_break = int(row["limit_break"])
            total += COPIES_REQUIRED_PER_LIMIT_BREAK[limit_break]
        return total
    finally:
        if owns_connection:
            context.__exit__(None, None, None)


def equip_support(user_id, team_slot, deck_slot, support_id, limit_break):
    user_id = int(user_id)
    team_slot = validate_team_slot(team_slot)
    deck_slot = validate_deck_slot(deck_slot)
    limit_break = validate_limit_break(limit_break)
    support_id = int(support_id)
    now = utc_now_string()
    trainee_lookup = build_trainee_name_lookup()
    support_lookup = build_support_name_lookup()
    support_data = support_lookup.get(support_id)
    if support_data is None:
        raise ValueError("That support card could not be found.")
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        team_row = connection.execute(
            """
            SELECT trainee_card_id
            FROM teams
            WHERE
                user_id = ?
                AND slot_number = ?
            """,
            (user_id, team_slot),
        ).fetchone()
        if team_row is None or team_row["trainee_card_id"] is None:
            raise ValueError("That team slot does not have an equipped trainee.")
        trainee_card_id = int(team_row["trainee_card_id"])
        trainee_data = trainee_lookup.get(trainee_card_id)
        if trainee_data is None:
            raise ValueError("The equipped trainee could not be found.")
        trainee_character_id = get_character_id(trainee_data)
        support_character_id = get_character_id(support_data)
        if (
            trainee_character_id is not None
            and support_character_id is not None
            and trainee_character_id == support_character_id
        ):
            raise ValueError("A trainee cannot equip their own support card.")
        equipped_support_rows = connection.execute(
            """
                SELECT
                    deck_slot,
                    support_id
                FROM support_decks
                WHERE
                    user_id = ?
                    AND team_slot = ?
                    AND support_id IS NOT NULL
                    AND deck_slot != ?
                """,
            (user_id, team_slot, deck_slot),
        ).fetchall()
        for equipped_row in equipped_support_rows:
            equipped_support_id = int(equipped_row["support_id"])
            equipped_support_data = support_lookup.get(equipped_support_id)
            if not equipped_support_data:
                continue
            equipped_character_id = get_character_id(equipped_support_data)
            if (
                support_character_id is not None
                and equipped_character_id is not None
                and support_character_id == equipped_character_id
            ):
                raise ValueError(
                    "You cannot equip two support cards "
                    "of the same character in one deck."
                )
        effective_copies = get_effective_support_copies(
            user_id, support_id, connection=connection
        )
        if effective_copies <= 0:
            raise ValueError("You do not own that support card.")
        already_allocated = get_allocated_support_copies(
            user_id=user_id,
            support_id=support_id,
            exclude_team_slot=team_slot,
            exclude_deck_slot=deck_slot,
            connection=connection,
        )
        required_for_new_card = COPIES_REQUIRED_PER_LIMIT_BREAK[limit_break]
        total_required = already_allocated + required_for_new_card
        if total_required > effective_copies:
            available_copies = max(0, effective_copies - already_allocated)
            raise ValueError(
                "Not enough effective copies. "
                f"This allocation needs "
                f"{required_for_new_card}, but only "
                f"{available_copies} are available."
            )
        clear_pal_allocation(user_id, team_slot, deck_slot, connection=connection)
        connection.execute(
            """
            UPDATE support_decks
            SET
                support_id = ?,
                limit_break = ?,
                updated_at = ?
            WHERE
                user_id = ?
                AND team_slot = ?
                AND deck_slot = ?
            """,
            (support_id, limit_break, now, user_id, team_slot, deck_slot),
        )
    from .stats import cache_uma_stats

    return cache_uma_stats(user_id, team_slot)


def unequip_support(user_id, team_slot, deck_slot):
    user_id = int(user_id)
    team_slot = validate_team_slot(team_slot)
    deck_slot = validate_deck_slot(deck_slot)
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        clear_pal_allocation(user_id, team_slot, deck_slot, connection=connection)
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
                AND deck_slot = ?
            """,
            (now, user_id, team_slot, deck_slot),
        )
    from .stats import cache_uma_stats

    return cache_uma_stats(user_id, team_slot)


def deck_is_complete(user_id, team_slot):
    team_slot = validate_team_slot(team_slot)
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT COUNT(*) AS equipped_count
            FROM support_decks
            WHERE
                user_id = ?
                AND team_slot = ?
                AND support_id IS NOT NULL
            """,
            (int(user_id), team_slot),
        ).fetchone()
    return int(row["equipped_count"]) == SUPPORTS_PER_TRAINEE
