"""Regression coverage for database failures during resource acquisition."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from Game import backups, database, phase7_migration, postgresql_cutover


class ConnectionCleanupTests(unittest.TestCase):
    def test_sqlite_pragma_failure_closes_connection(self):
        with tempfile.TemporaryDirectory() as root:
            connection = Mock()
            connection.execute.side_effect = sqlite3.OperationalError("test PRAGMA failure")
            with (
                patch.object(database, "DATABASE_ENGINE", "sqlite"),
                patch.object(database, "DATABASE_PATH", str(Path(root) / "db.sqlite3")),
                patch.object(database.sqlite3, "connect", return_value=connection),
                self.assertRaisesRegex(sqlite3.OperationalError, "test PRAGMA failure"),
            ):
                database.connect_database()
            connection.close.assert_called_once_with()

    def test_failed_snapshot_target_acquisition_closes_source(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "source.sqlite3"
            path.touch()
            for snapshot in (backups._sqlite_snapshot, phase7_migration._online_database_backup):
                with self.subTest(snapshot=snapshot.__name__):
                    source_connection = Mock()
                    with (
                        patch.object(sqlite3, "connect", side_effect=[
                            source_connection, sqlite3.OperationalError("test target failure")
                        ]),
                        self.assertRaisesRegex(sqlite3.OperationalError, "test target failure"),
                    ):
                        snapshot(path, Path(root) / "target.sqlite3")
                    source_connection.close.assert_called_once_with()

    def test_cutover_source_pragma_failure_closes_connection(self):
        connection = Mock()
        connection.execute.side_effect = sqlite3.OperationalError("test read-only failure")
        with (
            patch.object(sqlite3, "connect", return_value=connection),
            self.assertRaisesRegex(sqlite3.OperationalError, "test read-only failure"),
        ):
            postgresql_cutover._source_connection("unused.sqlite3")
        connection.close.assert_called_once_with()

    def test_validating_cutover_source_closes_connection(self):
        connection = Mock()
        integrity, foreign_keys, version = Mock(), Mock(), Mock()
        integrity.fetchone.return_value = ("ok",)
        foreign_keys.fetchall.return_value = []
        version.fetchone.return_value = (23,)
        connection.execute.side_effect = [integrity, foreign_keys, version]
        with patch.object(postgresql_cutover, "_source_connection", return_value=connection):
            self.assertEqual(postgresql_cutover.validate_sqlite_source("unused.sqlite3"), 23)
        connection.close.assert_called_once_with()

    def test_cutover_failed_target_connection_closes_source(self):
        source_connection = Mock()
        with (
            patch.object(postgresql_cutover, "_require_self_contained_source"),
            patch.object(postgresql_cutover, "sha256_file", return_value="test-hash"),
            patch.object(postgresql_cutover, "validate_sqlite_source", return_value=23),
            patch.object(postgresql_cutover, "apply_postgresql_migrations", return_value=23),
            patch.object(postgresql_cutover, "_source_connection", return_value=source_connection),
            patch("psycopg.connect", side_effect=RuntimeError("test target failure")),
            self.assertRaisesRegex(RuntimeError, "test target failure"),
        ):
            postgresql_cutover.migrate_sqlite_to_postgresql(
                "unused.sqlite3", "test-dsn", expected_source_sha256="test-hash"
            )
        source_connection.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
