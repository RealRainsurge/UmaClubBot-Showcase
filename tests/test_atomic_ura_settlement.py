"""URA race, payout, standings and participant stats share one transaction."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Game import accounts, challenges, database, economy, ura_league
from test_atomic_carats import _concurrently


def check_ura_settlement(test, first):
    second = first + 1
    for user in (first,second):
        accounts.create_player(user, "Synthetic trainer")
    now = database.utc_now_string()
    month = "2026-07"
    with database.database_connection() as conn:
        club = conn.execute("INSERT INTO clubs (circle_id,club_name,status,created_at,updated_at) "
                            "VALUES(?,?,'active',?,?)", (f"ura-{first}","Test club",now,now)).lastrowid
        conn.execute("INSERT INTO ura_seasons (club_id,month_key,started_at) VALUES(?,?,?)",
                     (club,month,now))
        request = conn.execute(
            "INSERT INTO challenges (club_id,challenger_id,opponent_id,wager,status,challenge_type,"
            "created_at,league_month,league_challenger_game_number,league_opponent_game_number) "
            "VALUES(?,?,?,30,'accepted','season',?,?,1,1)", (club,first,second,now,month)
        ).lastrowid
        race = conn.execute("INSERT INTO races (club_id,challenge_id,player_one_id,player_two_id,wager,status,started_at) "
                            "VALUES(?,?,?,?,30,'active',?)",(club,request,first,second,now)).lastrowid
        conn.execute("UPDATE players SET carats=70 WHERE user_id IN (?,?)",(first,second))
    try:
        with mock.patch.object(ura_league, "_race_metrics", side_effect=RuntimeError("synthetic failure")):
            with test.assertRaisesRegex(RuntimeError, "synthetic failure"):
                challenges.settle_race_wager(race, first)
        with database.database_connection() as conn:
            test.assertEqual(conn.execute("SELECT status FROM races WHERE race_id=?", (race,)).fetchone()[0],"active")
            test.assertEqual(conn.execute("SELECT COUNT(*) FROM carat_transactions WHERE user_id=?", (first,)).fetchone()[0],0)
        test.assertEqual(economy.get_balance(first),70)
        test.assertEqual(sum(_concurrently(lambda _: challenges.settle_race_wager(race, first),count=4)),1)
        test.assertEqual(economy.get_balance(first),130)
        test.assertEqual(economy.get_balance(second),70)
        test.assertFalse(ura_league.record_league_result(race,first))
        with test.assertRaisesRegex(ValueError, "completed race winner"):
            ura_league.record_league_result(race,second)
        with database.database_connection() as conn:
            test.assertEqual(conn.execute("SELECT COUNT(*) FROM ura_games WHERE club_id=? AND race_id=?",
                                         (club,race)).fetchone()[0],1)
            rows = conn.execute("SELECT user_id,wins,losses FROM ura_participants WHERE club_id=? ORDER BY user_id",
                                (club,)).fetchall()
            test.assertEqual([(row["user_id"],row["wins"],row["losses"]) for row in rows],
                             [(first,1,0),(second,0,1)])
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM ura_seasons WHERE club_id=?", (club,))
            conn.execute("DELETE FROM races WHERE race_id=?", (race,))
            conn.execute("DELETE FROM challenges WHERE challenge_id=?", (request,))
            conn.execute("DELETE FROM players WHERE user_id IN (?,?)", (first,second))
            conn.execute("DELETE FROM clubs WHERE club_id=?", (club,))


class AtomicURASettlementTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.multiple(database, DATABASE_ENGINE="sqlite",
                                    DATABASE_PATH=str(Path(tmp.name)/"game.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_ura_settlement_rollback_and_retry(self):
        check_ura_settlement(self, 985)
