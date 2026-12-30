"""Concurrent race acceptance, settlement and cancellation cannot double-pay."""
import concurrent.futures
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from Game import accounts, challenges, database, economy


def concurrent_calls(*calls):
    barrier = threading.Barrier(len(calls))

    def invoke(fn):
        barrier.wait(timeout=15)
        try:
            return fn()
        except ValueError as error:
            return error

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(invoke, calls))


def verify_race_lifecycle(test, first):
    second = first + 1
    accounts.create_player(first, "Synthetic A")
    accounts.create_player(second, "Synthetic B")
    with database.database_connection() as conn:
        conn.execute("UPDATE players SET carats=100 WHERE user_id IN (?,?)", (first, second))
        now = database.utc_now_string()
        club = conn.execute(
            "INSERT INTO clubs(circle_id,club_name,status,created_at,updated_at) "
            "VALUES(?,?,'active',?,?)",
            (f"race-test-{first}", "Test club", now, now),
        ).lastrowid
    try:
        created = concurrent_calls(
            lambda: challenges.create_challenge(first, second, 20, club_id=club),
            lambda: challenges.create_challenge(second, first, 20, club_id=club),
        )
        accepted_requests = [result for result in created if isinstance(result, dict)]
        test.assertEqual(len(accepted_requests), 1, created)
        request = accepted_requests[0]
        with database.database_connection() as conn:
            for user in (first,second):
                viewer = f"race-viewer-{user}"
                conn.execute("UPDATE players SET club_viewer_id=? WHERE user_id=?", (viewer,user))
                conn.execute("INSERT INTO club_memberships (club_id,viewer_id,trainer_name,joined_at,last_synced_at) "
                             "VALUES(?,?,?,?,?)", (club,viewer,"Synthetic trainer",now,now))
        viewers = challenges.linked_race_viewers(club, (first,second))
        def unlink_during_preparation(*args):
            with database.database_connection() as conn:
                conn.execute("UPDATE players SET club_viewer_id=NULL WHERE user_id=?", (first,))
            return None

        with mock.patch.object(challenges, "_require_race_ready"), \
             mock.patch.object(challenges, "create_race_state", side_effect=unlink_during_preparation):
            with test.assertRaisesRegex(ValueError, "linked identities"):
                challenges.accept_challenge(request["opponent_id"], club_id=club,
                    expected_challenge_id=request["challenge_id"], expected_viewers=viewers)
        test.assertEqual((economy.get_balance(first), economy.get_balance(second)), (100,100))
        with database.database_connection() as conn:
            conn.execute("UPDATE players SET club_viewer_id=? WHERE user_id=?", (viewers[first],first))
        factory_barrier = threading.Barrier(2)

        def fake_race(*args):
            factory_barrier.wait(timeout=15)
            return SimpleNamespace(conditions=SimpleNamespace(
                surface="turf", venue="Tokyo", distance_meters=1600,
                distance_category="mile",
            ))

        # Both requests reach the final transaction after reading the same
        # pending challenge, rather than relying on scheduler luck.
        with mock.patch.object(challenges, "_require_race_ready"), \
             mock.patch.object(challenges, "create_race_state", side_effect=fake_race), \
             mock.patch.object(challenges, "race_state_to_dict", return_value={}):
            results = concurrent_calls(
                lambda: challenges.accept_challenge(request["opponent_id"]),
                lambda: challenges.accept_challenge(request["opponent_id"]),
            )
        successes = [value for value in results if isinstance(value, tuple)]
        test.assertEqual(len(successes), 1, results)
        race_id = successes[0][0]["race_id"]
        test.assertEqual((economy.get_balance(first), economy.get_balance(second)), (80, 80))

        final = concurrent_calls(
            lambda: challenges.cancel_active_race(race_id),
            lambda: challenges.settle_race_wager(race_id, first),
        )
        test.assertEqual(sorted(final), [False, True], final)
        test.assertFalse(challenges.cancel_active_race(race_id))
        test.assertFalse(challenges.settle_race_wager(race_id, second))
        with mock.patch.object(challenges, "race_state_to_dict", return_value={}):
            test.assertFalse(challenges.save_race_state(race_id, None))
        with database.database_connection() as conn:
            row = conn.execute("SELECT status,winner_id FROM races WHERE race_id=?", (race_id,)).fetchone()
            challenge_status = conn.execute(
                "SELECT status FROM challenges WHERE challenge_id=?", (request["challenge_id"],)
            ).fetchone()[0]
            test.assertEqual(challenge_status, row["status"])
            ledger = conn.execute(
                "SELECT reference_type, COUNT(*) AS n FROM carat_transactions "
                "WHERE user_id IN (?,?) GROUP BY reference_type", (first, second),
            ).fetchall()
        counts = {item["reference_type"]: item["n"] for item in ledger}
        test.assertEqual(counts["race_wager"], 2)
        if row["status"] == "cancelled":
            test.assertEqual((economy.get_balance(first), economy.get_balance(second)), (100,100))
            test.assertEqual(counts, {"race_wager":2, "race_wager_refund":2})
        else:
            test.assertEqual(row["status"], "completed")
            test.assertEqual(row["winner_id"], first)
            test.assertEqual((economy.get_balance(first), economy.get_balance(second)), (120,80))
            test.assertEqual(counts, {"race_wager":2, "race_winnings":1})
        # Expired request is no longer accepted even when it remained pending.
        next_request = challenges.create_challenge(first, second, 0, club_id=club)
        with database.database_connection() as conn:
            conn.execute("UPDATE challenges SET expires_at=? WHERE challenge_id=?",
                         ((datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat(), next_request["challenge_id"]))
        with mock.patch.object(challenges, "_require_race_ready"), \
             mock.patch.object(challenges, "create_race_state", return_value=None):
            with test.assertRaisesRegex(ValueError, "expired"):
                challenges.accept_challenge(second)
        # Reconnect recovery must not cancel a newly started race.
        cutoff = "2026-07-02T00:00:00+00:00"
        with database.database_connection() as conn:
            ids = []
            for started in ("2026-07-01T00:00:00+00:00", "2026-07-03T00:00:00+00:00"):
                ids.append(conn.execute(
                    "INSERT INTO races (club_id,player_one_id,player_two_id,wager,status,started_at) "
                    "VALUES(?,?,?,0,'active',?)", (club,first,second,started)
                ).lastrowid)
        test.assertEqual(challenges.cancel_stale_active_races(started_before=cutoff), 1)
        test.assertEqual(challenges.cancel_stale_active_races(started_before=cutoff), 0)
        with database.database_connection() as conn:
            statuses = [conn.execute("SELECT status FROM races WHERE race_id=?",(race_id,)).fetchone()[0]
                        for race_id in ids]
        test.assertEqual(statuses, ["cancelled", "active"])
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM races WHERE player_one_id IN (?,?) OR player_two_id IN (?,?)",
                         (first, second, first, second))
            conn.execute("DELETE FROM challenges WHERE challenger_id IN (?,?) OR opponent_id IN (?,?)",
                         (first, second, first, second))
            conn.execute("DELETE FROM players WHERE user_id IN (?,?)", (first, second))
            conn.execute("DELETE FROM clubs WHERE club_id=?", (club,))


class AtomicRaceLifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.multiple(
            database, DATABASE_ENGINE="sqlite", DATABASE_PATH=str(Path(tmp.name)/"game.db")
        )
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_concurrent_accept_and_terminal_transitions(self):
        verify_race_lifecycle(self, 923)
