"""Reject late external data after identity changes, and claim daily rewards once."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Game import accounts, database, displayed_support_cards, economy, rewards
from test_atomic_carats import _concurrently


def check_reward_identity_races(test, user_id):
    viewer = f"identity-fixture-{user_id}"
    accounts.create_player(user_id, "Synthetic trainer", viewer)
    now = database.utc_now_string()
    with database.database_connection() as conn:
        metadata_present = conn.execute(
            "SELECT 1 FROM game_metadata WHERE key='economy_launch_timestamp'"
        ).fetchone() is not None
        club_id = conn.execute(
            "INSERT INTO clubs(circle_id,club_name,status,created_at,updated_at) VALUES(?,?,'active',?,?)",
            (f"identity-{user_id}", "Synthetic club", now, now),
        ).lastrowid
        conn.execute("INSERT INTO club_memberships (club_id,viewer_id,trainer_name,joined_at,last_synced_at) "
                     "VALUES(?,?,?,?,?)", (club_id, viewer, "Synthetic trainer", now, now))
    checkpoint = {"club_id":club_id, "checkpoint_id":"daily:2026-07:day-1",
                  "checkpoint_date":"2026-07-01", "month_key":"2026-07", "fan_gain":100}
    initial = economy.get_balance(user_id)
    try:
        def stale_checkpoint(_viewer):
            with database.database_connection() as conn:
                conn.execute("UPDATE players SET club_viewer_id=? WHERE user_id=?",
                             (viewer+"-changed", user_id))
            return checkpoint

        with mock.patch.object(rewards, "get_latest_checkpoint_for_viewer", side_effect=stale_checkpoint):
            with test.assertRaisesRegex(ValueError, "identity changed"):
                rewards.claim_daily_reward(user_id)
        test.assertEqual(economy.get_balance(user_id), initial)
        with database.database_connection() as conn:
            conn.execute("UPDATE players SET club_viewer_id=? WHERE user_id=?", (viewer,user_id))

        def claim(_):
            try:
                return rewards.claim_daily_reward(user_id)
            except ValueError as error:
                if "already" not in str(error):
                    raise
                return None
        with mock.patch.object(rewards, "get_latest_checkpoint_for_viewer", return_value=checkpoint), \
             mock.patch.object(rewards, "roll_daily_reward_tier", return_value="common"):
            results = _concurrently(claim)
        test.assertEqual(sum(result is not None for result in results), 1)
        test.assertEqual(economy.get_balance(user_id), initial+75)

        lookup = {910001: {"type":"speed"}, 910002: {"type":"power"}}
        with mock.patch.object(displayed_support_cards, "build_support_name_lookup", return_value=lookup):
            displayed_support_cards.sync_displayed_support_card(
                user_id, viewer, 910001, 4, provider_fetched_at="2026-07-02T00:00:00+00:00")
            stale = displayed_support_cards.sync_displayed_support_card(
                user_id, viewer, 910002, 0, provider_fetched_at="2026-07-01T00:00:00+00:00")
            test.assertFalse(stale["changed"])
            test.assertEqual(stale["support_id"], 910001)
            with test.assertRaisesRegex(ValueError, "no-longer-linked"):
                displayed_support_cards.sync_displayed_support_card(
                    user_id, viewer+"-wrong", 910002, 0)
            test.assertEqual(displayed_support_cards.get_displayed_support_card(user_id)["support_id"], 910001)
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM players WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM clubs WHERE club_id=?", (club_id,))
            if not metadata_present:
                conn.execute("DELETE FROM game_metadata WHERE key='economy_launch_timestamp'")


class RewardIdentityRaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.multiple(database, DATABASE_ENGINE="sqlite",
                                    DATABASE_PATH=str(Path(tmp.name)/"game.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_daily_reward_and_profile_identity(self):
        check_reward_identity_races(self, 979)
