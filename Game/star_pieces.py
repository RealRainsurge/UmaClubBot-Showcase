"""Trainee Star Piece balances, acquisition rewards, and Star unlocks."""

from contextlib import nullcontext

from .carat_balance import lock_carat_balance
from .database import database_connection, utc_now_string
from .game_config import (
    MAX_TRAINEE_STARS,
    TRAINEE_DUPLICATE_STAR_PIECES,
    TRAINEE_SPOTLIGHT_THREE_STAR_PIECES,
    TRAINEE_STAR_UPGRADE_COSTS,
    TRAINEE_UNLOCK_STAR_PIECE_COSTS,
)


def _connection_scope(connection):
    if connection is None:
        return database_connection()
    return nullcontext(connection)


def get_star_piece_balance(user_id, card_id, connection=None):
    with _connection_scope(connection) as active_connection:
        row = active_connection.execute(
            """
            SELECT quantity
            FROM trainee_star_pieces
            WHERE user_id = ? AND card_id = ?
            """,
            (int(user_id), int(card_id)),
        ).fetchone()
    return int(row["quantity"]) if row is not None else 0


def get_star_piece_inventory(user_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT card_id, quantity, updated_at
            FROM trainee_star_pieces
            WHERE user_id = ? AND quantity > 0
            ORDER BY quantity DESC, card_id ASC
            """,
            (int(user_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def change_star_pieces(
    connection,
    *,
    user_id,
    card_id,
    amount,
    reason,
    reference_type=None,
    reference_id=None,
    now=None,
):
    """Atomically change one balance and append its auditable ledger row."""
    user_id = int(user_id)
    card_id = int(card_id)
    amount = int(amount)
    now = str(now or utc_now_string())
    if amount == 0:
        return get_star_piece_balance(user_id, card_id, connection=connection)
    if lock_carat_balance(connection, user_id) is None:
        raise ValueError("Game account does not exist.")
    if reference_type is not None and reference_id is not None:
        existing = connection.execute(
            """
            SELECT balance_after
            FROM star_piece_transactions
            WHERE
                user_id = ?
                AND card_id = ?
                AND reference_type = ?
                AND reference_id = ?
            """,
            (
                user_id,
                card_id,
                str(reference_type),
                str(reference_id),
            ),
        ).fetchone()
        if existing is not None:
            return int(existing["balance_after"])
    balance_before = get_star_piece_balance(
        user_id, card_id, connection=connection
    )
    balance_after = balance_before + amount
    if balance_after < 0:
        raise ValueError(
            f"You need {-amount:,} Star Pieces, but only have "
            f"{balance_before:,}."
        )
    connection.execute(
        """
        INSERT INTO trainee_star_pieces (
            user_id, card_id, quantity, updated_at
        ) VALUES (?, ?, ?, ?)
        ON CONFLICT (user_id, card_id)
        DO UPDATE SET
            quantity = excluded.quantity,
            updated_at = excluded.updated_at
        """,
        (user_id, card_id, balance_after, now),
    )
    connection.execute(
        """
        INSERT INTO star_piece_transactions (
            user_id, card_id, amount, balance_before, balance_after,
            reason, reference_type, reference_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            card_id,
            amount,
            balance_before,
            balance_after,
            str(reason),
            str(reference_type) if reference_type is not None else None,
            str(reference_id) if reference_id is not None else None,
            now,
        ),
    )
    return balance_after


def duplicate_piece_reward(rarity, is_spotlight=False):
    rarity = int(rarity)
    if rarity == 3 and bool(is_spotlight):
        return TRAINEE_SPOTLIGHT_THREE_STAR_PIECES
    try:
        return TRAINEE_DUPLICATE_STAR_PIECES[rarity]
    except KeyError as error:
        raise ValueError("Trainee rarity must be between 1★ and 3★.") from error


