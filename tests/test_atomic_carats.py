"""Concurrent balance writers preserve the ledger on both real DB engines."""
import concurrent.futures
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from Game import accounts, database, economy, monthly_economy, real_gacha, rewards, weekly_economy


def _concurrently(fn, count=8):
    barrier = threading.Barrier(count)

    def invoke(index):
        barrier.wait(timeout=15)
        return fn(index)

    with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(invoke, range(count)))


def check_carat_concurrency(test, user_id):
    accounts.create_player(user_id, "Synthetic ledger")
    now = database.utc_now_string()
    with database.database_connection() as conn:
        conn.execute("UPDATE players SET carats=100 WHERE user_id=?", (user_id,))
        club = conn.execute(
            "INSERT INTO clubs(circle_id,club_name,status,created_at,updated_at) "
            "VALUES(?,?,'active',?,?)",
            (f"ledger-test-{user_id}", "Test club", now, now),
        ).lastrowid
    try:
        def credit(index):
            if index % 3 == 0:
                return economy.add_carats(user_id, 25, "synthetic credit", "test", str(index))
            with database.database_connection() as conn:
                if index % 3 == 1:
                    return rewards._grant_carats(
                        conn, user_id, 25, "synthetic reward", "test", str(index), now
                    )
                return monthly_economy._apply_positive_carat_reward(
                    conn, user_id=user_id, amount=25, reason="synthetic month",
                    reference_type="test", reference_id=str(index),
                    source_club_id=club, source_period_key="2026-01", now=now,
                )

        _concurrently(credit)
        test.assertEqual(economy.get_balance(user_id), 300)

        def duplicate(_index):
            try:
                economy.add_carats(user_id, 10, "once only", "duplicate", "same")
                return True
            except economy.DuplicateTransactionError:
                return False

        test.assertEqual(sum(_concurrently(duplicate)), 1)
        test.assertEqual(economy.get_balance(user_id), 310)

        def spend(index):
            try:
                if index % 2 == 0:
                    economy.change_carats(user_id, -100, "synthetic spend", "spend", str(index))
                else:
                    with database.database_connection() as conn:
                        real_gacha.consume_carats(conn, user_id, 100, "synthetic draw", str(index), now)
                return True
            except ValueError as exc:
                if not ("enough carats" in str(exc) or "only have" in str(exc)):
                    raise
                return False

        test.assertEqual(sum(_concurrently(spend)), 3)
        test.assertEqual(economy.get_balance(user_id), 10)

        def penalize(index):
            with database.database_connection() as conn:
                return weekly_economy._apply_carat_adjustment(
                    conn, user_id=user_id, calculated_adjustment=-7,
                    reason="synthetic penalty", reference_type="penalty",
                    reference_id=str(index), source_club_id=club,
                    source_period_key="2026-01", now=now,
                )["applied_adjustment"]

        test.assertEqual(sum(_concurrently(penalize)), -10)
        test.assertEqual(economy.get_balance(user_id), 0)
        with database.database_connection() as conn:
            rows = conn.execute(
                "SELECT amount,balance_before,balance_after FROM carat_transactions "
                "WHERE user_id=? ORDER BY transaction_id", (user_id,),
            ).fetchall()
        test.assertEqual(len(rows), 20)
        balance = 100
        for row in rows:
            test.assertEqual(row["balance_before"], balance)
            balance += row["amount"]
            test.assertEqual(row["balance_after"], balance)
        test.assertEqual(balance, 0)
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM players WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM clubs WHERE club_id=?", (club,))


class AtomicCaratTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.multiple(
            database, DATABASE_ENGINE="sqlite", DATABASE_PATH=str(Path(tmp.name)/"game.db")
        )
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_concurrent_credits_debits_and_penalties(self):
        check_carat_concurrency(self, 914)
