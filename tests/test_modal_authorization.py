"""Modal authorization is equivalent to button authorization."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import discord
from Game import interaction_security, maintenance
from Game.club_context import ClubAccessError


class ModalAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    async def test_fishing_and_inventory_modal_checks(self):
        path = Path(__file__).resolve().parents[1] / "Discord Bot" / "bot.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        nodes = [node for node in tree.body if isinstance(node, ast.ClassDef)
                 and node.name in {"FishingSpotModal", "InventoryPageModal"}]
        self.assertEqual(len(nodes), 2)
        ns = {"__name__": "Game.test_modal_authorization",
              "discord": discord,
              "interaction_belongs_to_owner": interaction_security.interaction_belongs_to_owner}
        exec(compile(ast.Module(nodes, type_ignores=[]), str(path), "exec"), ns)
        interaction_security.install_club_interaction_checks(discord.ui.Modal)
        maintenance.install_maintenance_interaction_checks(discord.ui.Modal)
        modals = [ns["FishingSpotModal"](10, session_id="current"),
                  ns["InventoryPageModal"](SimpleNamespace(owner_id=10))]
        i = SimpleNamespace(user=SimpleNamespace(id=10),
                            response=SimpleNamespace(is_done=lambda: False, send_message=mock.AsyncMock()))
        for modal in modals:
            with self.subTest(modal=type(modal).__name__):
                with mock.patch.object(maintenance, "maintenance_is_enabled", return_value=True), \
                     mock.patch.object(interaction_security, "authorize_view_interaction", new_callable=mock.AsyncMock) as authorize:
                    self.assertFalse(await modal.interaction_check(i))
                    authorize.assert_not_awaited()
                with mock.patch.object(maintenance, "maintenance_is_enabled", return_value=False), \
                     mock.patch.object(interaction_security, "authorize_view_interaction", new_callable=mock.AsyncMock,
                                       side_effect=ClubAccessError("wrong_club")):
                    self.assertFalse(await modal.interaction_check(i))
                with mock.patch.object(maintenance, "maintenance_is_enabled", return_value=False), \
                     mock.patch.object(interaction_security, "authorize_view_interaction", new_callable=mock.AsyncMock,
                                       return_value=True):
                    self.assertTrue(await modal.interaction_check(i))
                    i.user.id = 20
                    try:
                        self.assertFalse(await modal.interaction_check(i))
                    finally:
                        i.user.id = 10

    def test_every_fishing_board_and_modal_call_binds_exact_session(self):
        path = Path(__file__).resolve().parents[1] / "Discord Bot" / "bot.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name)
                 and node.func.id in {"FishingBoardView", "FishingSpotModal"}]
        self.assertEqual(len(calls), 5)
        for call in calls:
            self.assertIn("session_id", {kw.arg for kw in call.keywords})


if __name__ == "__main__":
    unittest.main()