def acquire_trainee(
    connection,
    *,
    user_id,
    result,
    now,
    spotlight_eligible,
    reference_type,
    reference_id,
    star_piece_reward=None,
):
    """Unlock a trainee and grant Pieces for every acquisition."""
    user_id = int(user_id)
    card_id = int(result["id"])
    rarity = int(result["rarity"])
    if lock_carat_balance(connection, user_id) is None:
        raise ValueError("Game account does not exist.")
    existing = connection.execute(
        """
        SELECT 1
        FROM trainee_inventory
        WHERE user_id = ? AND card_id = ?
        """,
        (user_id, card_id),
    ).fetchone()
    newly_unlocked = existing is None
    if newly_unlocked:
        connection.execute(
            """
            INSERT INTO trainee_inventory (
                user_id, card_id, copies_owned, duplicates_spent,
                current_stars, base_stars, first_obtained_at, updated_at
            ) VALUES (?, ?, 1, 0, ?, ?, ?, ?)
            """,
            (user_id, card_id, rarity, rarity, now, now),
        )
    is_spotlight = bool(spotlight_eligible and result.get("pickup", False))
    awarded = (
        int(star_piece_reward)
        if star_piece_reward is not None
        else duplicate_piece_reward(rarity, is_spotlight=is_spotlight)
    )
    change_star_pieces(
        connection,
        user_id=user_id,
        card_id=card_id,
        amount=awarded,
        reason=(
            f"{rarity}★ trainee acquisition"
            + (" spotlight reward" if is_spotlight else " reward")
        ),
        reference_type=reference_type,
        reference_id=reference_id,
        now=now,
    )
    result["newly_unlocked"] = newly_unlocked
    result["was_duplicate"] = not newly_unlocked
    result["star_pieces_awarded"] = awarded
    return result


def get_star_unlock_info(user_id, card_id, base_stars):
    user_id = int(user_id)
    card_id = int(card_id)
    base_stars = int(base_stars)
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT current_stars, base_stars
            FROM trainee_inventory
            WHERE user_id = ? AND card_id = ?
            """,
            (user_id, card_id),
        ).fetchone()
        balance = get_star_piece_balance(
            user_id, card_id, connection=connection
        )
    if row is None:
        cost = TRAINEE_UNLOCK_STAR_PIECE_COSTS[base_stars]
        return {
            "owned": False,
            "current_stars": None,
            "base_stars": base_stars,
            "target_stars": base_stars,
            "star_pieces": balance,
            "cost": cost,
            "action": "unlock",
            "can_unlock": balance >= cost,
        }
    current_stars = int(row["current_stars"])
    cost = (
        None
        if current_stars >= MAX_TRAINEE_STARS
        else TRAINEE_STAR_UPGRADE_COSTS[current_stars]
    )
    return {
        "owned": True,
        "current_stars": current_stars,
        "base_stars": int(row["base_stars"]),
        "target_stars": (
            current_stars if cost is None else current_stars + 1
        ),
        "star_pieces": balance,
        "cost": cost,
        "action": "upgrade",
        "can_unlock": cost is not None and balance >= cost,
    }


def star_unlock_trainee(
    user_id,
    card_id,
    base_stars,
    *,
    expected_target_stars=None,
):
    user_id = int(user_id)
    card_id = int(card_id)
    base_stars = int(base_stars)
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        row = connection.execute(
            """
            SELECT current_stars, base_stars
            FROM trainee_inventory
            WHERE user_id = ? AND card_id = ?
            """,
            (user_id, card_id),
        ).fetchone()
        if row is None:
            cost = TRAINEE_UNLOCK_STAR_PIECE_COSTS[base_stars]
            target_stars = base_stars
            action = "unlock"
        else:
            current_stars = int(row["current_stars"])
            if current_stars >= MAX_TRAINEE_STARS:
                raise ValueError("That trainee is already 5★.")
            cost = TRAINEE_STAR_UPGRADE_COSTS[current_stars]
            target_stars = current_stars + 1
            action = "upgrade"
        if (
            expected_target_stars is not None
            and target_stars != int(expected_target_stars)
        ):
            raise ValueError(
                "That trainee's Star state changed. Run !starunlock again."
            )
        change_star_pieces(
            connection,
            user_id=user_id,
            card_id=card_id,
            amount=-cost,
            reason=(
                f"Trainee unlock at {target_stars}★"
                if action == "unlock"
                else f"Trainee Star upgrade to {target_stars}★"
            ),
            reference_type="star_unlock",
            reference_id=f"{card_id}:{target_stars}",
            now=now,
        )
        if action == "unlock":
            connection.execute(
                """
                INSERT INTO trainee_inventory (
                    user_id, card_id, copies_owned, duplicates_spent,
                    current_stars, base_stars, first_obtained_at, updated_at
                ) VALUES (?, ?, 1, 0, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    card_id,
                    base_stars,
                    base_stars,
                    now,
                    now,
                ),
            )
        else:
            connection.execute(
                """
                UPDATE trainee_inventory
                SET current_stars = ?, updated_at = ?
                WHERE user_id = ? AND card_id = ?
                """,
                (target_stars, now, user_id, card_id),
            )
    result = get_star_unlock_info(user_id, card_id, base_stars)
    result["completed_action"] = action
    return result
