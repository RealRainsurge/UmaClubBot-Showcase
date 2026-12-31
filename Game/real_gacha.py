from collections import OrderedDict

from gacha.gacha_banners import get_banner, normalize_gacha_type
from gacha.gacha_engine import (
    build_weighted_pool,
    roll_one_from_prepared_pool,
    roll_ten_from_prepared_pool,
)

from .carat_balance import lock_carat_balance
from .database import database_connection, utc_now_string
from .enhanced_gacha import roll_enhanced_batch
from .game_config import CARATS_PER_PULL, EXCHANGE_COST, TEN_PULL_COST
from .inventory import add_support_copy, apply_item_delta
from .star_pieces import acquire_trainee

TICKET_ITEM_KEYS = {
    "trainee": "trainee_single_tickets",
    "support": "support_single_tickets",
}


class PermanentGachaSession:
    def __init__(self, owner_id, gacha_type, banner_number=None):
        normalized_type = normalize_gacha_type(gacha_type)
        if normalized_type is None:
            raise ValueError("Gacha type must be trainee or support.")
        banner = get_banner(normalized_type, banner_number)
        if not banner:
            raise ValueError("The requested banner does not exist.")
        self.owner_id = int(owner_id)
        self.gacha_type = normalized_type
        self.banner_number = int(banner["display_number"])
        self.banner_data = banner
        self.pool = build_weighted_pool(banner, normalized_type)
        self.latest_results = []
        self.session_pulls = 0
        self.session_high_rarity_count = 0
        self.session_high_rarity_collection = OrderedDict()

    @property
    def type_label(self):
        if self.gacha_type == "trainee":
            return "Trainee"
        return "Support"

    @property
    def high_rarity_label(self):
        if self.gacha_type == "trainee":
            return "3★"
        return "SSR"

    def generate_results(self, amount):
        if amount == 1:
            pull_data = roll_one_from_prepared_pool(
                self.gacha_type, self.banner_data, self.pool
            )
        elif amount == 10:
            pull_data = roll_ten_from_prepared_pool(
                self.gacha_type, self.banner_data, self.pool
            )
        else:
            raise ValueError("Draw amount must be 1 or 10.")
        return pull_data["results"]

    def generate_enhanced_results(self, amount):
        amount = int(amount)
        if amount not in {1, 10}:
            raise ValueError("Enhanced draw amount must be 1 or 10.")
        return roll_enhanced_batch(
            self.gacha_type,
            amount,
            banner=self.banner_data,
        )

    def record_results(self, results):
        self.latest_results = list(results)
        self.session_pulls += len(results)
        for result in results:
            if int(result.get("rarity", 0)) != 3:
                continue
            self.session_high_rarity_count += 1
            card_id = int(result["id"])
            if card_id not in self.session_high_rarity_collection:
                self.session_high_rarity_collection[card_id] = {
                    "display_name": result["display_name"],
                    "count": 0,
                }
            self.session_high_rarity_collection[card_id]["count"] += 1

    def get_exchange_choices(self):
        choices = {}
        for card in self.pool:
            if not card.get("pickup", False):
                continue
            if int(card.get("rarity", 0)) != 3:
                continue
            choices[int(card["id"])] = card.copy()
        return list(choices.values())

    def format_latest_results(self):
        if not self.latest_results:
            return "No permanent pulls made in this session yet."
        lines = []
        for index, result in enumerate(self.latest_results, start=1):
            line = (
                f"**{index}.** {result['display_name']}"
                + (" 🌟" if result.get("pickup", False) else "")
            )
            awarded = int(result.get("star_pieces_awarded", 0))
            details = []
            if result.get("newly_unlocked", False):
                details.append("**New!**")
            if awarded:
                details.append(f"**+{awarded} Star Pieces**")
            if details:
                line += " — " + " • ".join(details)
            lines.append(line)
        return "\n".join(lines)

    def format_high_rarity_collection(self):
        if not self.session_high_rarity_collection:
            return "None yet."
        lines = []
        for entry in self.session_high_rarity_collection.values():
            if entry["count"] > 1:
                lines.append(f"• {entry['display_name']} ×{entry['count']}")
            else:
                lines.append(f"• {entry['display_name']}")
        return "\n".join(lines)


def get_exchange_points(user_id, gacha_type, banner_number, connection=None):
    owns_connection = connection is None
    if owns_connection:
        context = database_connection()
        connection = context.__enter__()
    try:
        row = connection.execute(
            """
            SELECT points
            FROM exchange_points
            WHERE
                user_id = ?
                AND gacha_type = ?
                AND banner_number = ?
            """,
            (int(user_id), str(gacha_type), int(banner_number)),
        ).fetchone()
        if row is None:
            return 0
        return int(row["points"])
    finally:
        if owns_connection:
            context.__exit__(None, None, None)


