from .database import database_connection, utc_now_string


def get_trainee_inventory(user_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                inventory.card_id,
                inventory.copies_owned,
                inventory.current_stars,
                inventory.base_stars,
                inventory.first_obtained_at,
                inventory.updated_at,
                COALESCE(pieces.quantity, 0) AS star_pieces
            FROM trainee_inventory AS inventory
            LEFT JOIN trainee_star_pieces AS pieces
              ON pieces.user_id = inventory.user_id
             AND pieces.card_id = inventory.card_id
            WHERE inventory.user_id = ?
            ORDER BY
                inventory.current_stars DESC,
                star_pieces DESC,
                inventory.card_id ASC
            """,
            (int(user_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def get_support_inventory(user_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                inventory.support_id,
                inventory.copies_owned,
                inventory.crystal_uncaps_used,
                inventory.first_obtained_at,
                inventory.updated_at,
                CASE WHEN displayed.support_id IS NULL THEN 0 ELSE 1 END
                    AS is_displayed,
                displayed.limit_break AS displayed_limit_break
            FROM support_inventory AS inventory
            LEFT JOIN displayed_support_cards AS displayed
              ON displayed.user_id = inventory.user_id
             AND displayed.support_id = inventory.support_id
            WHERE inventory.user_id = ?
              AND (
                inventory.copies_owned > 0
                OR inventory.crystal_uncaps_used > 0
                OR displayed.support_id IS NOT NULL
              )
            ORDER BY
                CASE WHEN displayed.support_id IS NULL THEN 1 ELSE 0 END,
                inventory.copies_owned DESC,
                inventory.support_id ASC
            """,
            (int(user_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def get_items(user_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                item_key,
                quantity,
                updated_at
            FROM items
            WHERE
                user_id = ?
                AND quantity > 0
            ORDER BY item_key ASC
            """,
            (int(user_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def get_item_quantity(user_id, item_key):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT quantity
            FROM items
            WHERE
                user_id = ?
                AND item_key = ?
            """,
            (int(user_id), str(item_key)),
        ).fetchone()
    if row is None:
        return 0
    return int(row["quantity"])


def add_support_copy(connection, user_id, support_id, now):
    connection.execute(
        """
        INSERT INTO support_inventory (
            user_id, support_id, copies_owned, crystal_uncaps_used,
            first_obtained_at, updated_at
        ) VALUES (?, ?, 1, 0, ?, ?)
        ON CONFLICT (user_id, support_id) DO UPDATE SET
            copies_owned = support_inventory.copies_owned + 1,
            updated_at = excluded.updated_at
        """,
        (int(user_id), int(support_id), now, now),
    )


def apply_item_delta(connection, user_id, item_key, amount, now):
    """Apply item changes atomically; return the new count or None if insufficient."""
    user_id = int(user_id)
    amount = int(amount)
    if amount > 0:
        cursor = connection.execute(
            """
            INSERT INTO items (user_id, item_key, quantity, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (user_id, item_key) DO UPDATE SET
                quantity = items.quantity + excluded.quantity,
                updated_at = excluded.updated_at
            RETURNING quantity
            """,
            (user_id, item_key, amount, now),
        )
    elif amount < 0:
        cursor = connection.execute(
            """
            UPDATE items SET quantity = quantity + ?, updated_at = ?
            WHERE user_id = ? AND item_key = ? AND quantity >= ?
            RETURNING quantity
            """,
            (amount, now, user_id, item_key, -amount),
        )
    else:
        raise ValueError("Item change cannot be zero.")
    row = cursor.fetchone()
    return int(row["quantity"]) if row is not None else None


def change_item_quantity(user_id, item_key, amount):
    user_id = int(user_id)
    item_key = str(item_key).strip().lower()
    amount = int(amount)
    if not item_key:
        raise ValueError("An item key is required.")
    if amount == 0:
        raise ValueError("Item change cannot be zero.")
    now = utc_now_string()
    with database_connection() as connection:
        new_quantity = apply_item_delta(connection, user_id, item_key, amount, now)
        if new_quantity is None:
            raise ValueError("Not enough of that item.")
    return new_quantity


def add_item(user_id, item_key, quantity=1):
    quantity = int(quantity)
    if quantity <= 0:
        raise ValueError("Added quantity must be positive.")
    return change_item_quantity(user_id, item_key, quantity)


def consume_item(user_id, item_key, quantity=1):
    quantity = int(quantity)
    if quantity <= 0:
        raise ValueError("Consumed quantity must be positive.")
    return change_item_quantity(user_id, item_key, -quantity)


def get_team(user_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                slot_number,
                trainee_card_id
            FROM teams
            WHERE user_id = ?
            ORDER BY slot_number ASC
            """,
            (int(user_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def get_support_decks(user_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                team_slot,
                deck_slot,
                support_id,
                limit_break
            FROM support_decks
            WHERE user_id = ?
            ORDER BY
                team_slot ASC,
                deck_slot ASC
            """,
            (int(user_id),),
        ).fetchall()
    return [dict(row) for row in rows]
