import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from Game.migrations import apply_schema_migrations
from Game.postgres_migrations import (
    discover_postgresql_migrations,
    migration_body,
    migration_execution_body,
)


ROOT = Path(__file__).resolve().parents[1]


class PostgreSQLMigrationTests(unittest.TestCase):
    def test_migrations_are_contiguous_and_checksummed(self):
        migrations = discover_postgresql_migrations()
        self.assertEqual(list(range(1, 23)), [item.version for item in migrations])
        self.assertEqual(64, len(migrations[0].checksum))

    def test_ura_report_content_is_corrected_to_rendered_text(self):
        migration = next(
            migration
            for migration in discover_postgresql_migrations()
            if migration.version == 14
        )
        self.assertIn("ALTER COLUMN content TYPE TEXT", migration.sql)
        self.assertIn("jsonb_typeof(content) = 'string'", migration.sql)

    def test_displayed_support_card_migration_is_present(self):
        migration = next(
            migration
            for migration in discover_postgresql_migrations()
            if migration.version == 15
        )
        self.assertIn("CREATE TABLE displayed_support_cards", migration.sql)
        self.assertIn("limit_break INTEGER", migration.sql)

    def test_two_held_item_slots_migration_is_present(self):
        migration = next(
            migration
            for migration in discover_postgresql_migrations()
            if migration.version == 16
        )
        self.assertIn("ADD COLUMN IF NOT EXISTS slot_number", migration.sql)
        self.assertIn("PRIMARY KEY (user_id, card_id, slot_number)", migration.sql)

    def test_historical_title_correction_migration_is_present(self):
        migration = next(
            migration
            for migration in discover_postgresql_migrations()
            if migration.version == 17
        )
        self.assertIn("A Ticket Past the Support Cast", migration.sql)
        self.assertIn("the_autumn_crown_for_japan", migration.sql)

    def test_game_command_channel_migration_is_present(self):
        migration = next(
            migration
            for migration in discover_postgresql_migrations()
            if migration.version == 18
        )
        self.assertIn("ADD COLUMN IF NOT EXISTS game_channel_id", migration.sql)
        self.assertIn("SET game_channel_id = bot_channel_id", migration.sql)

    def test_club_onboarding_state_migration_is_present(self):
        migration = next(
            migration
            for migration in discover_postgresql_migrations()
            if migration.version == 19
        )
        self.assertIn("CREATE TABLE club_onboarding_state", migration.sql)
        self.assertIn("membership_baselined_at", migration.sql)
        self.assertIn("historical_backfill_completed_at", migration.sql)

    def test_pending_historical_rewards_migration_is_present(self):
        migration = next(
            migration
            for migration in discover_postgresql_migrations()
            if migration.version == 20
        )
        self.assertIn("club_pending_historical_rewards", migration.sql)
        self.assertIn("viewer_id TEXT NOT NULL", migration.sql)

    def test_outer_transaction_wrapper_is_removed(self):
        self.assertEqual("SELECT 1;", migration_body("BEGIN;\nSELECT 1;\nCOMMIT;"))
        self.assertEqual("SELECT 1;", migration_body("SELECT 1;"))
        self.assertEqual(
            "-- migration purpose\n\nSELECT 1;",
            migration_body(
                "-- migration purpose\n\nBEGIN;\nSELECT 1;\nCOMMIT;"
            ),
        )

    def test_legacy_reward_report_timestamp_is_cast_at_execution(self):
        migration = next(
            migration
            for migration in discover_postgresql_migrations()
            if migration.version == 4
        )
        self.assertIn(
            "processed_at::timestamptz",
            migration_execution_body(migration),
        )
        self.assertNotIn(
            "processed_at::timestamptz",
            migration.sql,
        )

    def test_cutover_dependency_query_avoids_reserved_constraint_alias(self):
        source = (
            ROOT / "Game" / "postgresql_cutover.py"
        ).read_text(encoding="utf-8")
        self.assertIn("FROM pg_constraint AS constraint_row", source)
        self.assertNotIn("FROM pg_constraint AS constraint\n", source)

    def test_generated_baseline_is_current(self):
        import subprocess
        import sys

        subprocess.run(
            [sys.executable, "scripts/generate_postgresql_baseline.py", "--check"],
            cwd=ROOT,
            check=True,
        )

    def test_postgresql_chain_contains_every_sqlite_runtime_table(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        apply_schema_migrations(connection)
        sqlite_tables = {
            row[0]
            for row in connection.execute(
                """
                SELECT name FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                """
            )
            if row[0] != "schema_migrations"
        }
        postgres_tables = set()
        for migration in discover_postgresql_migrations():
            postgres_tables.update(
                re.findall(
                    r"CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+([a-z_][a-z0-9_]*)",
                    migration.sql,
                    flags=re.IGNORECASE,
                )
            )
        self.assertEqual(set(), sqlite_tables - postgres_tables)


if __name__ == "__main__":
    unittest.main()
