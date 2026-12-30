"""Transaction-local balance mutations for the carat ledger.

Callers must write the corresponding ledger entry in the same transaction.
"""
from . import database


def apply_carat_delta(connection, user_id, amount, now):
    """Atomically apply a signed delta and return (before, after), or None.

    This primitive does not enforce spending policy: corrections may
    intentionally make balances negative. Callers that need a limit must
    first lock the current balance and validate it.
    """
    amount = int(amount)
    cursor = connection.execute(
        "UPDATE players SET carats = carats + ?, updated_at = ? "
        "WHERE user_id = ? RETURNING carats",
        (amount, now, int(user_id)),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    after = int(row["carats"])
    return after - amount, after


def lock_carat_balance(connection, user_id):
    """Read the balance while preventing other writers until commit."""
    if database.DATABASE_ENGINE == "postgresql":
        return connection.execute(
            "SELECT carats FROM players WHERE user_id = ? FOR NO KEY UPDATE",
            (int(user_id),),
        ).fetchone()
    # SQLite's writer lock is database-wide. A no-op update obtains it
    # even in an already-open transaction, without changing the balance.
    return connection.execute(
        "UPDATE players SET carats = carats WHERE user_id = ? RETURNING carats",
        (int(user_id),),
    ).fetchone()
