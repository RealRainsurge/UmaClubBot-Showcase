from .accounts import get_player
from .carat_balance import apply_carat_delta, lock_carat_balance
from .database import database_connection, utc_now_string
from .game_config import ALLOW_NEGATIVE_CARAT_BALANCE


class InsufficientCaratsError(ValueError):
    pass


class DuplicateTransactionError(ValueError):
    pass


def get_balance(user_id):
    player = get_player(user_id)
    if player is None:
        raise ValueError("Player account does not exist.")
    return int(player["carats"])


def transaction_exists(user_id, reference_type, reference_id):
    if reference_type is None or reference_id is None:
        return False
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT transaction_id
            FROM carat_transactions
            WHERE
                user_id = ?
                AND reference_type = ?
                AND reference_id = ?
            LIMIT 1
            """,
            (int(user_id), str(reference_type), str(reference_id)),
        ).fetchone()
    return row is not None


def change_carats(user_id, amount, reason, reference_type=None, reference_id=None):
    user_id = int(user_id)
    amount = int(amount)
    reason = str(reason).strip()
    if not reason:
        raise ValueError("A transaction reason is required.")
    if amount == 0:
        raise ValueError("Transaction amount cannot be zero.")
    now = utc_now_string()
    try:
        with database_connection() as connection:
            if amount < 0 and not ALLOW_NEGATIVE_CARAT_BALANCE:
                player = lock_carat_balance(connection, user_id)
                if player is None:
                    raise ValueError("Player account does not exist.")
                if int(player["carats"]) + amount < 0:
                    raise InsufficientCaratsError("The player does not have enough carats.")
            balances = apply_carat_delta(connection, user_id, amount, now)
            if balances is None:
                raise ValueError("Player account does not exist.")
            balance_before, balance_after = balances
            cursor = connection.execute(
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
                    amount,
                    balance_before,
                    balance_after,
                    reason,
                    (str(reference_type) if reference_type is not None else None),
                    (str(reference_id) if reference_id is not None else None),
                    now,
                ),
            )
            transaction_id = cursor.lastrowid
    except Exception as error:
        if error.__class__.__name__ in {"IntegrityError", "UniqueViolation"}:
            raise DuplicateTransactionError(
                "This referenced transaction has already been processed."
            ) from error
        raise
    return {
        "transaction_id": transaction_id,
        "user_id": user_id,
        "amount": amount,
        "balance_before": balance_before,
        "balance_after": balance_after,
        "reason": reason,
        "reference_type": reference_type,
        "reference_id": reference_id,
        "created_at": now,
    }


def add_carats(user_id, amount, reason, reference_type=None, reference_id=None):
    amount = int(amount)
    if amount <= 0:
        raise ValueError("Added carats must be greater than zero.")
    return change_carats(
        user_id=user_id,
        amount=amount,
        reason=reason,
        reference_type=reference_type,
        reference_id=reference_id,
    )


def spend_carats(user_id, amount, reason, reference_type=None, reference_id=None):
    amount = int(amount)
    if amount <= 0:
        raise ValueError("Spent carats must be greater than zero.")
    return change_carats(
        user_id=user_id,
        amount=-amount,
        reason=reason,
        reference_type=reference_type,
        reference_id=reference_id,
    )


def get_transaction_history(user_id, limit=20):
    with database_connection() as connection:
        if limit is None:
            rows = connection.execute(
                """
                SELECT *
                FROM carat_transactions
                WHERE user_id = ?
                ORDER BY transaction_id DESC
                """,
                (int(user_id),),
            ).fetchall()
        else:
            limit = max(1, int(limit))
            rows = connection.execute(
                """
                SELECT *
                FROM carat_transactions
                WHERE user_id = ?
                ORDER BY transaction_id DESC
                LIMIT ?
                """,
                (int(user_id), limit),
            ).fetchall()
    return [dict(row) for row in rows]


def normalize_gacha_transaction_reason(reason):
    reason = str(reason)
    if reason.endswith(" 10-pull"):
        return (reason.removesuffix(" 10-pull"), 10)
    if reason.endswith(" single pull"):
        return (reason.removesuffix(" single pull"), 1)
    return (reason, None)


def group_economy_transactions(transactions, *, limit=None):
    groups = []
    for transaction in transactions:
        amount = int(transaction["amount"])
        if amount == 0:
            continue
        reason = str(transaction["reason"])
        base_reason, pull_count = normalize_gacha_transaction_reason(reason)
        is_gacha_pull = pull_count is not None
        if (
            groups
            and is_gacha_pull
            and groups[-1]["is_gacha_pull"]
            and groups[-1]["base_reason"] == base_reason
        ):
            groups[-1]["amount"] += amount
            groups[-1]["pull_count"] += pull_count
            groups[-1]["transaction_count"] += 1
            continue
        if limit is not None and len(groups) >= limit:
            break
        groups.append(
            {
                "amount": amount,
                "reason": reason,
                "base_reason": base_reason,
                "is_gacha_pull": is_gacha_pull,
                "pull_count": (pull_count if pull_count is not None else 0),
                "transaction_count": 1,
                "created_at": transaction.get("created_at"),
            }
        )
    return groups


def get_recent_grouped_transactions(user_id, limit=5, *, batch_size=64):
    """Read just enough indexed history to complete the requested groups.

    Adjacent gacha pulls can cross a page boundary, so the final group
    must be fully consumed before returning. Zero-value rows never split one.
    """
    limit = max(0, int(limit))
    batch_size = max(1, int(batch_size))
    if limit == 0:
        return []
    with database_connection() as connection:
        def rows():
            before = None
            while True:
                query = (
                    "SELECT transaction_id, amount, reason, created_at "
                    "FROM carat_transactions WHERE user_id = ? AND amount <> 0"
                )
                params = [int(user_id)]
                if before is not None:
                    query += " AND transaction_id < ?"
                    params.append(before)
                query += " ORDER BY transaction_id DESC LIMIT ?"
                params.append(batch_size)
                page = connection.execute(query, tuple(params)).fetchall()
                if not page:
                    return
                for row in page:
                    yield dict(row)
                if len(page) < batch_size:
                    return
                before = int(page[-1]["transaction_id"])

        return group_economy_transactions(rows(), limit=limit)


def grant_once(user_id, amount, reason, reward_type, reward_key):
    return add_carats(
        user_id=user_id,
        amount=amount,
        reason=reason,
        reference_type=reward_type,
        reference_id=reward_key,
    )
