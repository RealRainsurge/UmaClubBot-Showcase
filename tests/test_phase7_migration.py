import json
import os
import sqlite3
import stat
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from Game import database
from Game.legacy_club_import import import_legacy_state
from Game.phase7_migration import (
    PHASE7_BINDING,
    PHASE7_MIGRATION_KEY,
    PROTECTED_EXCLUSIONS,
    apply_snapshot_to_source,
    create_snapshot,
    database_inventory,
    rehearse_snapshot,
    seal_snapshot,
    verify_snapshot,
)


class Phase7MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name) / "live"
        self.backups = Path(self.temp_dir.name) / "backups"
        self.root.mkdir()
        self.previous_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(self.root / "game_data.db")
        database.initialize_database()
        self._seed_example_club()
        (self.root / "members.json").write_text(
            json.dumps({"viewer": {"name": "Trainer", "status": "veteran"}}),
            encoding="utf-8",
        )
        import_legacy_state(self.root, 1, dry_run=False)

    def tearDown(self):
        database.DATABASE_PATH = self.previous_database_path
        self.temp_dir.cleanup()

    def _seed_example_club(self):
        now = "2026-08-11T00:00:00+00:00"
        with database.database_connection() as connection:
            connection.execute(
                """
                UPDATE clubs
                SET circle_id = ?, club_name = ?, leader_viewer_id = ?,
                    status = 'active', verified_at = ?, updated_at = ?
                WHERE club_id = 1
                """,
                (
                    PHASE7_BINDING["circle_id"],
                    PHASE7_BINDING["club_name"],
                    PHASE7_BINDING["leader_viewer_id"],
                    now,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, verified_owner_discord_id,
                    officer_role_id, member_role_id, bot_channel_id,
                    weekly_channel_id, monthly_channel_id,
                    member_status_channel_id, ura_league_channel_id,
                    status, created_at, updated_at, verified_at
                ) VALUES (1, ?, ?, ?, NULL, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
                """,
                (
                    PHASE7_BINDING["guild_id"],
                    PHASE7_BINDING["verified_owner_discord_id"],
                    PHASE7_BINDING["officer_role_id"],
                    PHASE7_BINDING["bot_channel_id"],
                    PHASE7_BINDING["weekly_channel_id"],
                    PHASE7_BINDING["monthly_channel_id"],
                    PHASE7_BINDING["member_status_channel_id"],
                    PHASE7_BINDING["ura_league_channel_id"],
                    now,
                    now,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO players (
                    user_id, display_name, carats, created_at, updated_at,
                    economy_started_at, last_seen_at
                ) VALUES (10, 'Player', 1234, ?, ?, ?, ?)
                """,
                (now, now, now, now),
            )
            connection.execute(
                """
                INSERT INTO carat_transactions (
                    user_id, amount, balance_before, balance_after, reason,
                    reference_type, reference_id, created_at
                ) VALUES (10, 1234, 0, 1234, 'Seed', 'test', 'seed', ?)
                """,
                (now,),
            )

    def _snapshot(self, name="snapshot"):
        return create_snapshot(
            self.root,
            self.backups,
            snapshot_name=name,
        )

    def test_rehearsal_preserves_source_and_is_idempotent(self):
        before = database_inventory(self.root / "game_data.db")
        backup = self._snapshot()
        result = rehearse_snapshot(backup)
        after = database_inventory(self.root / "game_data.db")
        self.assertEqual(before, after)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["repeat_status"], "already_applied")
        self.assertTrue(result["member_role_corrected"])
        self.assertEqual(result["totals"]["player_balance_sum"], 1234)

    def test_apply_changes_only_receipt_audit_and_member_role(self):
        backup = self._snapshot()
        rehearse_snapshot(backup)
        before = database_inventory(
            self.root / "game_data.db",
            excluded_tables=PROTECTED_EXCLUSIONS,
        )
        result = apply_snapshot_to_source(self.root, backup)
        after = database_inventory(
            self.root / "game_data.db",
            excluded_tables=PROTECTED_EXCLUSIONS,
        )
        self.assertEqual(before, after)
        self.assertEqual(result["status"], "applied")
        with closing(sqlite3.connect(self.root / "game_data.db")) as connection:
            role = connection.execute(
                "SELECT member_role_id FROM guild_installations WHERE club_id = 1"
            ).fetchone()[0]
            receipts = connection.execute(
                "SELECT COUNT(*) FROM club_snapshot_migrations "
                "WHERE migration_key = ?",
                (PHASE7_MIGRATION_KEY,),
            ).fetchone()[0]
        self.assertEqual(role, PHASE7_BINDING["member_role_id"])
        self.assertEqual(receipts, 1)

    def test_checksum_verification_detects_tampering(self):
        backup = self._snapshot()
        copied = backup / "snapshot" / "members.json"
        copied.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            verify_snapshot(backup)

    def test_apply_refuses_when_live_database_changed_after_backup(self):
        backup = self._snapshot()
        with database.database_connection() as connection:
            connection.execute(
                "UPDATE players SET carats = carats + 1 WHERE user_id = 10"
            )
        with self.assertRaisesRegex(RuntimeError, "database changed"):
            apply_snapshot_to_source(self.root, backup)

    def test_apply_refuses_when_live_json_changed_after_backup(self):
        backup = self._snapshot()
        (self.root / "members.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "Live JSON changed"):
            apply_snapshot_to_source(self.root, backup)

    def test_sealed_snapshot_is_read_only(self):
        backup = self._snapshot()
        rehearse_snapshot(backup)
        seal_snapshot(backup)
        database_mode = os.stat(backup / "snapshot" / "game_data.db").st_mode
        if os.name == "posix":
            self.assertEqual(os.stat(backup).st_mode & 0o777, 0o500)
            self.assertEqual(database_mode & 0o777, 0o400)
        else:
            # Windows chmod supports the file read-only attribute, not POSIX
            # owner/group permissions or directory access control.
            self.assertFalse(database_mode & stat.S_IWRITE)
