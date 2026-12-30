import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path

from Game.backups import (
    BackupError,
    _require_matching_postgres_major,
    create_backup,
    generate_backup_key,
    load_backup_key,
    restore_sqlite_to_clean_path,
    verify_backup,
)


class Phase8BackupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = self.root / "source.sqlite3"
        self.backups = self.root / "backups"
        self.key = b"phase8-test-key-material-32-byte"[:32]
        connection = sqlite3.connect(self.database)
        try:
            connection.executescript(
                """
                PRAGMA foreign_keys = ON;
                CREATE TABLE schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL
                );
                INSERT INTO schema_migrations VALUES (17, 'test');
                CREATE TABLE players (
                    user_id INTEGER PRIMARY KEY,
                    display_name TEXT NOT NULL
                );
                INSERT INTO players VALUES (1, 'Private Trainer Name');
                """
            )
            connection.commit()
        finally:
            connection.close()

    def tearDown(self):
        self.temporary.cleanup()

    def _backup(self, created_at=None, **retention):
        return create_backup(
            engine="sqlite",
            source=self.database,
            backup_root=self.backups,
            master_key=self.key,
            created_at=created_at,
            **retention,
        )

    def test_backup_is_encrypted_authenticated_and_immediately_verified(self):
        result = self._backup()
        manifest = json.loads(result.daily_manifest.read_text())
        artifact = result.daily_manifest.parent / manifest["artifact_name"]

        self.assertNotIn(b"Private Trainer Name", artifact.read_bytes())
        verified = verify_backup(result.daily_manifest, master_key=self.key)
        self.assertEqual(verified["inspection"]["quick_check"], "ok")
        self.assertEqual(verified["inspection"]["schema_version"], 17)
        self.assertEqual(manifest["encryption"], "AES-256-GCM")

    def test_restore_targets_a_clean_path_and_preserves_database(self):
        result = self._backup()
        restored = self.root / "restore-drill.sqlite3"
        inspection = restore_sqlite_to_clean_path(
            result.daily_manifest,
            restored,
            master_key=self.key,
        )
        self.assertEqual(inspection["quick_check"], "ok")
        self.assertFalse(restored.with_name(restored.name + "-wal").exists())
        self.assertFalse(restored.with_name(restored.name + "-shm").exists())
        with closing(sqlite3.connect(restored)) as connection:
            self.assertEqual(
                connection.execute("SELECT display_name FROM players").fetchone()[0],
                "Private Trainer Name",
            )
        with self.assertRaises(BackupError):
            restore_sqlite_to_clean_path(
                result.daily_manifest,
                restored,
                master_key=self.key,
            )

    def test_ciphertext_corruption_is_detected(self):
        result = self._backup()
        manifest = json.loads(result.daily_manifest.read_text())
        artifact = result.daily_manifest.parent / manifest["artifact_name"]
        payload = bytearray(artifact.read_bytes())
        payload[len(payload) // 2] ^= 1
        artifact.write_bytes(payload)
        with self.assertRaises(BackupError):
            verify_backup(result.daily_manifest, master_key=self.key)

    def test_manifest_tampering_and_wrong_key_are_detected(self):
        result = self._backup()
        manifest = json.loads(result.daily_manifest.read_text())
        manifest["plaintext_bytes"] += 1
        result.daily_manifest.write_text(json.dumps(manifest))
        with self.assertRaises(BackupError):
            verify_backup(result.daily_manifest, master_key=self.key)
        with self.assertRaises(BackupError):
            verify_backup(result.monthly_manifest, master_key=b"z" * 32)

    def test_retention_keeps_requested_daily_and_monthly_recovery_points(self):
        dates = [
            datetime(2026, 1, 5, tzinfo=timezone.utc),
            datetime(2026, 2, 5, tzinfo=timezone.utc),
            datetime(2026, 3, 5, tzinfo=timezone.utc),
            datetime(2026, 4, 5, tzinfo=timezone.utc),
            datetime(2026, 4, 6, tzinfo=timezone.utc),
        ]
        for created_at in dates:
            self._backup(
                created_at=created_at,
                daily_retention=3,
                monthly_retention=2,
            )
        self.assertEqual(len(list((self.backups / "daily").glob("*.json"))), 3)
        self.assertEqual(len(list((self.backups / "monthly").glob("*.json"))), 2)
        monthly_names = sorted(
            path.name for path in (self.backups / "monthly").glob("*.json")
        )
        self.assertTrue(monthly_names[0].startswith("2026-03__"))
        self.assertTrue(monthly_names[1].startswith("2026-04__"))

    def test_generated_key_round_trips_through_loader(self):
        encoded = generate_backup_key()
        self.assertEqual(len(load_backup_key(encoded)), 32)
        with self.assertRaises(BackupError):
            load_backup_key("too-short")

    @patch("Game.backups._postgres_server_major", return_value=16)
    @patch("Game.backups._postgres_tool_major", return_value=18)
    def test_newer_postgres_client_is_rejected_for_older_server(
        self,
        _tool_major,
        _server_major,
    ):
        with self.assertRaisesRegex(
            BackupError,
            "major version 18 does not match PostgreSQL server major version 16",
        ):
            _require_matching_postgres_major("pg_dump", {})

    @patch("Game.backups._postgres_server_major", return_value=16)
    @patch("Game.backups._postgres_tool_major", return_value=16)
    def test_restore_tool_must_match_recorded_archive_major(
        self,
        _tool_major,
        _server_major,
    ):
        with self.assertRaisesRegex(BackupError, "backup archive major version 15"):
            _require_matching_postgres_major(
                "pg_restore",
                {},
                archive_major=15,
            )

    @patch("Game.backups._postgres_server_major", return_value=16)
    @patch("Game.backups._postgres_tool_major", return_value=16)
    def test_matching_postgres_toolchain_is_accepted(
        self,
        _tool_major,
        _server_major,
    ):
        self.assertEqual(
            (16, 16),
            _require_matching_postgres_major(
                "pg_restore",
                {},
                archive_major=16,
            ),
        )


if __name__ == "__main__":
    unittest.main()