def get_ticket_count(user_id, gacha_type, connection=None):
    item_key = TICKET_ITEM_KEYS[gacha_type]
    owns_connection = connection is None
    if owns_connection:
        context = database_connection()
        connection = context.__enter__()
    try:
        row = connection.execute(
            """
            SELECT quantity
            FROM items
            WHERE
                user_id = ?
                AND item_key = ?
            """,
            (int(user_id), item_key),
        ).fetchone()
        if row is None:
            return 0
        return int(row["quantity"])
    finally:
        if owns_connection:
            context.__exit__(None, None, None)


def add_trainee_result(
    connection,
    user_id,
    result,
    now,
    *,
    spotlight_eligible,
    reference_id,
    star_piece_reward=None,
):
    return acquire_trainee(
        connection,
        user_id=user_id,
        result=result,
        now=now,
        spotlight_eligible=spotlight_eligible,
        reference_type="trainee_acquisition",
        reference_id=reference_id,
        star_piece_reward=star_piece_reward,
    )


def add_support_result(connection, user_id, result, now):
    add_support_copy(connection, user_id, result["id"], now)


def store_results(
    connection,
    user_id,
    gacha_type,
    results,
    now,
    *,
    spotlight_eligible=True,
    reference_prefix,
    star_piece_reward=None,
):
    for index, result in enumerate(results, start=1):
        if gacha_type == "trainee":
            add_trainee_result(
                connection,
                user_id,
                result,
                now,
                spotlight_eligible=spotlight_eligible,
                reference_id=f"{reference_prefix}:{index}",
                star_piece_reward=star_piece_reward,
            )
        else:
            add_support_result(connection, user_id, result, now)


def record_gacha_pull_history(
    connection,
    *,
    user_id,
    draw_id,
    gacha_type,
    banner_number,
    payment_method,
    results,
    now,
):
    for index, result in enumerate(results, start=1):
        connection.execute(
            """
            INSERT INTO gacha_pull_history (
                user_id, draw_id, result_index, gacha_type, banner_number,
                card_id, rarity, is_spotlight, was_duplicate,
                star_pieces_awarded, payment_method, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(user_id),
                str(draw_id),
                index,
                str(gacha_type),
                int(banner_number),
                int(result["id"]),
                int(result["rarity"]),
                int(bool(result.get("pickup", False))),
                int(bool(result.get("was_duplicate", False))),
                int(result.get("star_pieces_awarded", 0)),
                str(payment_method),
                str(now),
            ),
        )


def add_exchange_points(connection, user_id, gacha_type, banner_number, amount, now):
    connection.execute(
        """
        INSERT INTO exchange_points (
            user_id,
            gacha_type,
            banner_number,
            points,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?)

        ON CONFLICT (
            user_id,
            gacha_type,
            banner_number
        )
        DO UPDATE SET
            points = exchange_points.points + excluded.points,
            updated_at = excluded.updated_at
        """,
        (user_id, gacha_type, banner_number, int(amount), now),
    )


def consume_tickets(connection, user_id, gacha_type, amount, now):
    item_key = TICKET_ITEM_KEYS[gacha_type]
    amount = int(amount)
    if amount <= 0:
        raise ValueError("Ticket amount must be positive.")
    if apply_item_delta(connection, user_id, item_key, -amount, now) is None:
        raise ValueError(
            f"You need {amount} "
            f"{gacha_type} ticket" + ("" if amount == 1 else "s") + "."
        )


def consume_enhanced_ticket(connection, user_id, gacha_type, amount, now):
    amount = int(amount)
    if amount <= 0:
        raise ValueError("Enhanced ticket amount must be positive.")
    gacha_type = str(gacha_type).strip().lower()
    if gacha_type == "trainee":
        item_key = "enhanced_trainee_pulls"
    elif gacha_type == "support":
        item_key = "enhanced_support_pulls"
    else:
        raise ValueError("Invalid gacha type.")
    if apply_item_delta(connection, user_id, item_key, -amount, now) is None:
        raise ValueError("You do not have enough enhanced scout tickets.")


def consume_carats(connection, user_id, amount, reason, reference_id, now):
    player = lock_carat_balance(connection, user_id)
    if player is None:
        raise ValueError("Game account does not exist.")
    balance_before = int(player["carats"])
    if balance_before < amount:
        raise ValueError(
            f"You need {amount:,} carats, but only have {balance_before:,}."
        )
    balance_after = balance_before - amount
    connection.execute(
        """
        UPDATE players
        SET
            carats = ?,
            updated_at = ?
        WHERE user_id = ?
        """,
        (balance_after, now, user_id),
    )
    connection.execute(
        """
        INSERT INTO carat_transactions (
            user_id,
            amount,
            balance_before,
            balance_after,
            reason,
            reference_type,
            reference_id,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            -amount,
            balance_before,
            balance_after,
            reason,
            "permanent_gacha",
            reference_id,
            now,
        ),
    )


