import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from Game import database
from Game.club_admin import (
    set_installation_status,
    transfer_verified_club_owner,
    update_installation_configuration,
    update_installation_quotas,
)
from Game.club_context import (
    ClubAccessError,
    PermissionLevel,
    active_context_for_user,
    get_club_context,
    permission_level,
    reconcile_club_memberships,
    record_audit_event,
    require_active_club_context,
    require_active_member,
    validate_installation_bindings,
)
from Game.interaction_security import (
    OperationLock,
    authorize_view_interaction,
    interaction_belongs_to_owner,
)
from Game.linking import link_player_identity, unlink_player_identity
from Game.migrations import apply_schema_migrations


NOW = "2026-08-09T00:00:00+00:00"


class FakeResponse:
    def __init__(self):
        self.messages = []

    def is_done(self):
        return False

    async def send_message(self, message, ephemeral=False):
        self.messages.append((message, ephemeral))


class FakeInteraction:
    def __init__(self, user_id, guild_id=None):
        self.user = SimpleNamespace(id=user_id)
        self.guild_id = guild_id
        self.response = FakeResponse()
        self.followup = SimpleNamespace(send=None)


class SlottedFakeInteraction:
    __slots__ = ("user", "guild_id", "response", "followup")

    def __init__(self, user_id, guild_id=None):
        self.user = SimpleNamespace(id=user_id)
        self.guild_id = guild_id
        self.response = FakeResponse()
        self.followup = SimpleNamespace(send=None)


class ClubAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "authorization.db"
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(self.database_path)

        with database.database_connection() as connection:
            apply_schema_migrations(connection)
            connection.execute(
                """
                UPDATE clubs
                SET circle_id = 'circle-a', club_name = 'Club A',
                    leader_viewer_id = 'viewer-owner-a', status = 'active',
                    updated_at = ?, verified_at = ?
                WHERE club_id = 1
                """,
                (NOW, NOW),
            )
            connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, verified_owner_discord_id,
                    officer_role_id, bot_channel_id, game_channel_id,
                    weekly_channel_id,
                    monthly_channel_id, member_status_channel_id,
                    ura_league_channel_id, pass_quota, warning_quota,
                    status, created_at, updated_at, verified_at
                ) VALUES (
                    1, 'guild-a', '9001', 'role-officer-a',
                    'channel-bot-a', 'channel-game-a', 'channel-weekly-a',
                    'channel-monthly-a',
                    'channel-members-a', 'channel-ura-a', 21000000, 18000000,
                    'active', ?, ?, ?
                )
                """,
                (NOW, NOW, NOW),
            )
            self.club_b = connection.execute(
                """
                INSERT INTO clubs (
                    circle_id, club_name, leader_viewer_id, status,
                    created_at, updated_at, verified_at
                ) VALUES (
                    'circle-b', 'Club B', 'viewer-owner-b', 'active', ?, ?, ?
                )
                """,
                (NOW, NOW, NOW),
            ).lastrowid
            connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, verified_owner_discord_id,
                    officer_role_id, bot_channel_id, game_channel_id,
                    weekly_channel_id,
                    monthly_channel_id, member_status_channel_id,
                    ura_league_channel_id, pass_quota, warning_quota,
                    status, created_at, updated_at, verified_at
                ) VALUES (
                    ?, 'guild-b', '9002', 'role-officer-b',
                    'channel-bot-b', 'channel-game-b', 'channel-weekly-b',
                    'channel-monthly-b',
                    'channel-members-b', 'channel-ura-b', 14000000, 11000000,
                    'active', ?, ?, ?
                )
                """,
                (self.club_b, NOW, NOW, NOW),
            )
            self._insert_player(connection, 101, "Player A", "viewer-a", 1)
            self._insert_player(
                connection,
                202,
                "Player B",
                "viewer-b",
                self.club_b,
            )
            self._insert_player(connection, 303, "Unlinked", None, None)
            # The two fixture clubs already have established membership
            # histories. New-club baseline behavior is covered separately.
            connection.execute(
                """
                INSERT INTO club_onboarding_state (
                    club_id, membership_baselined_at, membership_baseline_member_count
                ) VALUES (1, ?, 1), (?, ?, 1)
                """,
                (NOW, self.club_b, NOW),
            )

        self.context_a = require_active_club_context("guild-a")
        self.context_b = require_active_club_context("guild-b")

    def tearDown(self):
        database.DATABASE_PATH = self.original_database_path
        self.temp_dir.cleanup()

    @staticmethod
    def _insert_player(connection, user_id, name, viewer_id, club_id):
        connection.execute(
            """
            INSERT INTO players (
                user_id, club_viewer_id, last_viewer_id, display_name,
                created_at, updated_at, economy_started_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, viewer_id, viewer_id, name, NOW, NOW, NOW, NOW),
        )
        if viewer_id is None:
            return
        connection.execute(
            """
            INSERT INTO trainer_links (user_id, viewer_id, linked_at)
            VALUES (?, ?, ?)
            """,
            (user_id, viewer_id, NOW),
        )
        connection.execute(
            """
            INSERT INTO club_memberships (
                club_id, viewer_id, trainer_name, joined_at, last_synced_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (club_id, viewer_id, name, NOW, NOW),
        )

    def test_guild_resolves_only_its_approved_club(self):
        self.assertEqual(get_club_context("guild-a").club_name, "Club A")
        self.assertEqual(get_club_context("guild-b").club_name, "Club B")
        with self.assertRaisesRegex(ClubAccessError, "not approved"):
            require_active_club_context("fake-guild")

    def test_every_blocking_status_is_rejected(self):
        statuses = (
            "pending",
            "suspended",
            "deletion_requested",
            "deleted",
        )
        for status in statuses:
            with self.subTest(status=status):
                with database.database_connection() as connection:
                    connection.execute(
                        "UPDATE guild_installations SET status = ? WHERE club_id = 1",
                        (status,),
                    )
                with self.assertRaises(ClubAccessError) as raised:
                    require_active_club_context("guild-a")
                self.assertEqual(raised.exception.code, status)
        with database.database_connection() as connection:
            connection.execute(
                "UPDATE guild_installations SET status = 'active' WHERE club_id = 1"
            )

    def test_ownership_review_keeps_ordinary_access_but_removes_owner_authority(self):
        with database.database_connection() as connection:
            connection.execute(
                "UPDATE clubs SET status = 'ownership_review' WHERE club_id = 1"
            )
            connection.execute(
                "UPDATE guild_installations SET status = 'ownership_review' WHERE club_id = 1"
            )
        context = require_active_club_context("guild-a")
        self.assertEqual(
            permission_level(context, 9001),
            PermissionLevel.PUBLIC,
        )
        self.assertEqual(
            permission_level(context, 101),
            PermissionLevel.MEMBER,
        )

    def test_linked_member_cannot_cross_club_boundary(self):
        membership = require_active_member(self.context_a, 101)
        self.assertEqual(membership["viewer_id"], "viewer-a")
        with self.assertRaisesRegex(ClubAccessError, "not an active member"):
            require_active_member(self.context_b, 101)
        with self.assertRaisesRegex(ClubAccessError, "not linked"):
            require_active_member(self.context_a, 303)

    def test_exact_role_id_is_required_for_officer_access(self):
        exact = permission_level(
            self.context_a,
            303,
            member_role_ids=("role-officer-a",),
            guild_role_ids=("role-officer-a", "same-name-fake-role"),
        )
        fake = permission_level(
            self.context_a,
            303,
            member_role_ids=("same-name-fake-role",),
            guild_role_ids=("role-officer-a", "same-name-fake-role"),
        )
        missing_from_guild = permission_level(
            self.context_a,
            303,
            member_role_ids=("role-officer-a",),
            guild_role_ids=("same-name-fake-role",),
        )
        self.assertEqual(exact, PermissionLevel.OFFICER)
        self.assertEqual(fake, PermissionLevel.PUBLIC)
        self.assertEqual(missing_from_guild, PermissionLevel.PUBLIC)

    def test_permission_levels_are_distinct(self):
        self.assertEqual(
            permission_level(self.context_a, 5000, bot_owner_id=5000),
            PermissionLevel.BOT_OWNER,
        )
        self.assertEqual(
            permission_level(self.context_a, 9001),
            PermissionLevel.CLUB_OWNER,
        )
        self.assertEqual(
            permission_level(self.context_a, 101),
            PermissionLevel.MEMBER,
        )
        self.assertEqual(
            permission_level(self.context_a, 303),
            PermissionLevel.PUBLIC,
        )

    def test_channel_and_role_bindings_must_belong_to_the_guild(self):
        role_bindings = {"role-officer-a": "guild-a"}
        channel_bindings = {
            self.context_a.channel_id(field): "guild-a"
            for field in (
                "bot_channel_id",
                "game_channel_id",
                "weekly_channel_id",
                "monthly_channel_id",
                "member_status_channel_id",
                "ura_league_channel_id",
            )
        }
        self.assertEqual(
            validate_installation_bindings(
                self.context_a,
                "guild-a",
                role_guild_ids=role_bindings,
                channel_guild_ids=channel_bindings,
            ),
            [],
        )
        channel_bindings["channel-monthly-a"] = "guild-b"
        issues = validate_installation_bindings(
            self.context_a,
            "guild-a",
            role_guild_ids=role_bindings,
            channel_guild_ids=channel_bindings,
        )
        self.assertTrue(any("monthly_channel_id" in issue for issue in issues))

    def test_command_channels_can_be_open_to_the_entire_approved_server(self):
        open_channels = replace(
            self.context_a,
            bot_channel_id=None,
            game_channel_id=None,
        )
        role_bindings = {"role-officer-a": "guild-a"}
        channel_bindings = {
            open_channels.channel_id(field): "guild-a"
            for field in (
                "weekly_channel_id",
                "monthly_channel_id",
                "member_status_channel_id",
                "ura_league_channel_id",
            )
        }
        self.assertEqual(
            validate_installation_bindings(
                open_channels,
                "guild-a",
                role_guild_ids=role_bindings,
                channel_guild_ids=channel_bindings,
            ),
            [],
        )

    def test_membership_reconciliation_tracks_leave_rejoin_and_transfer(self):
        changes = reconcile_club_memberships(
            self.context_a,
            {"viewer-a": {"name": "Player A", "status": "left"}},
            occurred_at="2026-08-09T01:00:00+00:00",
        )
        self.assertEqual(changes, {"joined": 0, "rejoined": 0, "left": 1})
        changes = reconcile_club_memberships(
            self.context_a,
            {"viewer-a": {"name": "Player A", "status": "veteran"}},
            occurred_at="2026-08-09T02:00:00+00:00",
        )
        self.assertEqual(changes["rejoined"], 1)

        changes = reconcile_club_memberships(
            self.context_b,
            {
                "viewer-a": {"name": "Player A", "status": "veteran"},
                "viewer-b": {"name": "Player B", "status": "veteran"},
            },
            occurred_at="2026-08-09T03:00:00+00:00",
        )
        self.assertEqual(changes["joined"], 1)
        with database.database_connection() as connection:
            active = connection.execute(
                """
                SELECT club_id FROM club_memberships
                WHERE viewer_id = 'viewer-a' AND left_at IS NULL
                """
            ).fetchall()
        self.assertEqual([row["club_id"] for row in active], [self.club_b])

    def test_first_complete_roster_is_a_silent_baseline_then_tracks_rejoins(self):
        with database.database_connection() as connection:
            club_id = connection.execute(
                """
                INSERT INTO clubs (
                    circle_id, club_name, status, created_at, updated_at
                ) VALUES ('circle-c', 'Club C', 'active', ?, ?)
                """,
                (NOW, NOW),
            ).lastrowid
            connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, pass_quota, warning_quota, status,
                    created_at, updated_at
                ) VALUES (?, 'guild-c', 21000000, 18000000, 'active', ?, ?)
                """,
                (club_id, NOW, NOW),
            )
        context = require_active_club_context("guild-c")

        baseline = reconcile_club_memberships(
            context,
            {
                "viewer-c1": {"name": "Veteran One", "status": "veteran"},
                "viewer-c2": {"name": "Veteran Two", "status": "veteran"},
            },
            occurred_at="2026-08-09T01:00:00+00:00",
        )
        self.assertEqual(baseline, {"joined": 0, "rejoined": 0, "left": 0})
        with database.database_connection() as connection:
            events = connection.execute(
                "SELECT COUNT(*) AS total FROM club_membership_events WHERE club_id = ?",
                (club_id,),
            ).fetchone()["total"]
        self.assertEqual(events, 0)

        departed = reconcile_club_memberships(
            context,
            {"viewer-c1": {"name": "Veteran One", "status": "veteran"}},
            occurred_at="2026-08-09T02:00:00+00:00",
        )
        self.assertEqual(departed, {"joined": 0, "rejoined": 0, "left": 1})
        returned = reconcile_club_memberships(
            context,
            {
                "viewer-c1": {"name": "Veteran One", "status": "veteran"},
                "viewer-c2": {"name": "Veteran Two", "status": "veteran"},
            },
            occurred_at="2026-08-09T03:00:00+00:00",
        )
        self.assertEqual(returned, {"joined": 0, "rejoined": 1, "left": 0})

    def test_sensitive_action_audit_is_scoped_to_installation(self):
        record_audit_event(
            "officer_note_set",
            context=self.context_a,
            actor_discord_id=777,
            target_type="viewer",
            target_id="viewer-a",
            details={"new_length": 12},
        )
        with database.database_connection() as connection:
            row = connection.execute(
                "SELECT * FROM club_audit_log WHERE event_type = 'officer_note_set'"
            ).fetchone()
        self.assertEqual(row["club_id"], self.context_a.club_id)
        self.assertEqual(row["installation_id"], self.context_a.installation_id)
        self.assertEqual(json.loads(row["details_json"]), {"new_length": 12})

    def test_configuration_and_status_changes_are_audited(self):
        update_installation_configuration(
            self.context_a,
            5000,
            officer_role_id="new-officer-role",
            bot_channel_id="new-bot-channel",
            game_channel_id="new-game-channel",
            weekly_channel_id="new-weekly-channel",
            monthly_channel_id="new-monthly-channel",
            member_status_channel_id="new-member-channel",
            ura_league_channel_id=None,
            pass_quota=20_000_000,
            warning_quota=16_000_000,
        )
        set_installation_status(
            self.context_a,
            5000,
            "ownership_review",
            reason="Leader changed in the provider data.",
        )
        with database.database_connection() as connection:
            installation = connection.execute(
                "SELECT * FROM guild_installations WHERE club_id = 1"
            ).fetchone()
            club = connection.execute(
                "SELECT * FROM clubs WHERE club_id = 1"
            ).fetchone()
            events = connection.execute(
                """
                SELECT event_type FROM club_audit_log
                WHERE club_id = 1
                ORDER BY audit_id
                """
            ).fetchall()
        self.assertEqual(installation["officer_role_id"], "new-officer-role")
        self.assertEqual(installation["pass_quota"], 20_000_000)
        self.assertEqual(installation["status"], "ownership_review")
        self.assertEqual(installation["verified_owner_discord_id"], "9001")
        self.assertEqual(club["leader_viewer_id"], "viewer-owner-a")
        self.assertEqual(
            [event["event_type"] for event in events],
            [
                "installation_configuration_changed",
                "installation_status_changed",
            ],
        )

    def test_direct_owner_transfer_cannot_bypass_verification(self):
        with self.assertRaisesRegex(ValueError, "verified club application"):
            transfer_verified_club_owner(
                self.context_a,
                5000,
                new_owner_discord_id=9010,
                new_leader_viewer_id="viewer-owner-new",
            )

    def test_invalid_quota_configuration_is_rejected_before_writing(self):
        with self.assertRaisesRegex(ValueError, "cannot exceed"):
            update_installation_configuration(
                self.context_a,
                5000,
                officer_role_id=None,
                bot_channel_id="channel-bot-a",
                game_channel_id="channel-game-a",
                weekly_channel_id="channel-weekly-a",
                monthly_channel_id="channel-monthly-a",
                member_status_channel_id="channel-members-a",
                ura_league_channel_id="channel-ura-a",
                pass_quota=10,
                warning_quota=11,
            )

    def test_equal_warning_and_pass_quota_disables_warning_zone(self):
        update_installation_configuration(
            self.context_a,
            5000,
            officer_role_id=None,
            bot_channel_id="channel-bot-a",
            game_channel_id="channel-game-a",
            weekly_channel_id="channel-weekly-a",
            monthly_channel_id="channel-monthly-a",
            member_status_channel_id="channel-members-a",
            ura_league_channel_id="channel-ura-a",
            pass_quota=21_000_000,
            warning_quota=21_000_000,
        )
        context = get_club_context("guild-a")
        self.assertEqual(context.warning_quota, context.pass_quota)
        self.assertFalse(context.warning_zone_enabled)
        with database.database_connection() as connection:
            stored = connection.execute(
                """
                SELECT warning_quota, warning_zone_enabled
                FROM guild_installations WHERE club_id = 1
                """
            ).fetchone()
        self.assertEqual(stored["warning_quota"], 20_999_999)
        self.assertEqual(stored["warning_zone_enabled"], 0)

    def test_quota_only_update_preserves_bindings_and_is_audited(self):
        before = self.context_a
        update_installation_quotas(
            before,
            5000,
            pass_quota=14_000_000,
            warning_quota=12_000_000,
        )
        after = get_club_context("guild-a")
        self.assertEqual(after.pass_quota, 14_000_000)
        self.assertEqual(after.warning_quota, 12_000_000)
        self.assertTrue(after.warning_zone_enabled)
        self.assertEqual(after.officer_role_id, before.officer_role_id)
        self.assertEqual(after.bot_channel_id, before.bot_channel_id)
        self.assertEqual(after.game_channel_id, before.game_channel_id)
        with database.database_connection() as connection:
            audit = connection.execute(
                """
                SELECT details_json FROM club_audit_log
                WHERE event_type = 'installation_quotas_changed'
                ORDER BY audit_id DESC LIMIT 1
                """
            ).fetchone()
        self.assertEqual(
            json.loads(audit["details_json"]),
            {
                "pass_quota": 14_000_000,
                "warning_quota": 12_000_000,
                "warning_zone_enabled": True,
            },
        )

    def test_link_and_unlink_dual_write_identity_history(self):
        link_player_identity(303, "viewer-new")
        with database.database_connection() as connection:
            player = connection.execute(
                "SELECT club_viewer_id FROM players WHERE user_id = 303"
            ).fetchone()
            link = connection.execute(
                """
                SELECT viewer_id, unlinked_at FROM trainer_links
                WHERE user_id = 303 ORDER BY link_id DESC LIMIT 1
                """
            ).fetchone()
        self.assertEqual(player["club_viewer_id"], "viewer-new")
        self.assertEqual(link["viewer_id"], "viewer-new")
        self.assertIsNone(link["unlinked_at"])

        unlink_player_identity(303)
        with database.database_connection() as connection:
            player = connection.execute(
                "SELECT club_viewer_id, last_viewer_id FROM players WHERE user_id = 303"
            ).fetchone()
            link = connection.execute(
                "SELECT unlinked_at FROM trainer_links WHERE user_id = 303"
            ).fetchone()
        self.assertIsNone(player["club_viewer_id"])
        self.assertEqual(player["last_viewer_id"], "viewer-new")
        self.assertIsNotNone(link["unlinked_at"])

    def test_link_rejects_cross_club_or_replacing_existing_identity(self):
        with self.assertRaisesRegex(ValueError, "not an active member"):
            link_player_identity(303, "viewer-a", club_id=self.club_b)
        with self.assertRaisesRegex(ValueError, "Unlink the existing trainer"):
            link_player_identity(101, "viewer-unrelated")
        with database.database_connection() as connection:
            self.assertEqual(
                connection.execute("SELECT club_viewer_id FROM players WHERE user_id=101").fetchone()[0],
                "viewer-a",
            )
            self.assertIsNone(
                connection.execute("SELECT club_viewer_id FROM players WHERE user_id=303").fetchone()[0]
            )

    def test_unlink_revalidates_viewer_and_club_inside_transaction(self):
        with self.assertRaisesRegex(ValueError, "identity changed"):
            unlink_player_identity(101, expected_viewer_id="viewer-old", club_id=1)
        with self.assertRaisesRegex(ValueError, "not linked to this club"):
            unlink_player_identity(101, expected_viewer_id="viewer-a", club_id=self.club_b)
        with database.database_connection() as conn:
            self.assertEqual(conn.execute("SELECT club_viewer_id FROM players WHERE user_id=101").fetchone()[0],
                             "viewer-a")
        unlink_player_identity(101, expected_viewer_id="viewer-a", club_id=1)
        with database.database_connection() as conn:
            self.assertIsNone(conn.execute("SELECT club_viewer_id FROM players WHERE user_id=101").fetchone()[0])

    async def test_view_authorization_and_owner_guard(self):
        interaction = FakeInteraction(101, guild_id="guild-a")
        view = SimpleNamespace(club_access_level="member")
        self.assertTrue(await authorize_view_interaction(view, interaction))

        slotted_interaction = SlottedFakeInteraction(101, guild_id="guild-a")
        self.assertTrue(
            await authorize_view_interaction(view, slotted_interaction)
        )

        with self.assertRaises(ClubAccessError):
            await authorize_view_interaction(
                view,
                FakeInteraction(202, guild_id="guild-a"),
            )

        wrong_owner = FakeInteraction(202, guild_id="guild-b")
        self.assertFalse(await interaction_belongs_to_owner(wrong_owner, 101))
        self.assertTrue(wrong_owner.response.messages[0][1])

    async def test_operation_lock_rejects_duplicate_processing(self):
        lock = OperationLock()
        async with lock.hold() as acquired:
            self.assertTrue(acquired)
            async with lock.hold() as duplicate:
                self.assertFalse(duplicate)
        self.assertFalse(lock.locked)

    def test_dm_context_follows_the_users_active_membership(self):
        self.assertEqual(active_context_for_user(101).guild_id, "guild-a")
        self.assertEqual(active_context_for_user(202).guild_id, "guild-b")
        self.assertIsNone(active_context_for_user(303))


if __name__ == "__main__":
    unittest.main()
