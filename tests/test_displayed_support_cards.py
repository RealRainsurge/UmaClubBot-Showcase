import tempfile
import threading
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest import mock

from Game import database
from Game.accounts import create_player
from Game.displayed_support_cards import (
    extract_displayed_support_card,
    get_displayed_support_card,
    sync_displayed_support_card,
    sync_displayed_support_cards_for_club,
)
from Game.inventory import get_support_inventory
from Game.legend_races import calculate_legend_build_stats
from Game.support_decks import get_effective_support_copies


class DisplayedSupportCardTests(unittest.TestCase):
    def setUp(self):
        if database.DATABASE_ENGINE != "sqlite":
            self.skipTest("Displayed-card unit tests use an isolated SQLite database.")
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(
            Path(self.temporary_directory.name) / "game_data.db"
        )
        database.initialize_database()
        database.initialize_extended_feature_tables()
        create_player(9001, "Displayed Support Test", "viewer-9001")
        self.support_lookup = {
            501: {"display_name": "Speed Card", "type": "speed", "rarity": 3},
            502: {"display_name": "Power Card", "type": "power", "rarity": 2},
            503: {"display_name": "Pal Card", "type": "pal", "rarity": 3},
        }
        self.lookup_patch = mock.patch(
            "Game.displayed_support_cards.build_support_name_lookup",
            return_value=self.support_lookup,
        )
        self.cache_patch = mock.patch(
            "Game.displayed_support_cards._cache_affected_teams"
        )
        self.lookup_patch.start()
        self.cache_patch.start()

    def tearDown(self):
        self.cache_patch.stop()
        self.lookup_patch.stop()
        database.DATABASE_PATH = self.original_database_path
        self.temporary_directory.cleanup()

    def _set_deck_card(self, support_id, limit_break=4):
        with database.database_connection() as connection:
            connection.execute(
                """
                UPDATE support_decks
                SET support_id = ?, limit_break = ?
                WHERE user_id = ? AND team_slot = 1 AND deck_slot = 1
                """,
                (support_id, limit_break, 9001),
            )

    def _deck_card(self):
        with database.database_connection() as connection:
            row = connection.execute(
                """
                SELECT support_id, limit_break
                FROM support_decks
                WHERE user_id = ? AND team_slot = 1 AND deck_slot = 1
                """,
                (9001,),
            ).fetchone()
        return row["support_id"], row["limit_break"]

    def _add_owned_copies(self, support_id, copies):
        with database.database_connection() as connection:
            connection.execute(
                """
                UPDATE support_inventory
                SET copies_owned = ?
                WHERE user_id = ? AND support_id = ?
                """,
                (copies, 9001, support_id),
            )

    def test_profile_card_is_separate_from_owned_copies_and_counts_for_decks(self):
        result = sync_displayed_support_card(9001, "viewer-9001", 501, 4)

        self.assertTrue(result["changed"])
        self.assertEqual(5, get_effective_support_copies(9001, 501))
        display = get_displayed_support_card(9001)
        self.assertEqual(501, display["support_id"])
        self.assertEqual(4, display["limit_break"])
        rows = get_support_inventory(9001)
        self.assertEqual(1, len(rows))
        self.assertEqual(0, rows[0]["copies_owned"])
        self.assertEqual(1, rows[0]["is_displayed"])
        self.assertEqual(4, rows[0]["displayed_limit_break"])

    def test_changing_displayed_card_revokes_old_non_owned_deck_use(self):
        sync_displayed_support_card(9001, "viewer-9001", 501, 4)
        self._set_deck_card(501, 4)

        result = sync_displayed_support_card(9001, "viewer-9001", 502, 0)

        self.assertTrue(result["changed"])
        self.assertEqual((None, None), self._deck_card())
        self.assertEqual(1, result["unequipped_instances"])

    def test_owned_non_pal_card_stays_equipped_when_display_changes(self):
        sync_displayed_support_card(9001, "viewer-9001", 501, 4)
        self._add_owned_copies(501, 5)
        self._set_deck_card(501, 4)

        sync_displayed_support_card(9001, "viewer-9001", 502, 0)

        self.assertEqual((501, 4), self._deck_card())
        self.assertEqual(5, get_effective_support_copies(9001, 501))

    def test_old_displayed_pal_is_unequipped_even_if_bot_owned(self):
        sync_displayed_support_card(9001, "viewer-9001", 503, 4)
        self._add_owned_copies(503, 5)
        self._set_deck_card(503, 4)

        sync_displayed_support_card(9001, "viewer-9001", 502, 0)

        self.assertEqual((None, None), self._deck_card())

    def test_invalid_profile_shape_does_not_guess_or_revoke_a_card(self):
        self.assertIsNone(extract_displayed_support_card({"trainer": {}}))
        self.assertIsNone(
            extract_displayed_support_card(
                {"trainer": {"support_card_id": "not-a-card", "limit_break_count": 4}}
            )
        )
        self.assertEqual(
            {"support_id": 502, "limit_break": 3},
            extract_displayed_support_card(
                {"trainer": {"support_card_id": "502", "limit_break_count": "3"}}
            ),
        )


class DisplayedSupportClubSyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_synchronous_database_work_runs_off_event_loop(self):
        loop_thread = threading.get_ident()
        calls = []
        stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)

        def load_links(club_id):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.assertEqual(club_id, 1)
            calls.append("query")
            return [(1, "a"), (2, "b"), (3, "c")]

        async def fetch(viewer_id):
            self.assertEqual(threading.get_ident(), loop_thread)
            calls.append(f"fetch:{viewer_id}")
            if viewer_id == "c":
                raise ValueError("test provider error")
            return SimpleNamespace(payload={"test": viewer_id}, fetched_at=stamp)

        def sync(user_id, viewer_id, payload, *, provider_fetched_at):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.assertEqual(payload, {"test": viewer_id})
            self.assertEqual(provider_fetched_at, stamp.isoformat())
            calls.append(f"sync:{viewer_id}")
            if user_id == 1:
                return {"status": "synced", "changed": True}
            return {"status": "ignored_missing_card"}

        provider = SimpleNamespace(fetch_profile=fetch)
        with (
            mock.patch("Game.displayed_support_cards._active_linked_trainers", side_effect=load_links),
            mock.patch("Game.displayed_support_cards.sync_displayed_support_card_from_profile", side_effect=sync),
        ):
            result = await sync_displayed_support_cards_for_club(1, provider)

        self.assertEqual(result, {"eligible": 3, "synced": 1, "changed": 1, "ignored": 1, "errors": 1})
        self.assertEqual(calls, ["query", "fetch:a", "sync:a", "fetch:b", "sync:b", "fetch:c"])


class LegendGrowthMultiplierTests(unittest.TestCase):
    def test_growth_rates_apply_to_each_legend_stat_after_difficulty_multiplier(self):
        card_data = {
            "five_star_stats": [100, 110, 120, 130, 140],
            "stat_bonus": [15, 0, 15, 5, 0],
        }

        stats = calculate_legend_build_stats(card_data, 10)

        self.assertEqual(1150, stats["speed"])
        self.assertEqual(1100, stats["stamina"])
        self.assertEqual(1380, stats["power"])
        self.assertEqual(1365, stats["guts"])
        self.assertEqual(1400, stats["wit"])


if __name__ == "__main__":
    unittest.main()
