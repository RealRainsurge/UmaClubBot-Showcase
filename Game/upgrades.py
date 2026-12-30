from .carat_balance import lock_carat_balance
from .database import database_connection, utc_now_string
from .inventory import apply_item_delta
from .star_pieces import get_star_unlock_info, star_unlock_trainee


def get_trainee_upgrade_info(user_id, card_id):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT base_stars
            FROM trainee_inventory
            WHERE user_id = ? AND card_id = ?
            """,
            (int(user_id), int(card_id)),
        ).fetchone()
    if row is None:
        return None
    data = get_star_unlock_info(user_id, card_id, row["base_stars"])
    data["upgrade_cost"] = data["cost"]
    data["available_star_pieces"] = data["star_pieces"]
    data["can_upgrade"] = data["can_unlock"]
    return data


def star_up_trainee(user_id, card_id):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT base_stars
            FROM trainee_inventory
            WHERE user_id = ? AND card_id = ?
            """,
            (int(user_id), int(card_id)),
        ).fetchone()
    if row is None:
        raise ValueError("You do not own that trainee.")
    return star_unlock_trainee(user_id, card_id, row["base_stars"])


SUPPORT_CRYSTAL_ITEM_KEYS = {2: "sr_uncap_crystals", 3: "ssr_uncap_crystals"}


def get_support_upgrade_info(user_id, support_id, rarity):
    rarity = int(rarity)
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT
                support_id,
                copies_owned,
                crystal_uncaps_used
            FROM support_inventory
            WHERE
                user_id = ?
                AND support_id = ?
            """,
            (int(user_id), int(support_id)),
        ).fetchone()
        if row is None:
            return None
        crystal_item_key = SUPPORT_CRYSTAL_ITEM_KEYS.get(rarity)
        if crystal_item_key:
            crystal_row = connection.execute(
                """
                SELECT quantity
                FROM items
                WHERE
                    user_id = ?
                    AND item_key = ?
                """,
                (int(user_id), crystal_item_key),
            ).fetchone()
            crystals_available = int(crystal_row["quantity"]) if crystal_row else 0
        else:
            crystals_available = 0
    data = dict(row)
    effective_copies = int(data["copies_owned"]) + int(data["crystal_uncaps_used"])
    maximum_single_instance_lb = min(4, max(0, effective_copies - 1))
    data["rarity"] = rarity
    data["effective_copies"] = effective_copies
    data["maximum_single_instance_lb"] = maximum_single_instance_lb
    data["crystals_available"] = crystals_available
    data["crystal_item_key"] = crystal_item_key
    data["is_crystal_eligible"] = crystal_item_key is not None
    return data


def apply_support_uncap_crystals(user_id, support_id, rarity, amount):
    user_id = int(user_id)
    support_id = int(support_id)
    rarity = int(rarity)
    amount = int(amount)
    if amount <= 0:
        raise ValueError("Crystal amount must be positive.")
    crystal_item_key = SUPPORT_CRYSTAL_ITEM_KEYS.get(rarity)
    if crystal_item_key is None:
        raise ValueError(
            "Only SR and SSR supports can use the currently available crystals."
        )
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        support = connection.execute(
            """
            SELECT
                copies_owned,
                crystal_uncaps_used
            FROM support_inventory
            WHERE
                user_id = ?
                AND support_id = ?
            """,
            (user_id, support_id),
        ).fetchone()
        if support is None:
            raise ValueError("You do not own that support card.")
        if apply_item_delta(connection, user_id, crystal_item_key, -amount, now) is None:
            raise ValueError(f"You need {amount:,} crystals, but do not have enough.")
        connection.execute(
            """
            UPDATE support_inventory
            SET
                crystal_uncaps_used =
                    crystal_uncaps_used + ?,
                updated_at = ?
            WHERE
                user_id = ?
                AND support_id = ?
            """,
            (amount, now, user_id, support_id),
        )
    return get_support_upgrade_info(user_id, support_id, rarity)