def perform_permanent_draw(session, amount, payment_method):
    amount = int(amount)
    payment_method = str(payment_method).strip().lower()
    if amount not in {1, 10}:
        raise ValueError("Draw amount must be 1 or 10.")
    if payment_method not in {"carats", "tickets", "enhanced_ticket"}:
        raise ValueError(
            "Payment method must be carats, tickets, or an enhanced ticket."
        )
    if payment_method == "enhanced_ticket":
        results = session.generate_enhanced_results(amount)
    else:
        results = session.generate_results(amount)
    now = utc_now_string()
    draw_id = (
        f"{session.owner_id}:{session.gacha_type}:"
        f"{session.banner_number}:{now}"
    )
    with database_connection() as connection:
        if lock_carat_balance(connection, session.owner_id) is None:
            raise ValueError("Game account does not exist.")
        if payment_method == "carats":
            cost = CARATS_PER_PULL if amount == 1 else TEN_PULL_COST
            consume_carats(
                connection=connection,
                user_id=session.owner_id,
                amount=cost,
                reason=(
                    f"{session.type_label} banner "
                    f"#{session.banner_number} "
                    f"{amount}-pull"
                ),
                reference_id=(
                    draw_id
                ),
                now=now,
            )
        elif payment_method == "tickets":
            consume_tickets(
                connection=connection,
                user_id=session.owner_id,
                gacha_type=session.gacha_type,
                amount=amount,
                now=now,
            )
        elif payment_method == "enhanced_ticket":
            consume_enhanced_ticket(
                connection=connection,
                user_id=session.owner_id,
                gacha_type=session.gacha_type,
                amount=amount,
                now=now,
            )
        store_results(
            connection=connection,
            user_id=session.owner_id,
            gacha_type=session.gacha_type,
            results=results,
            now=now,
            spotlight_eligible=True,
            reference_prefix=draw_id,
        )
        record_gacha_pull_history(
            connection,
            user_id=session.owner_id,
            draw_id=draw_id,
            gacha_type=session.gacha_type,
            banner_number=session.banner_number,
            payment_method=payment_method,
            results=results,
            now=now,
        )
        add_exchange_points(
            connection=connection,
            user_id=session.owner_id,
            gacha_type=session.gacha_type,
            banner_number=session.banner_number,
            amount=amount,
            now=now,
        )
    session.record_results(results)
    return results


def exchange_permanent_card(session, card_id):
    card_id = int(card_id)
    choices = session.get_exchange_choices()
    selected = next((card for card in choices if int(card["id"]) == card_id), None)
    if selected is None:
        raise ValueError("That card is not exchangeable on this banner.")
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, session.owner_id) is None:
            raise ValueError("Game account does not exist.")
        exchanged = connection.execute(
            """
            UPDATE exchange_points
            SET points = points - ?, updated_at = ?
            WHERE user_id = ? AND gacha_type = ? AND banner_number = ?
              AND points >= ?
            """,
            (EXCHANGE_COST, now, session.owner_id, session.gacha_type,
             session.banner_number, EXCHANGE_COST),
        )
        if exchanged.rowcount != 1:
            raise ValueError(f"You need {EXCHANGE_COST} Exchange Points.")
        store_results(
            connection=connection,
            user_id=session.owner_id,
            gacha_type=session.gacha_type,
            results=[selected],
            now=now,
            spotlight_eligible=False,
            reference_prefix=(
                f"exchange:{session.owner_id}:{session.gacha_type}:"
                f"{session.banner_number}:{now}"
            ),
            star_piece_reward=(90 if session.gacha_type == "trainee" else None),
        )
    # The exchanged card appears in the session collection,
    # but does not increase pull count.
    session.latest_results = [selected]
    if int(selected.get("rarity", 0)) == 3:
        session.session_high_rarity_count += 1
        card_id = int(selected["id"])
        if card_id not in session.session_high_rarity_collection:
            session.session_high_rarity_collection[card_id] = {
                "display_name": selected["display_name"],
                "count": 0,
            }
        session.session_high_rarity_collection[card_id]["count"] += 1
    return selected
