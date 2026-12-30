"""Concurrent loadout edits enforce inventory and deck budgets."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Game import accounts, database, held_items, inventory, pal_allocations, support_decks, teams, upgrades
from test_atomic_carats import _concurrently


def check_loadout_concurrency(test, user_id):
    accounts.create_player(user_id, "Synthetic loadout")
    now = database.utc_now_string()
    card, second_card, support = 910001, 910002, 910003
    item = held_items.TREMENDOUS_MACHINE_ITEM_KEY
    try:
        with database.database_connection() as conn:
            for trainee in (card, second_card):
                conn.execute(
                    "INSERT INTO trainee_inventory (user_id,card_id,copies_owned,duplicates_spent,"
                    "current_stars,base_stars,first_obtained_at,updated_at) VALUES (?,?,1,0,3,3,?,?)",
                    (user_id, trainee, now, now),
                )
            conn.execute(
                "INSERT INTO support_inventory (user_id,support_id,copies_owned,crystal_uncaps_used,"
                "first_obtained_at,updated_at) VALUES (?,?,1,0,?,?)",
                (user_id, support, now, now),
            )
        inventory.add_item(user_id, item, 2)

        def attempt(fn):
            try:
                fn()
                return True
            except ValueError:
                return False

        test.assertEqual(sum(_concurrently(lambda _: attempt(
            lambda: held_items.equip_held_item(user_id, card, item)
        ))), 2)
        test.assertEqual(inventory.get_item_quantity(user_id, item), 0)
        test.assertEqual(len(held_items.get_held_items(user_id, card)), 2)

        test.assertEqual(sum(_concurrently(lambda _: attempt(
            lambda: held_items.unequip_held_item(user_id, card, 1)
        ))), 1)
        test.assertEqual(inventory.get_item_quantity(user_id, item), 1)

        def return_items(_):
            with database.database_connection() as conn:
                return held_items.return_held_item_to_inventory(conn, user_id, card)
        test.assertEqual(sum(map(len, _concurrently(return_items))), 1)
        test.assertEqual(inventory.get_item_quantity(user_id, item), 2)

        with mock.patch("Game.stats.get_character_id", side_effect=lambda v: v), \
             mock.patch("Game.stats.cache_uma_stats", return_value={}):
            test.assertEqual(sum(_concurrently(lambda i: attempt(
                lambda: teams.equip_trainee(user_id, i + 1, card)
            ), count=2)), 1)
            equipped = next(row["slot_number"] for row in teams.get_team(user_id)
                           if row["trainee_card_id"] == card)
            other = 1 if equipped == 2 else 2
            teams.equip_trainee(user_id, other, second_card)

        lookup = {card: {"id":card}, second_card: {"id":second_card}}
        with mock.patch.object(support_decks, "build_trainee_name_lookup", return_value=lookup), \
             mock.patch.object(support_decks, "build_support_name_lookup", return_value={support: {"id":support}}), \
             mock.patch.object(support_decks, "get_character_id", side_effect=lambda v: v["id"]), \
             mock.patch("Game.stats.cache_uma_stats", return_value={}):
            test.assertEqual(sum(_concurrently(lambda i: attempt(
                lambda: support_decks.equip_support(user_id, i + 1, 1, support, 0)
            ), count=2)), 1)
        test.assertEqual(support_decks.get_allocated_support_copies(user_id, support), 1)
        slot = next(i for i in (1,2) if any(row["support_id"] == support
                                            for row in support_decks.get_support_deck(user_id,i)))
        with mock.patch.object(pal_allocations, "get_pal_pool", return_value=100):
            pal_allocations.set_pal_allocation(user_id, slot, 1, support, {"speed":50}, limit_break=0)
            with test.assertRaisesRegex(ValueError, "changed"):
                pal_allocations.set_pal_allocation(user_id, slot, 1, support, {"speed":50}, limit_break=4)
            with mock.patch("Game.stats.cache_uma_stats", return_value={}):
                support_decks.unequip_support(user_id, slot, 1)
            with test.assertRaisesRegex(ValueError, "changed"):
                pal_allocations.set_pal_allocation(user_id, slot, 1, support, {"speed":50}, limit_break=0)

        inventory.add_item(user_id, "ssr_uncap_crystals", 2)
        test.assertEqual(sum(_concurrently(lambda _: attempt(
            lambda: upgrades.apply_support_uncap_crystals(user_id, support, 3, 1)
        ))), 2)
        test.assertEqual(inventory.get_item_quantity(user_id, "ssr_uncap_crystals"), 0)
        test.assertEqual(upgrades.get_support_upgrade_info(user_id, support, 3)["crystal_uncaps_used"], 2)
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM players WHERE user_id=?", (user_id,))


class AtomicLoadoutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.multiple(database, DATABASE_ENGINE="sqlite",
                                    DATABASE_PATH=str(Path(tmp.name)/"game.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_concurrent_loadouts(self):
        check_loadout_concurrency(self, 963)
