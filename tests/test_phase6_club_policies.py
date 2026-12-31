import json
import tempfile
import unittest
from pathlib import Path

from Game import database
from Game.club_context import require_active_club_context
from Game.club_policies import (
    resolve_week_policy,
    update_club_policy,
    week5_threshold,
    week_number_for_day,
)
from Game.migrations import apply_schema_migrations
from Game.reward_periods import weekly_period_completed_at
from club.quota import STRIKE, determine_status
from club.strike_engine import process_strikes
from club.weekly_report import generate_weekly_report


NOW = "2026-08-11T00:00:00+00:00"


class Phase6ClubPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(Path(self.temp_dir.name) / "policies.db")
        with database.database_connection() as connection:
            apply_schema_migrations(connection)
            connection.execute(
                """
                UPDATE clubs
                SET circle_id = 'circle-a', club_name = 'Club A',
                    status = 'active', updated_at = ?, verified_at = ?
                WHERE club_id = 1
                """,
                (NOW, NOW),
            )
            connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, verified_owner_discord_id,
                    pass_quota, warning_quota, status,
                    created_at, updated_at, verified_at
                ) VALUES (1, 'guild-a', '9001', 21000000, 18000000,
                          'active', ?, ?, ?)
                """,
                (NOW, NOW, NOW),
            )
            club_b = connection.execute(
                """
                INSERT INTO clubs (
                    circle_id, club_name, status, created_at, updated_at,
                    verified_at
                ) VALUES ('circle-b', 'Club B', 'active', ?, ?, ?)
                """,
                (NOW, NOW, NOW),
            ).lastrowid
            connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, verified_owner_discord_id,
                    pass_quota, warning_quota, status,
                    created_at, updated_at, verified_at
                ) VALUES (?, 'guild-b', '9002', 14000000, 11000000,
                          'active', ?, ?, ?)
                """,
                (club_b, NOW, NOW, NOW),
            )
        self.context_a = require_active_club_context("guild-a")
        self.context_b = require_active_club_context("guild-b")

    def tearDown(self):
        database.DATABASE_PATH = self.original_database_path
        self.temp_dir.cleanup()

    def test_policy_defaults_and_club_isolation(self):
        self.assertFalse(self.context_a.week5_quota_enabled)
        self.assertEqual(self.context_a.consecutive_strikes_to_flag, 2)
        self.assertFalse(self.context_a.fans_coverage_enabled)
        self.assertIsNone(self.context_a.member_role_id)

        policy_a = resolve_week_policy(self.context_a, "2026-08", 1)
        policy_b = resolve_week_policy(self.context_b, "2026-08", 1)
        self.assertEqual(policy_a.pass_quota, 21_000_000)
        self.assertEqual(policy_b.pass_quota, 14_000_000)
        self.assertNotEqual(policy_a.club_id, policy_b.club_id)

    def test_week5_calculation_and_calendar_selection(self):
        self.assertEqual(week5_threshold(21_000_000, days_in_month=31), 7_500_000)
        self.assertEqual(week5_threshold(21_000_000, days_in_month=30), 4_500_000)
        self.assertEqual(week5_threshold(21_000_000, days_in_month=29), 1_500_000)
        self.assertEqual(week5_threshold(21_000_000, days_in_month=28), 0)
        self.assertIsNone(
            week_number_for_day(31, days_in_month=31, week5_enabled=False)
        )
        self.assertEqual(
            week_number_for_day(31, days_in_month=31, week5_enabled=True),
            5,
        )
        self.assertEqual(
            weekly_period_completed_at("2026-08", "week5").isoformat(),
            "2026-09-01T15:00:00+00:00",
        )

    def test_disabled_warning_zone_has_no_warning_result(self):
        with database.database_connection() as connection:
            connection.execute(
                """
                UPDATE guild_installations
                SET warning_zone_enabled = 0
                WHERE club_id = 1
                """
            )
        context = require_active_club_context("guild-a")
        policy = resolve_week_policy(context, "2026-08", 1)
        self.assertEqual(policy.warning_quota, policy.pass_quota)
        self.assertEqual(
            determine_status(
                policy.pass_quota - 1,
                policy.pass_quota,
                policy.warning_quota,
            ),
            STRIKE,
        )

    def test_configurable_strike_threshold_is_frozen_per_week(self):
        weekly_results = {
            "2026-08": {
                f"week{week}": {
                    "viewer-a": {
                        "name": "A",
                        "fans": 0,
                        "status": "STRIKE",
                    }
                }
                for week in range(1, 4)
            }
        }
        thresholds = {
            f"2026-08-week{week}": 3
            for week in range(1, 4)
        }
        strikes = process_strikes(weekly_results, {}, thresholds)
        self.assertTrue(strikes["viewer-a"]["needs_removal"])
        self.assertEqual(strikes["viewer-a"]["flagged_on"], "2026-08-week3")

        del weekly_results["2026-08"]["week3"]
        strikes = process_strikes(weekly_results, {}, thresholds)
        self.assertFalse(strikes["viewer-a"]["needs_removal"])

    def test_weekly_report_uses_effective_quota_and_overtime_threshold(self):
        update_club_policy(
            self.context_a,
            777,
            member_role_id=None,
            week5_quota_enabled=False,
            consecutive_strikes_to_flag=2,
            overtime_rank_thresholds=(500, None, None, None, None),
            fans_coverage_enabled=False,
        )
        context = require_active_club_context("guild-a")
        policy = resolve_week_policy(context, "2026-08", 1)
        weekly_results = {
            "2026-08": {
                "week1": {
                    "viewer-a": {
                        "name": "A",
                        "fans": 10_500_000,
                        "status": "STRIKE",
                    }
                }
            }
        }
        report = generate_weekly_report(
            "2026-08",
            "week1",
            weekly_results,
            {},
            {},
            {},
            {"2026-08": {"rank": 501}},
            policy=policy,
        )
        self.assertTrue(report["overtime"])
        self.assertEqual(report["pass_quota_snapshot"], 21_000_000)
        self.assertEqual(report["economy_members"][0]["quota_percentage"], 50.0)

        report = generate_weekly_report(
            "2026-08",
            "week1",
            weekly_results,
            {},
            {},
            {},
            {"2026-08": {"rank": 500}},
            policy=policy,
        )
        self.assertFalse(report["overtime"])

    def test_policy_update_is_audited_and_exposes_member_role(self):
        update_club_policy(
            self.context_a,
            777,
            member_role_id="role-members-a",
            week5_quota_enabled=True,
            consecutive_strikes_to_flag=3,
            overtime_rank_thresholds=(425, 450, 475, 500, None),
            fans_coverage_enabled=True,
        )
        context = require_active_club_context("guild-a")
        self.assertEqual(context.member_role_id, "role-members-a")
        self.assertTrue(context.week5_quota_enabled)
        self.assertEqual(context.consecutive_strikes_to_flag, 3)
        self.assertEqual(context.overtime_week3_rank, 475)
        self.assertTrue(context.fans_coverage_enabled)
        with database.database_connection() as connection:
            audit = connection.execute(
                """
                SELECT event_type, details_json
                FROM club_audit_log
                WHERE club_id = 1
                ORDER BY audit_id DESC LIMIT 1
                """
            ).fetchone()
        self.assertEqual(audit["event_type"], "club_policy_changed")
        self.assertEqual(json.loads(audit["details_json"])["member_role_id"], "role-members-a")

    def test_finalized_policy_is_immutable(self):
        original = resolve_week_policy(
            self.context_a,
            "2026-08",
            1,
            finalize=True,
        )
        with database.database_connection() as connection:
            connection.execute(
                """
                UPDATE guild_installations
                SET pass_quota = 30000000, warning_quota = 25000000
                WHERE club_id = 1
                """
            )
        changed_context = require_active_club_context("guild-a")
        frozen = resolve_week_policy(changed_context, "2026-08", 1)
        self.assertTrue(frozen.finalized)
        self.assertEqual(frozen.pass_quota, original.pass_quota)
        self.assertEqual(frozen.warning_quota, original.warning_quota)

    def test_fans_coverage_uses_active_members_only(self):
        with database.database_connection() as connection:
            for viewer_id, name in (("a", "A"), ("b", "B"), ("left", "Left")):
                connection.execute(
                    """
                    INSERT INTO club_memberships (
                        club_id, viewer_id, trainer_name, joined_at,
                        left_at, last_synced_at
                    ) VALUES (1, ?, ?, ?, ?, ?)
                    """,
                    (
                        viewer_id,
                        name,
                        NOW,
                        NOW if viewer_id == "left" else None,
                        NOW,
                    ),
                )
        resolve_week_policy(self.context_a, "2026-08", 1, finalize=True)
        results = {
            "a": {"name": "A", "fans": 6_000_000, "status": "STRIKE"},
            "b": {"name": "B", "fans": 8_000_000, "status": "STRIKE"},
            "left": {"name": "Left", "fans": 0, "status": "STRIKE"},
        }
        with database.database_connection() as connection:
            connection.execute(
                """
                INSERT INTO club_weekly_state (
                    club_id, period_key, week_key, payload_json,
                    finalized_at, updated_at
                ) VALUES (1, '2026-08', 'week1', ?, ?, ?)
                """,
                (json.dumps(results), NOW, NOW),
            )
            connection.execute(
                """
                UPDATE guild_installations
                SET fans_coverage_enabled = 1
                WHERE club_id = 1
                """
            )
        coverage_context = require_active_club_context("guild-a")
        week_two = resolve_week_policy(coverage_context, "2026-08", 2)
        self.assertEqual(week_two.coverage_surcharge, 14_000_000)
        self.assertEqual(week_two.pass_quota, 35_000_000)
        self.assertEqual(week_two.warning_quota, 32_000_000)
        self.assertEqual(week_two.coverage_source_week_key, "week1")


if __name__ == "__main__":
    unittest.main()
