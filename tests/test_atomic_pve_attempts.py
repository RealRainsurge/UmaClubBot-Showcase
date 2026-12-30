"""Concurrent PvE attempts and settlement preserve exactly-once rewards."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Game import accounts, attempt_reservations as attempts, database, economy, legend_races, raid_bosses
from test_atomic_carats import _concurrently


def check_pve_attempts(test, user_id):
    other = user_id + 1
    date = "2026-07-25"
    for uid in (user_id, other):
        accounts.create_player(uid, "Synthetic PvE")
    def reserve(mode, sid, users=(user_id,)):
        attempts.reserve_attempts(mode=mode, session_id=sid, user_ids=users, attempt_date=date)
    def refund(mode, sid):
        return attempts.refund_attempt_session(mode=mode, session_id=sid)
    def active(mode, sid):
        with database.database_connection() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM active_attempt_reservations WHERE mode=? AND session_id=?",
                                    (mode, sid)).fetchone()[0])
    def reserve_many(index):
        try:
            reserve("legend", f"pve-{user_id}-{index}")
            return True
        except ValueError as error:
            if "all 3" not in str(error):
                raise
            return False
    try:
        accepted = _concurrently(reserve_many)
        test.assertEqual(sum(accepted), 3)
        test.assertEqual(legend_races.get_legend_progress(user_id, date)["attempts_used"], 3)
        ids = [f"pve-{user_id}-{i}" for i, adopted in enumerate(accepted) if adopted]
        test.assertEqual(sum(_concurrently(lambda _: refund("legend", ids[0]))), 1)
        test.assertEqual(legend_races.get_legend_progress(user_id, date)["attempts_used"], 2)
        for sid in ids[1:]:
            refund("legend", sid)
        raid_sid = f"pve-raid-{user_id}"
        reserve("raid", raid_sid, (other,))
        with test.assertRaises(ValueError):
            reserve("raid", f"pve-party-{user_id}", (user_id, other))
        # Party failure must leave the first member eligible.
        refund("raid", raid_sid)
        reserve("raid", raid_sid, (user_id, other))
        party = [{"user_id": user_id}, {"user_id": other}]
        boss = raid_bosses.load_bosses()["haiseiko"]
        before = {uid: economy.get_balance(uid) for uid in (user_id, other)}
        with mock.patch.object(raid_bosses, "apply_carat_delta", side_effect=RuntimeError("injected fault")):
            with test.assertRaises(RuntimeError):
                raid_bosses.grant_raid_rewards(party, boss, session_id=raid_sid)
        test.assertEqual(active("raid", raid_sid), 2)
        test.assertEqual({uid: economy.get_balance(uid) for uid in (user_id, other)}, before)
        def pay_raid(_):
            try:
                return raid_bosses.grant_raid_rewards(party, boss, session_id=raid_sid)
            except ValueError as error:
                if "reservation missing" not in str(error):
                    raise
                return []
        wins = _concurrently(pay_raid)
        test.assertEqual(sum(bool(result) for result in wins), 1)
        test.assertEqual(active("raid", raid_sid), 0)
        test.assertEqual(refund("raid", raid_sid), 0)
        test.assertEqual([economy.get_balance(uid)-before[uid] for uid in (user_id, other)], [6000,6000])
        legend_sid = f"pve-legend-{user_id}"
        reserve("legend", legend_sid)
        legend = {"date":date, "display_name":"Synthetic Legend", "card_id":912345}
        encounter = {"title":{"key":"synthetic-pve-title","display_name":"Synthetic PvE title"},
                     "challenger_char_id":3421}
        initial = economy.get_balance(user_id)
        with mock.patch.object(legend_races, "grant_title", side_effect=RuntimeError("injected title fault")):
            with test.assertRaises(RuntimeError):
                legend_races.record_legend_victory(user_id, legend, encounter, session_id=legend_sid)
        test.assertEqual(active("legend", legend_sid), 1)
        test.assertEqual(economy.get_balance(user_id), initial)
        test.assertFalse(legend_races.get_legend_progress(user_id, date)["cleared"])
        reward = legend_races.record_legend_victory(user_id, legend, encounter, session_id=legend_sid)
        test.assertTrue(reward["daily_reward_granted"])
        test.assertTrue(reward["matchup_reward_granted"])
        test.assertEqual(reward["title_granted"], "Synthetic PvE title")
        test.assertEqual(active("legend", legend_sid), 0)
        with test.assertRaises(ValueError):
            legend_races.record_legend_victory(user_id, legend, encounter, session_id=legend_sid)
        test.assertEqual(economy.get_balance(user_id), initial + reward["carats"])
    finally:
        with database.database_connection() as conn:
            for table in ("active_attempt_reservations", "raid_attempts", "raid_first_clears",
                          "player_titles"):
                conn.execute(f"DELETE FROM {table} WHERE user_id IN (?,?)", (user_id,other))
            conn.execute("DELETE FROM players WHERE user_id IN (?,?)", (user_id,other))


class AtomicPvETests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.multiple(database, DATABASE_ENGINE="sqlite",
                                    DATABASE_PATH=str(Path(tmp.name)/"game.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_pve_attempts_and_rewards(self):
        check_pve_attempts(self, 997)
