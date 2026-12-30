"""Real concurrent outing transactions: no duplicated rewards or stale casts."""
import concurrent.futures
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from Game import accounts, database, outing
from Game.game_config import DAILY_REWARDS, STARTING_CARATS


def _race(fn, n=4):
    barrier = threading.Barrier(n)
    def run(_index):
        barrier.wait(timeout=10)
        try:
            return ("ok", fn())
        except ValueError as exc:
            return ("rejected", str(exc))
    with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(run, range(n)))


def check_concurrent_outing(test, user_id):
    accounts.create_player(user_id, "Synthetic angler", "angler-viewer")
    now = "2026-01-01T00:00:00+00:00"
    with database.database_connection() as conn:
        metadata_present = conn.execute(
            "SELECT 1 FROM game_metadata WHERE key='economy_launch_timestamp'"
        ).fetchone() is not None
        club_id = conn.execute(
            "INSERT INTO clubs(circle_id,club_name,status,created_at,updated_at) VALUES(?,?,'active',?,?)",
            (f"outing-test-{user_id}", "Test club", now, now)
        ).lastrowid
    try:
        checkpoints = [{"club_id": club_id, "checkpoint_id": "daily:2026-01:day-1",
                        "checkpoint_date": "2026-01-01", "fan_gain": 1_600_000}]
        checkpoint_barrier = threading.Barrier(4)

        def load(*args, **kwargs):
            checkpoint_barrier.wait(timeout=10)
            return checkpoints

        with mock.patch.object(outing, "get_recent_checkpoints_for_viewer", side_effect=load):
            claims = _race(lambda: outing.claim_fishing_coins(user_id))
        succeeded = [value for status, value in claims if status == "ok"]
        test.assertEqual(len(succeeded), 1)
        test.assertEqual(succeeded[0]["coins_awarded"], 2)
        test.assertEqual(outing.get_fishing_coin_count(user_id), 2)
        with database.database_connection() as conn:
            test.assertEqual(conn.execute("SELECT SUM(redeemed_fans) FROM outing_fan_exchange WHERE user_id=?", (user_id,)).fetchone()[0], 1_600_000)

        starts = _race(lambda: outing.start_fishing_session(user_id, 1))
        test.assertTrue(all(status == "ok" for status, _ in starts), starts)
        ids = {value["session_id"] for _, value in starts}
        test.assertEqual(len(ids), 1)
        first_id = ids.pop()
        test.assertEqual(outing.get_fishing_coin_count(user_id), 1)

        with mock.patch.object(outing, "_roll_rarity", return_value="common"):
            casts = _race(lambda: outing.resolve_fishing_session(user_id, 10, session_id=first_id))
        caught = [value for status, value in casts if status == "ok"]
        test.assertEqual(len(caught), 1)
        fish_key = caught[0]["fish_key"]
        test.assertEqual(outing.get_fishing_stats(user_id)["total_fish_caught"], 1)
        test.assertEqual(outing.get_fish_entry(user_id, fish_key)["quantity"], 1)

        second = outing.start_fishing_session(user_id, 1)
        test.assertNotEqual(second["session_id"], first_id)
        with test.assertRaisesRegex(ValueError, "no longer active"):
            outing.resolve_fishing_session(user_id, 10, session_id=first_id)
        test.assertEqual(outing.get_pending_fishing_session(user_id)["session_id"], second["session_id"])
        test.assertEqual(outing.get_fishing_stats(user_id)["total_fish_caught"], 1)

        sales = _race(lambda: outing.sell_fish(user_id, fish_key, 1))
        test.assertEqual(len([r for r in sales if r[0] == "ok"]), 1)
        test.assertEqual(outing.get_fish_entry(user_id, fish_key)["quantity"], 0)
        test.assertEqual(accounts.get_player(user_id)["carats"],
                         STARTING_CARATS + int(DAILY_REWARDS["common"].get("carats", 0)))
        with database.database_connection() as conn:
            test.assertEqual(conn.execute("SELECT COUNT(*) FROM reward_history WHERE user_id=? AND reward_type='fish_sale'", (user_id,)).fetchone()[0], 1)
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM players WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM clubs WHERE club_id=?", (club_id,))
            if not metadata_present:
                conn.execute("DELETE FROM game_metadata WHERE key='economy_launch_timestamp'")


class AtomicOutingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.multiple(
            database, DATABASE_ENGINE="sqlite", DATABASE_PATH=str(Path(tmp.name)/"game.db")
        )
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_concurrent_outing_claim_start_cast_sale_and_stale_board(self):
        check_concurrent_outing(self, 912)


if __name__ == "__main__":
    unittest.main()

