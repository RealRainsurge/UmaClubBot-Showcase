"""Outing reads rely on the migrated schema, never perform initialization."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Game import accounts, database, outing


def check_outing_summary(test, user_id):
    accounts.create_player(user_id, "Synthetic angler")
    empty = {"total_fish_caught": 0, "perfect_casts": 0,
             "kohaku_koi_caught": 0, "fishing_coins": 0}
    test.assertEqual(outing.get_fishing_stats(user_id), empty)
    test.assertEqual(outing.get_outing_summary(user_id), {**empty, "fish_owned": 0})
    now = "2026-01-01T00:00:00+00:00"
    with database.database_connection() as conn:
        conn.execute("INSERT INTO items(user_id,item_key,quantity,updated_at) VALUES(?,?,?,?)",
                     (user_id, "fishing_coins", 8, now))
        conn.execute("INSERT INTO fishing_stats(user_id,total_fish_caught,perfect_casts,updated_at) VALUES(?,?,?,?)",
                     (user_id, 50, 3, now))
        conn.executemany(
            "INSERT INTO fish_inventory(user_id,fish_key,quantity,lifetime_caught,updated_at) VALUES(?,?,?,?,?)",
            [(user_id, "kohaku_koi", 2, 10, now), (user_id, "test_fish", 4, 15, now),
             (user_id, "sold_out", 0, 25, now)]
        )
    with mock.patch.object(outing, "initialize_outing_tables") as init, \
         mock.patch.object(outing, "database_connection", wraps=database.database_connection) as connect:
        stats = outing.get_outing_summary(user_id)
        test.assertEqual(stats, {"total_fish_caught": 50, "perfect_casts": 3,
                                "kohaku_koi_caught": 10, "fishing_coins": 8, "fish_owned": 6})
        connect.assert_called_once()
        init.assert_not_called()
    test.assertEqual(outing.get_fishing_coin_count(user_id), 8)
    test.assertEqual(outing.get_fishing_stats(user_id), {k: v for k, v in stats.items() if k != "fish_owned"})
    test.assertEqual(len(outing.get_fish_inventory(user_id)), 2)
    test.assertEqual(len(outing.get_fish_inventory(user_id, include_zero=True)), 3)


class OutingReadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patch = mock.patch.multiple(
            database, DATABASE_ENGINE="sqlite", DATABASE_PATH=str(Path(temp.name)/"game.db")
        )
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_migrated_database_summary_uses_single_connection(self):
        check_outing_summary(self, 554)

    def test_test_mode_performance_does_not_open_database(self):
        with mock.patch.object(outing, "database_connection") as connect:
            status = outing.get_performance_status(10, test_mode=True)
            self.assertEqual(status["coins_available"], outing.TEST_OUTING_COINS_PER_PERFORMANCE)
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()

