"""
One-time repair for clearing every negative Carat balance to zero.

Examples:
    -500 -> 0
    -1   -> 0

Run this once from the UmaClubBot folder:
    python -m scripts.maintenance.fix_negative_balances

The script is safe to run again: accounts that are already non-negative
are left unchanged. It records an economy transaction for every repair.
"""

from Game.database import database_connection, initialize_database, utc_now_string


def repair_negative_balances():
    repaired = []
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT user_id, display_name, carats
            FROM players
            WHERE carats < 0
            ORDER BY user_id
            """
        ).fetchall()
        now = utc_now_string()
        for row in rows:
            user_id = int(row["user_id"])
            before = int(row["carats"])
            after = 0
            amount = after - before
            connection.execute(
                """
                UPDATE players
                SET carats = ?, updated_at = ?
                WHERE user_id = ? AND carats = ?
                """,
                (after, now, user_id, before),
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
                    amount,
                    before,
                    after,
                    "One-time negative balance reset to zero",
                    "negative_balance_conversion",
                    str(user_id),
                    now,
                ),
            )
            repaired.append(
                {
                    "user_id": user_id,
                    "display_name": row["display_name"],
                    "before": before,
                    "after": after,
                }
            )
    return repaired


if __name__ == "__main__":
    initialize_database()
    results = repair_negative_balances()
    if not results:
        print("No negative balances were found. Nothing changed.")
    else:
        for result in results:
            print(
                f"{result['display_name']} ({result['user_id']}): "
                f"{result['before']:,} -> {result['after']:,} Carats"
            )
        print(f"Repaired {len(results)} account(s). You may now delete this script.")
