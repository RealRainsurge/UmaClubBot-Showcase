"""Account creation/refresh is atomic and safe under concurrent commands."""
import concurrent.futures
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from Game import accounts, database
from Game.game_config import STARTING_CARATS


def check_concurrent_creation(test, user_id):
    barrier = threading.Barrier(8)
    def create(index):
        barrier.wait(timeout=10)
        return accounts.get_or_create_player(user_id, f"Trainer {index}", "viewer-123")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(create, range(8)))
    test.assertTrue(all(row["user_id"] == user_id for row in rows))
    test.assertTrue(all(row["carats"] == STARTING_CARATS for row in rows))
    with database.database_connection() as conn:
        test.assertEqual(conn.execute("SELECT COUNT(*) FROM players WHERE user_id=?", (user_id,)).fetchone()[0], 1)
        test.assertEqual(conn.execute("SELECT COUNT(*) FROM teams WHERE user_id=?", (user_id,)).fetchone()[0], 3)
        test.assertEqual(conn.execute("SELECT COUNT(*) FROM support_decks WHERE user_id=?", (user_id,)).fetchone()[0], 18)
        conn.execute("UPDATE players SET carats=17 WHERE user_id=?", (user_id,))
    refreshed = accounts.create_player(user_id, "Updated Trainer")
    test.assertEqual(refreshed["display_name"], "Updated Trainer")
    test.assertEqual(refreshed["club_viewer_id"], "viewer-123")
    test.assertEqual(refreshed["carats"], 17)


class AtomicPlayerAccountTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.multiple(
            database, DATABASE_ENGINE="sqlite", DATABASE_PATH=str(Path(tmp.name)/"game.db")
        )
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_concurrent_first_use_creates_exactly_one_account_and_slots(self):
        check_concurrent_creation(self, 731)


if __name__ == "__main__":
    unittest.main()

