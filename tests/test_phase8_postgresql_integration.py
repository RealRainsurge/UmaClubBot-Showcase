import asyncio
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Game import database, maintenance, operations

from Game.postgres_database import connect_postgresql
from Game.postgres_migrations import (
    apply_postgresql_migrations,
    discover_postgresql_migrations,
)
from Game.migrations import apply_schema_migrations
from Game.postgresql_cutover import (
    TOLERATED_TARGET_COLUMNS,
    migrate_sqlite_to_postgresql,
    sha256_file,
)


DATABASE_URL = os.environ.get("TEST_POSTGRES_DATABASE_URL")


@unittest.skipUnless(DATABASE_URL, "disposable PostgreSQL URL not configured")
class PostgreSQLIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema_version = apply_postgresql_migrations(DATABASE_URL)

    def setUp(self):
        self.connection = connect_postgresql(DATABASE_URL)

    def tearDown(self):
        self.connection.rollback()
        self.connection.close()

    def test_runtime_readiness_and_maintenance_on_migrated_postgresql(self):
        health = operations.RuntimeHealth()
        health.mark_database_ready(self.schema_version)
        health.mark_discord_ready()
        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL), \
             mock.patch.object(operations, "runtime_health", health):
            self.assertTrue(operations.probe_database())
            self.assertEqual(
                asyncio.run(operations.HealthServer()._ready(None)).status,
                200,
            )
            self.assertFalse(maintenance.maintenance_is_enabled())
            try:
                maintenance.set_maintenance_mode(True, 1)
                self.assertTrue(maintenance.maintenance_is_enabled())
                maintenance.set_maintenance_mode(False, 1)
                self.assertFalse(maintenance.maintenance_is_enabled())
            finally:
                self.connection.execute(
                    "DELETE FROM bot_settings WHERE setting_key = ?",
                    (maintenance.MAINTENANCE_KEY,),
                )
                self.connection.commit()

    def test_concurrent_player_creation_on_postgresql(self):
        from test_atomic_player_accounts import check_concurrent_creation

        user_id = 9_901_726
        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            try:
                check_concurrent_creation(self, user_id)
            finally:
                self.connection.execute("DELETE FROM players WHERE user_id=?", (user_id,))
                self.connection.commit()

    def test_outing_summary_on_migrated_postgresql(self):
        from test_outing_read_queries import check_outing_summary

        user_id = 9_901_727
        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            try:
                check_outing_summary(self, user_id)
            finally:
                self.connection.execute("DELETE FROM players WHERE user_id=?", (user_id,))
                self.connection.commit()

    def test_concurrent_outing_transactions_on_postgresql(self):
        from test_atomic_outing import check_concurrent_outing

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_concurrent_outing(self, 9_901_728)

    def test_concurrent_carat_writers_on_postgresql(self):
        from test_atomic_carats import check_carat_concurrency

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_carat_concurrency(self, 9_901_729)

    def test_concurrent_race_lifecycle_on_postgresql(self):
        from test_atomic_race_lifecycle import verify_race_lifecycle

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            verify_race_lifecycle(self, 9_901_733)

    def test_concurrent_inventory_and_exchange_on_postgresql(self):
        from test_atomic_inventory import check_inventory_concurrency

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_inventory_concurrency(self, 9_901_735)

    def test_concurrent_loadouts_on_postgresql(self):
        from test_atomic_loadouts import check_loadout_concurrency

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_loadout_concurrency(self, 9_901_737)

    def test_reward_identity_races_on_postgresql(self):
        from test_reward_identity_races import check_reward_identity_races

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_reward_identity_races(self, 9_901_739)

    def test_atomic_ura_settlement_on_postgresql(self):
        from test_atomic_ura_settlement import check_ura_settlement

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_ura_settlement(self, 9_901_742)

    def test_monthly_counters_on_postgresql(self):
        from test_atomic_monthly_counters import check_monthly_counters

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_monthly_counters(self, 9_901_747)

    def test_verification_applicant_claim_concurrency_on_postgresql(self):
        from test_club_verification_claims import check_claim_concurrency

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_claim_concurrency(self, 9_901_757)

    def test_stat_snapshot_on_postgresql(self):
        from test_stats_snapshot import check_snapshot

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_snapshot(self, 9_901_759)

    def test_atomic_pve_attempts_on_postgresql(self):
        from test_atomic_pve_attempts import check_pve_attempts

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_pve_attempts(self, 9_901_761)

    def test_account_recovery_on_postgresql(self):
        from test_account_recovery import check_account_recovery

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_account_recovery(self, 9_901_765)

    def test_automatic_scenario_reconciliation_on_postgresql(self):
        from test_automatic_scenario_links import check_automatic_reconciliation

        with mock.patch.object(database, "DATABASE_ENGINE", "postgresql"), \
             mock.patch.object(database, "DATABASE_URL", DATABASE_URL):
            check_automatic_reconciliation(self, 9_901_775)

    def test_full_migration_chain_applies(self):
        self.assertEqual(
            discover_postgresql_migrations()[-1].version,
            self.schema_version,
        )
        row = self.connection.execute(
            "SELECT COUNT(*) AS total FROM postgresql_schema_migrations"
        ).fetchone()
        self.assertEqual(self.schema_version, int(row["total"]))
        missing = self.connection.execute(
            """
            SELECT to_regclass('public.players') IS NULL AS players_missing,
                   to_regclass('public.ura_report_delivery_claims') IS NULL
                       AS claims_missing
            """
        ).fetchone()
        self.assertFalse(missing["players_missing"])
        self.assertFalse(missing["claims_missing"])

    def test_ura_report_content_accepts_rendered_text(self):
        club_id = self.connection.execute(
            """
            INSERT INTO clubs (
                circle_id, club_name, status, created_at, updated_at
            ) VALUES (?, ?, 'active', ?, ?)
            """,
            (
                "phase8-rendered-report-circle",
                "Rendered Report Test Club",
                "2026-08-12T00:00:00+00:00",
                "2026-08-12T00:00:00+00:00",
            ),
        ).lastrowid
        self.connection.execute(
            """
            INSERT INTO ura_seasons (
                club_id, month_key, status, started_at
            ) VALUES (?, ?, 'regular_season', ?)
            """,
            (club_id, "2026-08", "2026-08-01T00:00:00+00:00"),
        )
        rendered = "2026-08 URA League update — Day 7\nRK  W  L  PCT"
        self.connection.execute(
            """
            INSERT INTO ura_reports (
                club_id, report_key, month_key, report_type,
                content, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                club_id,
                "2026-08:day7",
                "2026-08",
                "weekly_update",
                rendered,
                "2026-08-12T00:00:00+00:00",
            ),
        )
        row = self.connection.execute(
            """
            SELECT content FROM ura_reports
            WHERE club_id = ? AND report_key = ?
            """,
            (club_id, "2026-08:day7"),
        ).fetchone()
        self.assertEqual(rendered, row["content"])

    def test_runtime_facade_generated_ids_rows_and_conflicts(self):
        club_id = self.connection.execute(
            """
            INSERT INTO clubs (
                circle_id, club_name, status, created_at, updated_at
            ) VALUES (?, ?, 'active', ?, ?)
            """,
            (
                "phase8-test-circle",
                "Phase 8 Test Club",
                "2026-08-11T00:00:00+00:00",
                "2026-08-11T00:00:00+00:00",
            ),
        ).lastrowid
        self.assertIsInstance(club_id, int)
        self.connection.execute(
            """
            INSERT INTO players (
                user_id, display_name, carats, created_at, updated_at,
                economy_started_at, last_seen_at
            ) VALUES (?, ?, 0, ?, ?, ?, ?)
            """,
            (
                9_900_001,
                "PostgreSQL Test Trainer",
                "2026-08-11T00:00:00+00:00",
                "2026-08-11T00:00:00+00:00",
                "2026-08-11T00:00:00+00:00",
                "2026-08-11T00:00:00+00:00",
            ),
        )
        row = self.connection.execute(
            "SELECT user_id, display_name FROM players WHERE user_id = ?",
            (9_900_001,),
        ).fetchone()
        self.assertEqual(9_900_001, row[0])
        self.assertEqual("PostgreSQL Test Trainer", row["display_name"])

        first = self.connection.execute(
            """
            INSERT OR IGNORE INTO game_metadata (key, value)
            VALUES ('phase8-adapter', 'first')
            """
        )
        second = self.connection.execute(
            """
            INSERT OR IGNORE INTO game_metadata (key, value)
            VALUES ('phase8-adapter', 'second')
            """
        )
        self.assertEqual(1, first.rowcount)
        self.assertEqual(0, second.rowcount)

        self.connection.execute(
            """
            INSERT OR REPLACE INTO raid_rotation (
                week_key, boss_id, created_at
            ) VALUES (?, ?, ?)
            """,
            ("phase8-week", "first", "2026-08-11T00:00:00+00:00"),
        )
        self.connection.execute(
            """
            INSERT OR REPLACE INTO raid_rotation (
                week_key, boss_id, created_at
            ) VALUES (?, ?, ?)
            """,
            ("phase8-week", "second", "2026-08-11T00:01:00+00:00"),
        )
        boss = self.connection.execute(
            "SELECT boss_id FROM raid_rotation WHERE week_key = ?",
            ("phase8-week",),
        ).fetchone()
        self.assertEqual("second", boss["boss_id"])

    def test_schema_column_contract_matches_sqlite(self):
        sqlite_connection = sqlite3.connect(":memory:")
        self.addCleanup(sqlite_connection.close)
        sqlite_connection.row_factory = sqlite3.Row
        sqlite_connection.execute("PRAGMA foreign_keys = ON")
        apply_schema_migrations(sqlite_connection)
        sqlite_tables = {
            row[0]
            for row in sqlite_connection.execute(
                """
                SELECT name FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                """
            ).fetchall()
            if row[0] != "schema_migrations"
        }
        postgres_tables = {
            row[0]
            for row in self.connection.execute(
                """
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                """
            ).fetchall()
            if row[0]
            not in {"postgresql_schema_migrations", "sqlite_postgresql_cutovers"}
        }
        self.assertEqual(sqlite_tables, postgres_tables)
        for table in sorted(sqlite_tables):
            sqlite_columns = [
                row[1]
                for row in sqlite_connection.execute(
                    f'PRAGMA table_info("{table}")'
                ).fetchall()
            ]
            postgres_columns = [
                row[0]
                for row in self.connection.execute(
                    """
                    SELECT column_name FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = ?
                    ORDER BY ordinal_position
                    """,
                    (table,),
                ).fetchall()
            ]
            self.assertEqual(
                set(),
                set(sqlite_columns) - set(postgres_columns),
                table,
            )
            self.assertEqual(
                set(postgres_columns) - set(sqlite_columns),
                TOLERATED_TARGET_COLUMNS.get(table, set()),
                table,
            )

    def test_sqlite_cutover_reconciles_before_commit(self):
        with tempfile.TemporaryDirectory() as temporary:
            source_path = Path(temporary) / "source.sqlite3"
            source = sqlite3.connect(source_path)
            source.row_factory = sqlite3.Row
            source.execute("PRAGMA foreign_keys = ON")
            apply_schema_migrations(source)
            source.execute(
                """
                INSERT INTO players (
                    user_id, display_name, carats, created_at, updated_at,
                    economy_started_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    9_900_002,
                    "Cutover Test Trainer",
                    1234,
                    "2026-08-11T00:00:00+00:00",
                    "2026-08-11T00:00:00+00:00",
                    "2026-08-11T00:00:00+00:00",
                    "2026-08-11T00:00:00+00:00",
                ),
            )
            source.commit()
            source.close()
            result = migrate_sqlite_to_postgresql(
                source_path,
                DATABASE_URL,
                expected_source_sha256=sha256_file(source_path),
            )
        self.assertEqual(1, result["critical_totals"]["players"])
        self.assertEqual(1234, result["critical_totals"]["player_balance_sum"])
        row = self.connection.execute(
            "SELECT display_name, carats FROM players WHERE user_id = ?",
            (9_900_002,),
        ).fetchone()
        self.assertEqual("Cutover Test Trainer", row["display_name"])
        self.assertEqual(1234, int(row["carats"]))


if __name__ == "__main__":
    unittest.main()
