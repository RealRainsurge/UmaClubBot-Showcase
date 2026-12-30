"""Verify bounded economy history without changing grouping semantics."""
import random
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from Game import database, economy


class RecentEconomyHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / "history.db")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TABLE carat_transactions (
                transaction_id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL, amount INTEGER NOT NULL,
                reason TEXT NOT NULL, created_at TEXT NOT NULL)""")
            db.execute("CREATE INDEX history_user ON carat_transactions(user_id, transaction_id DESC)")
            db.commit()
        self.patch = mock.patch.multiple(
            database, DATABASE_ENGINE="sqlite", DATABASE_PATH=self.path
        )
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def seed(self, recent_first, user=1):
        with database.database_connection() as conn:
            conn.executemany(
                "INSERT INTO carat_transactions(user_id, amount, reason, created_at) VALUES(?, ?, ?, ?)",
                [(user, amount, reason, "2026-01-01") for amount, reason in reversed(recent_first)],
            )

    def test_group_spans_multiple_pages_and_zero_rows_do_not_split_it(self):
        self.seed([(1, "reward")] * 4 + [(-1500, "Trainee 10-pull"),
            (0, "ignored"), (-150, "Trainee single pull")] * 100
            + [(10, "older")]*20)
        self.seed([(500, "other user")], user=2)
        expected = economy.group_economy_transactions(
            economy.get_transaction_history(1, limit=None)
        )[:5]
        actual = economy.get_recent_grouped_transactions(1, 5, batch_size=7)
        self.assertEqual(actual, expected)
        self.assertEqual(actual[4]["pull_count"], 1100)
        self.assertEqual(actual[4]["transaction_count"], 200)

    def test_random_histories_match_full_reference(self):
        rng = random.Random(42)
        reasons = ["Trainee 10-pull", "Trainee single pull", "Support 10-pull", "daily", "claim"]
        self.seed([(rng.choice([-150, -1500, 0, 100]), rng.choice(reasons)) for _ in range(3000)])
        reference = economy.group_economy_transactions(economy.get_transaction_history(1, limit=None))
        for limit in (0, 1, 5, 20, 5000):
            for batch in (1, 9, 64):
                with self.subTest(limit=limit, batch=batch):
                    self.assertEqual(
                        economy.get_recent_grouped_transactions(1, limit, batch_size=batch),
                        reference[:limit],
                    )

    def test_recent_profile_short_circuits_after_one_indexed_page(self):
        self.seed([(1, "daily")] * 10000)
        real_connect = database.connect_database
        statements = []

        def connect():
            conn = real_connect()
            conn.set_trace_callback(statements.append)
            return conn

        with mock.patch.object(database, "connect_database", side_effect=connect) as factory:
            self.assertEqual(len(economy.get_recent_grouped_transactions(1)), 5)
            factory.assert_called_once()
        selects = [sql for sql in statements if sql.startswith("SELECT transaction_id")]
        self.assertEqual(len(selects), 1)
        self.assertIn("LIMIT 64", selects[0])

    def test_zero_only_or_missing_history_returns_empty(self):
        self.seed([(0, "audit")] * 20)
        self.assertEqual(economy.get_recent_grouped_transactions(1), [])
        self.assertEqual(economy.get_recent_grouped_transactions(2), [])


if __name__ == "__main__":
    unittest.main()

