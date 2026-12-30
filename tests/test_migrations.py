import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from Game import database
from Game.migration_sql import SQLITE_BASELINE_SQL
from Game.migrations import _execute_script, apply_schema_migrations
from Game.rewards import initialize_reward_tables
from scripts.seed_legacy_club import seed


class SchemaMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "migration.db"
        self.connection = sqlite3.connect(self.database_path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")

    def tearDown(self):
        self.connection.close()
        self.temp_dir.cleanup()

    def migrate(self):
        return apply_schema_migrations(self.connection)

    def test_empty_database_is_built_and_idempotent(self):
        self.assertEqual(self.migrate(), 25)
        self.assertEqual(self.migrate(), 25)

        versions = self.connection.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).fetchall()
        self.assertEqual(
            [row["version"] for row in versions],
            [
                1,
                2,
                3,
                4,
                5,
                6,
                7,
                8,
                9,
                10,
                11,
                12,
                13,
                14,
                15,
                16,
                17,
                18,
                19,
                20,
                21,
                22,
                23,
                24,
                25,
            ],
        )
        outing_columns = {
            row["name"]
            for row in self.connection.execute(
                "PRAGMA table_info(outing_fan_exchange)"
            ).fetchall()
        }
        self.assertIn("source_club_id", outing_columns)
        held_item_columns = {
            row["name"]
            for row in self.connection.execute(
                "PRAGMA table_info(trainee_held_items)"
            ).fetchall()
        }
        self.assertIn("slot_number", held_item_columns)
        installation_columns = {
            row["name"]
            for row in self.connection.execute(
                "PRAGMA table_info(guild_installations)"
            ).fetchall()
        }
        self.assertIn("game_channel_id", installation_columns)
        for table_name in (
            "players",
            "clubs",
            "guild_installations",
            "club_memberships",
            "club_reports",
            "club_audit_log",
            "club_reward_entitlements",
            "ura_seasons",
            "uma_moe_circle_cache",
            "uma_moe_refresh_backoff",
            "uma_moe_request_events",
            "club_member_state",
            "club_weekly_state",
            "club_strike_state",
            "club_report_delivery_claims",
            "club_membership_event_deliveries",
            "club_legacy_imports",
            "club_processed_reward_reports",
            "club_monthly_discipline_state",
            "club_verification_applications",
            "club_verification_attempts",
            "club_verification_claims",
            "club_ownership_reviews",
            "club_week_policy_snapshots",
            "club_provider_archive_notifications",
            "club_snapshot_migrations",
            "displayed_support_cards",
            "club_onboarding_state",
            "club_pending_historical_rewards",
        ):
            exists = self.connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table_name,),
            ).fetchone()
            self.assertIsNotNone(exists, table_name)

    def test_empty_database_does_not_require_runtime_gacha_cache(self):
        self.assertEqual(self.migrate(), 25)

    def test_existing_held_item_becomes_slot_one_during_migration(self):
        _execute_script(self.connection, SQLITE_BASELINE_SQL)
        self.connection.execute(
            """
            INSERT INTO trainee_held_items (
                user_id, card_id, item_key, item_data, equipped_at
            ) VALUES (1, 100101, 'bullet_shot', NULL, '2026-08-14T00:00:00+00:00')
            """
        )
        self.connection.commit()

        self.assertEqual(self.migrate(), 25)
        row = self.connection.execute(
            """
            SELECT item_key, slot_number
            FROM trainee_held_items
            WHERE user_id = 1 AND card_id = 100101
            """
        ).fetchone()
        self.assertEqual(dict(row), {"item_key": "bullet_shot", "slot_number": 1})

    def test_postgresql_contract_uses_production_types_and_scoped_keys(self):
        sql_path = (
            Path(__file__).resolve().parent.parent
            / "migrations"
            / "postgresql"
            / "0002_multi_club_foundation.sql"
        )
        sql = sql_path.read_text(encoding="utf-8")
        self.assertIn("JSONB", sql)
        self.assertIn("TIMESTAMPTZ", sql)
        self.assertIn("PRIMARY KEY (club_id, month_key)", sql)
        self.assertIn("UNIQUE (user_id, reward_type, period_key, reward_key)", sql)
        self.assertNotIn("AUTOINCREMENT", sql)

        provider_sql = (
            Path(__file__).resolve().parent.parent
            / "migrations"
            / "postgresql"
            / "0003_uma_moe_provider_cache.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("payload_json JSONB", provider_sql)
        self.assertIn("fetched_at TIMESTAMPTZ", provider_sql)
        self.assertIn("PRIMARY KEY (circle_id, period_key)", provider_sql)
        self.assertIn("CREATE TABLE uma_moe_refresh_backoff", provider_sql)

        club_state_sql = (
            Path(__file__).resolve().parent.parent
            / "migrations"
            / "postgresql"
            / "0004_transactional_club_state.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("payload_json JSONB", club_state_sql)
        self.assertIn("updated_at TIMESTAMPTZ", club_state_sql)
        self.assertIn("PRIMARY KEY (club_id, viewer_id)", club_state_sql)
        self.assertIn("CREATE TABLE club_processed_reward_reports", club_state_sql)
        self.assertIn("CREATE TABLE club_monthly_discipline_state", club_state_sql)

        verification_sql = (
            Path(__file__).resolve().parent.parent
            / "migrations"
            / "postgresql"
            / "0005_club_approval_verification.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("CREATE TABLE club_verification_applications", verification_sql)
        self.assertIn("CREATE TABLE club_verification_attempts", verification_sql)
        self.assertIn("CREATE TABLE club_ownership_reviews", verification_sql)
        self.assertIn("TIMESTAMPTZ", verification_sql)
        self.assertNotIn("AUTOINCREMENT", verification_sql)

        warning_mode_sql = (
            Path(__file__).resolve().parent.parent
            / "migrations"
            / "postgresql"
            / "0006_optional_warning_zone.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("warning_zone_enabled INTEGER", warning_mode_sql)
        self.assertIn("CHECK (warning_zone_enabled IN (0, 1))", warning_mode_sql)

        policy_sql = (
            Path(__file__).resolve().parent.parent
            / "migrations"
            / "postgresql"
            / "0007_club_policy_configuration.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("member_role_id TEXT", policy_sql)
        self.assertIn("week5_quota_enabled INTEGER", policy_sql)
        self.assertIn("CHECK (week5_quota_enabled IN (0, 1))", policy_sql)
        self.assertIn("consecutive_strikes_to_flag INTEGER", policy_sql)
        self.assertIn("fans_coverage_enabled INTEGER", policy_sql)
        self.assertIn("CHECK (fans_coverage_enabled IN (0, 1))", policy_sql)
        self.assertIn("CREATE TABLE club_week_policy_snapshots", policy_sql)
        self.assertIn("PRIMARY KEY (club_id, period_key, week_key)", policy_sql)

        race_origin_sql = (
            Path(__file__).resolve().parent.parent
            / "migrations"
            / "postgresql"
            / "0008_club_and_guild_race_origin.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("ALTER TABLE challenges", race_origin_sql)
        self.assertIn("ALTER TABLE races", race_origin_sql)
        self.assertIn("installation_id BIGINT", race_origin_sql)
        self.assertIn("guild_id TEXT", race_origin_sql)
        self.assertIn("idx_challenges_origin_status", race_origin_sql)
        self.assertIn("idx_races_origin_status", race_origin_sql)

        archive_alert_sql = (
            Path(__file__).resolve().parent.parent
            / "migrations"
            / "postgresql"
            / "0009_provider_archive_alert_delivery.sql"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "CREATE TABLE club_provider_archive_notifications",
            archive_alert_sql,
        )
        self.assertIn("claimed_at TIMESTAMPTZ", archive_alert_sql)
        self.assertIn(
            "PRIMARY KEY (club_id, recipient_discord_id)",
            archive_alert_sql,
        )

        snapshot_sql = (
            Path(__file__).resolve().parent.parent
            / "migrations"
            / "postgresql"
            / "0010_club_snapshot_migration_receipts.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("CREATE TABLE club_snapshot_migrations", snapshot_sql)
        self.assertIn("summary_json JSONB", snapshot_sql)
        self.assertIn("applied_at TIMESTAMPTZ", snapshot_sql)

    def test_reward_initializer_does_not_rewrite_migrated_tables(self):
        self.migrate()
        original_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(self.database_path)
        try:
            initialize_reward_tables()
        finally:
            database.DATABASE_PATH = original_path
        daily_columns = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(daily_claims)")
        }
        self.assertIn("source_club_id", daily_columns)
        self.assertIn("source_period_key", daily_columns)

    def test_legacy_data_is_adopted_and_preserved(self):
        _execute_script(self.connection, SQLITE_BASELINE_SQL)
        self.connection.execute(
            """
            INSERT INTO players (
                user_id, club_viewer_id, display_name, created_at, updated_at,
                economy_started_at, last_seen_at, last_viewer_id
            ) VALUES (10, 'viewer-10', 'Legacy Player', '2026-08-01',
                      '2026-08-02', '2026-08-01', '2026-08-02', 'viewer-10')
            """
        )
        self.connection.commit()

        self.migrate()

        player = self.connection.execute(
            "SELECT display_name FROM players WHERE user_id = 10"
        ).fetchone()
        link = self.connection.execute(
            "SELECT viewer_id FROM trainer_links WHERE user_id = 10"
        ).fetchone()
        membership = self.connection.execute(
            "SELECT club_id FROM club_memberships WHERE viewer_id = 'viewer-10'"
        ).fetchone()
        self.assertEqual(player["display_name"], "Legacy Player")
        self.assertEqual(link["viewer_id"], "viewer-10")
        self.assertEqual(membership["club_id"], 1)

    def test_one_club_per_guild_and_one_guild_per_club(self):
        self.migrate()
        now = "2026-08-03T00:00:00+00:00"
        club_two = self.connection.execute(
            """
            INSERT INTO clubs (circle_id, club_name, created_at, updated_at)
            VALUES ('circle-2', 'Club Two', ?, ?)
            """,
            (now, now),
        ).lastrowid
        self.connection.execute(
            """
            INSERT INTO guild_installations (
                club_id, guild_id, created_at, updated_at
            ) VALUES (1, 'guild-1', ?, ?)
            """,
            (now, now),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, created_at, updated_at
                ) VALUES (?, 'guild-1', ?, ?)
                """,
                (club_two, now, now),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, created_at, updated_at
                ) VALUES (1, 'guild-2', ?, ?)
                """,
                (now, now),
            )

    def test_quota_and_active_identity_constraints(self):
        self.migrate()
        now = "2026-08-03T00:00:00+00:00"
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, pass_quota, warning_quota,
                    created_at, updated_at
                ) VALUES (1, 'bad-quota', 100, 100, ?, ?)
                """,
                (now, now),
            )

        for user_id in (1, 2):
            self.connection.execute(
                """
                INSERT INTO players (
                    user_id, display_name, created_at, updated_at,
                    economy_started_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, f"Player {user_id}", now, now, now, now),
            )
        self.connection.execute(
            """
            INSERT INTO trainer_links (user_id, viewer_id, linked_at)
            VALUES (1, 'same-viewer', ?)
            """,
            (now,),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                """
                INSERT INTO trainer_links (user_id, viewer_id, linked_at)
                VALUES (2, 'same-viewer', ?)
                """,
                (now,),
            )

    def test_ura_months_are_isolated_by_club(self):
        self.migrate()
        now = "2026-08-03T00:00:00+00:00"
        club_two = self.connection.execute(
            """
            INSERT INTO clubs (circle_id, club_name, created_at, updated_at)
            VALUES ('circle-2', 'Club Two', ?, ?)
            """,
            (now, now),
        ).lastrowid
        self.connection.execute(
            """
            INSERT INTO players (
                user_id, display_name, created_at, updated_at,
                economy_started_at, last_seen_at
            ) VALUES (999, 'Cross Club Test', ?, ?, ?, ?)
            """,
            (now, now, now, now),
        )
        self.connection.execute(
            """
            INSERT INTO ura_seasons (club_id, month_key, started_at)
            VALUES (1, '2026-08', ?)
            """,
            (now,),
        )
        self.connection.execute(
            """
            INSERT INTO ura_seasons (club_id, month_key, started_at)
            VALUES (?, '2026-08', ?)
            """,
            (club_two, now),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                """
                INSERT INTO ura_participants (
                    club_id, month_key, user_id, joined_at
                ) VALUES (?, '2026-09', 999, ?)
                """,
                (club_two, now),
            )
        total = self.connection.execute(
            "SELECT COUNT(*) AS total FROM ura_seasons WHERE month_key = '2026-08'"
        ).fetchone()["total"]
        self.assertEqual(total, 2)

    def test_reports_are_unique_inside_each_club(self):
        self.migrate()
        now = "2026-08-03T00:00:00+00:00"
        club_two = self.connection.execute(
            """
            INSERT INTO clubs (circle_id, club_name, created_at, updated_at)
            VALUES ('circle-2', 'Club Two', ?, ?)
            """,
            (now, now),
        ).lastrowid
        for club_id in (1, club_two):
            self.connection.execute(
                """
                INSERT INTO club_reports (
                    club_id, report_key, report_type, period_key,
                    content_json, created_at
                ) VALUES (?, 'week-1', 'weekly', '2026-08-W1', '{}', ?)
                """,
                (club_id, now),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                """
                INSERT INTO club_reports (
                    club_id, report_key, report_type, period_key,
                    content_json, created_at
                ) VALUES (1, 'week-1', 'weekly', '2026-08-W1', '{}', ?)
                """,
                (now,),
            )

    def test_period_reward_cannot_be_reclaimed_after_changing_clubs(self):
        self.migrate()
        now = "2026-08-03T00:00:00+00:00"
        club_two = self.connection.execute(
            """
            INSERT INTO clubs (circle_id, club_name, created_at, updated_at)
            VALUES ('circle-2', 'Club Two', ?, ?)
            """,
            (now, now),
        ).lastrowid
        self.connection.execute(
            """
            INSERT INTO players (
                user_id, display_name, created_at, updated_at,
                economy_started_at, last_seen_at
            ) VALUES (1, 'Reward Test', ?, ?, ?, ?)
            """,
            (now, now, now, now),
        )
        self.connection.execute(
            """
            INSERT INTO club_reward_entitlements (
                user_id, source_club_id, reward_type,
                period_key, reward_key, granted_at
            ) VALUES (1, 1, 'weekly_quota', '2026-08-W1', 'pass', ?)
            """,
            (now,),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                """
                INSERT INTO club_reward_entitlements (
                    user_id, source_club_id, reward_type,
                    period_key, reward_key, granted_at
                ) VALUES (1, ?, 'weekly_quota', '2026-08-W1', 'pass', ?)
                """,
                (club_two, now),
            )

    def test_legacy_seed_is_dry_run_by_default_and_idempotent(self):
        self.migrate()
        args = SimpleNamespace(
            database=self.database_path,
            circle_id="circle-one",
            club_name="Pilot Club",
            guild_id="guild-one",
            owner_discord_id="owner-one",
            leader_viewer_id="leader-one",
            officer_role_id=None,
            bot_channel_id=None,
            weekly_channel_id=None,
            monthly_channel_id=None,
            member_status_channel_id=None,
            ura_league_channel_id=None,
            pass_quota=21_000_000,
            warning_quota=18_000_000,
            apply=False,
        )
        self.assertIn("dry run", seed(args))
        pending = self.connection.execute(
            "SELECT status FROM clubs WHERE club_id = 1"
        ).fetchone()["status"]
        self.assertEqual(pending, "migration_pending")

        args.apply = True
        self.assertEqual(seed(args), "applied")
        self.assertEqual(seed(args), "applied")
        active = self.connection.execute(
            "SELECT circle_id, status FROM clubs WHERE club_id = 1"
        ).fetchone()
        self.assertEqual(active["circle_id"], "circle-one")
        self.assertEqual(active["status"], "active")


if __name__ == "__main__":
    unittest.main()
