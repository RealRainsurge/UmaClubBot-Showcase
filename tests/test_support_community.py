import ast
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BOT_PATH = ROOT / "Discord Bot" / "bot.py"


class SupportCommunityTests(unittest.TestCase):
    def test_support_configuration_is_private_and_portable(self):
        config = json.loads(
            (ROOT / "Discord Bot" / "config.example.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(config["supporter_role_id"], "")
        self.assertEqual(config["supporter_shoutout_channel_id"], "")
        self.assertEqual(config["notification_roles_channel_id"], "")
        self.assertEqual(config["general_notification_role_id"], "")
        self.assertEqual(config["game_notification_role_id"], "")
        self.assertEqual(config["runaway_role_id"], "")
        self.assertEqual(config["front_runner_role_id"], "")
        self.assertEqual(config["pace_chaser_role_id"], "")
        self.assertEqual(config["late_surger_role_id"], "")
        self.assertEqual(config["end_closer_role_id"], "")

    def test_public_support_commands_and_persistent_role_view_exist(self):
        source = BOT_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source)
        command_functions = {
            node.name
            for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef)
            and any(
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "command"
                for decorator in node.decorator_list
            )
        }
        class_names = {
            node.name for node in tree.body if isinstance(node, ast.ClassDef)
        }
        self.assertIn("help", command_functions)
        self.assertIn("donate_command", command_functions)
        self.assertIn("NotificationRoleView", class_names)
        self.assertIn('PUBLIC_COMMANDS = {"commands", "donate", "help"}', source)
        self.assertIn("tazuna:support-notification:general", source)
        self.assertIn("tazuna:support-notification:game", source)
        self.assertIn("async def on_member_update", source)
        self.assertIn("async def ensure_support_notification_role_message", source)
        self.assertIn("RunningStyleRoleView", class_names)
        self.assertIn("async def ensure_running_style_role_message", source)
        self.assertIn("tazuna:support-running-style:runaway", source)
        self.assertIn("tazuna:support-running-style:end-closer", source)
        self.assertIn("Switched from {old_names} to **{selected_role.name}**", source)
        self.assertNotIn("https://discord.gg/", source)
        self.assertIn('response = f"✅ Added **{role.name}**."', source)
        self.assertIn('response = f"✅ Removed **{role.name}**."', source)
        self.assertIn("Updates about club management, fan", source)
        self.assertIn("New Legends, raids, and other in-game", source)
        self.assertIn("support_server_prefix_command_is_allowed", source)
        self.assertIn("SUPPORT_SERVER_PREFIX_COMMANDS = frozenset()", source)
        self.assertIn("return command_name in SUPPORT_SERVER_PREFIX_COMMANDS", source)
        self.assertIn("async def on_message(message)", source)
        self.assertIn("The verification channel is deliberately slash-command-only.", source)
        self.assertIn("await message.delete()", source)
        self.assertIn("verification_message_delete_forbidden", source)
        self.assertIn("await bot.process_commands(message)", source)
        self.assertIn("The official Support Server is not a club installation.", source)
        self.assertIn(
            "A Discord member event must never fall through to\n"
            "    # an unrelated club",
            source,
        )
        self.assertIn("context=context, guild=member.guild", source)

    def test_website_roadmap_includes_terms_and_privacy_pages(self):
        roadmap = (ROOT / "docs" / "UMA_CLUB_BOT_CLUB_ROADMAP.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("**Terms of\n   Service**", roadmap)
        self.assertIn("**Privacy Policy**", roadmap)

    def test_roadmap_defers_owner_setup_guide_until_public_workflows_stabilize(self):
        roadmap = (ROOT / "docs" / "UMA_CLUB_BOT_CLUB_ROADMAP.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Bot Owner Setup Guide", roadmap)
        self.assertIn("official Support Server and Discord App directory", roadmap)


if __name__ == "__main__":
    unittest.main()
