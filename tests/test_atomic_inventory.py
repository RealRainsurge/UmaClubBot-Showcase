"""Inventory quantity/copy increments and scarce resources are atomic."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from Game import accounts, database, inventory, real_gacha, rewards, star_pieces, legend_races
from Game.game_config import EXCHANGE_COST
from test_atomic_carats import _concurrently


def check_inventory_concurrency(test, user_id):
    accounts.create_player(user_id, "Synthetic inventory")
    now = database.utc_now_string()
    ticket = "trainee_single_tickets"
    card_id = 900001
    try:
        def grant(index):
            if index % 2:
                inventory.add_item(user_id, ticket)
            else:
                with database.database_connection() as conn:
                    rewards._grant_item(conn, user_id, ticket, 1, now)
        _concurrently(grant)
        test.assertEqual(inventory.get_item_quantity(user_id, ticket), 8)

        def spend(index):
            try:
                if index % 2:
                    inventory.consume_item(user_id, ticket, 3)
                else:
                    with database.database_connection() as conn:
                        real_gacha.consume_tickets(conn, user_id, "trainee", 3, now)
                return True
            except ValueError as error:
                if "Not enough" not in str(error) and "ticket" not in str(error):
                    raise
                return False
        test.assertEqual(sum(_concurrently(spend)), 2)
        test.assertEqual(inventory.get_item_quantity(user_id, ticket), 2)

        def add_copy(_):
            with database.database_connection() as conn:
                real_gacha.add_support_result(conn, user_id, {"id":card_id}, now)
        _concurrently(add_copy)
        with database.database_connection() as conn:
            test.assertEqual(conn.execute(
                "SELECT copies_owned FROM support_inventory WHERE user_id=? AND support_id=?",
                (user_id, card_id),
            ).fetchone()[0], 8)
            real_gacha.add_exchange_points(conn, user_id, "support", 1, EXCHANGE_COST, now)

        def exchange(_):
            session = SimpleNamespace(owner_id=user_id, gacha_type="support", banner_number=1,
                get_exchange_choices=lambda: [{"id":card_id, "rarity":2}])
            try:
                real_gacha.exchange_permanent_card(session, card_id)
                return True
            except ValueError as error:
                if "Exchange Points" not in str(error):
                    raise
                return False

        test.assertEqual(sum(_concurrently(exchange)), 1)
        test.assertEqual(real_gacha.get_exchange_points(user_id, "support", 1), 0)
        with database.database_connection() as conn:
            test.assertEqual(conn.execute(
                "SELECT copies_owned FROM support_inventory WHERE user_id=? AND support_id=?",
                (user_id, card_id),
            ).fetchone()[0], 9)
        trainee_id = 900002

        def acquire(index):
            with database.database_connection() as conn:
                return star_pieces.acquire_trainee(
                    conn, user_id=user_id, result={"id":trainee_id,"rarity":3},
                    now=now, spotlight_eligible=False, reference_type="synthetic",
                    reference_id=str(index),
                )
        acquisitions = _concurrently(acquire)
        test.assertEqual(sum(item["newly_unlocked"] for item in acquisitions), 1)
        test.assertEqual(star_pieces.get_star_piece_balance(user_id, trainee_id), 480)

        def repeated_credit(_):
            with database.database_connection() as conn:
                return star_pieces.change_star_pieces(
                    conn, user_id=user_id, card_id=trainee_id, amount=5,
                    reason="once", reference_type="synthetic-once", reference_id="same", now=now
                )
        test.assertEqual(set(_concurrently(repeated_credit)), {485})

        def upgrade(_):
            try:
                star_pieces.star_unlock_trainee(
                    user_id, trainee_id, 3, expected_target_stars=4
                )
                return True
            except ValueError as error:
                if "Star state changed" not in str(error):
                    raise
                return False
        test.assertEqual(sum(_concurrently(upgrade)), 1)
        test.assertEqual(star_pieces.get_star_piece_balance(user_id, trainee_id), 285)
        with database.database_connection() as conn:
            entries = conn.execute(
                "SELECT amount,balance_before,balance_after FROM star_piece_transactions "
                "WHERE user_id=? AND card_id=? ORDER BY transaction_id",
                (user_id, trainee_id),
            ).fetchall()
        test.assertEqual(len(entries), 10)
        balance = 0
        for entry in entries:
            test.assertEqual(entry["balance_before"], balance)
            balance += entry["amount"]
            test.assertEqual(entry["balance_after"], balance)
        test.assertEqual(balance, 285)

        legend = {"date":"2026-07-24", "display_name":"Synthetic Legend"}
        victories = _concurrently(lambda _: legend_races.record_legend_victory(user_id, legend))
        test.assertEqual(sum(result["reward_granted"] for result in victories), 1)
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM players WHERE user_id=?", (user_id,))


class AtomicInventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.multiple(
            database, DATABASE_ENGINE="sqlite", DATABASE_PATH=str(Path(tmp.name)/"game.db")
        )
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_concurrent_inventory_and_exchange(self):
        check_inventory_concurrency(self, 947)
