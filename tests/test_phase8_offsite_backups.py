import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from Game.backups import create_backup
from Game.offsite_backups import (
    OffsiteBackupError,
    _retention_removals,
    check_backup_freshness,
    fetch_latest_backup,
    replicate_backup,
)


class FakeRclone:
    def __init__(self):
        self.objects = {}

    @staticmethod
    def _key(value):
        return value.split(":", 1)[1]

    def __call__(self, arguments, **_kwargs):
        operation = arguments[0]
        if operation == "copyto":
            source, destination = arguments[1:3]
            if source.startswith("umaclubr2:"):
                Path(destination).write_bytes(self.objects[self._key(source)])
            else:
                self.objects[self._key(destination)] = Path(source).read_bytes()
            return SimpleNamespace(stdout="", stderr="")
        if operation == "cat":
            return SimpleNamespace(
                stdout=self.objects[self._key(arguments[1])].decode("utf-8"),
                stderr="",
            )
        if operation == "lsjson":
            prefix = self._key(arguments[1]).rstrip("/") + "/"
            entries = []
            for key in sorted(self.objects):
                if key.startswith(prefix):
                    relative = key[len(prefix):]
                    if "/" not in relative:
                        entries.append({"Name": relative, "IsDir": False})
            return SimpleNamespace(stdout=json.dumps(entries), stderr="")
        if operation == "deletefile":
            self.objects.pop(self._key(arguments[1]))
            return SimpleNamespace(stdout="", stderr="")
        raise AssertionError(f"Unexpected rclone operation: {arguments}")


class Phase8OffsiteBackupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = self.root / "source.sqlite3"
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
        self.key = b"phase8-test-key-material-32-byte"[:32]
        self.environment = {
            "UMACLUB_R2_ACCESS_KEY_ID": "access-key-id",
            "UMACLUB_R2_SECRET_ACCESS_KEY": "secret-access-key",
            "UMACLUB_R2_ENDPOINT": "https://account.r2.cloudflarestorage.com",
            "UMACLUB_R2_BUCKET": "umaclubbot-backups",
            "UMACLUB_R2_PREFIX": "umaclubbot/test",
            "UMACLUB_BACKUP_DAILY_RETENTION": "30",
            "UMACLUB_BACKUP_MONTHLY_RETENTION": "12",
            "UMACLUB_RELEASE": "test-release",
        }
        self.fake = FakeRclone()

    def tearDown(self):
        self.temporary.cleanup()

    def _backup(self):
        return create_backup(
            engine="sqlite",
            source=self.database,
            backup_root=self.root / "backups",
            master_key=self.key,
            created_at=datetime(2026, 8, 11, 17, 30, tzinfo=timezone.utc),
        )

    def test_backup_is_verified_after_upload_and_can_be_fetched(self):
        with mock.patch("Game.offsite_backups._run_rclone", self.fake):
            replicated = replicate_backup(
                self._backup(),
                master_key=self.key,
                environment=self.environment,
            )
            marker = json.loads(
                self.fake.objects[
                    "umaclubbot-backups/umaclubbot/test/status/latest.json"
                ]
            )
            self.assertEqual(marker["backup_id"], replicated.backup_id)
            self.assertEqual(marker["release"], "test-release")
            self.assertNotIn(
                b"Private Trainer Name",
                b"".join(self.fake.objects.values()),
            )

            destination = self.root / "fetched"
            manifest = fetch_latest_backup(
                destination,
                master_key=self.key,
                environment=self.environment,
            )
            self.assertTrue(manifest.is_file())
            self.assertTrue(manifest.with_suffix(".enc").is_file())

    def test_freshness_fails_only_after_the_configured_age(self):
        with mock.patch("Game.offsite_backups._run_rclone", self.fake):
            replicate_backup(
                self._backup(),
                master_key=self.key,
                environment=self.environment,
            )
            fresh = check_backup_freshness(
                max_age_hours=26,
                now=datetime(2026, 8, 12, 17, 29, tzinfo=timezone.utc),
                environment=self.environment,
            )
            self.assertLess(fresh["age_hours"], 26)
            with self.assertRaises(OffsiteBackupError):
                check_backup_freshness(
                    max_age_hours=26,
                    now=datetime(2026, 8, 12, 20, 0, tzinfo=timezone.utc),
                    environment=self.environment,
                )

    def test_retention_keeps_latest_point_per_group(self):
        names = {
            "20260801T010000.000000Z.json",
            "20260801T020000.000000Z.json",
            "20260802T010000.000000Z.json",
            "20260803T010000.000000Z.json",
        }
        removed = _retention_removals(
            names,
            retention_class="daily",
            keep=2,
        )
        self.assertEqual(
            set(removed),
            {
                "20260801T010000.000000Z.json",
                "20260801T020000.000000Z.json",
            },
        )

    def test_missing_or_unsafe_storage_configuration_is_rejected(self):
        with self.assertRaises(OffsiteBackupError):
            with mock.patch("Game.offsite_backups._run_rclone", self.fake):
                replicate_backup(
                    self._backup(),
                    master_key=self.key,
                    environment={},
                )
        unsafe = dict(self.environment)
        unsafe["UMACLUB_R2_PREFIX"] = "../production"
        with self.assertRaises(OffsiteBackupError):
            with mock.patch("Game.offsite_backups._run_rclone", self.fake):
                replicate_backup(
                    self._backup(),
                    master_key=self.key,
                    environment=unsafe,
                )

    def test_fetch_refuses_to_overwrite_an_existing_path(self):
        destination = self.root / "existing"
        destination.mkdir()
        with self.assertRaises(OffsiteBackupError):
            fetch_latest_backup(
                destination,
                master_key=self.key,
                environment=self.environment,
            )


class Phase8HostingDefinitionTests(unittest.TestCase):
    def test_render_blueprint_has_the_required_safety_controls(self):
        root = Path(__file__).resolve().parents[1]
        blueprint = (root / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("healthCheckPath: /health/ready", blueprint)
        self.assertIn("autoDeployTrigger: checksPass", blueprint)
        self.assertIn("mountPath: /runtime", blueprint)
        self.assertIn("numInstances: 1", blueprint)
        self.assertIn("schedule: \"30 17 * * *\"", blueprint)
        self.assertIn("schedule: \"15 * * * *\"", blueprint)
        self.assertIn("UMACLUB_BACKUP_MAX_AGE_HOURS", blueprint)
        self.assertIn("property: connectionString", blueprint)
        self.assertGreaterEqual(blueprint.count("sync: false"), 11)
        self.assertNotIn("DISCORD_BOT_TOKEN=", blueprint)
        self.assertNotIn("UMA_MOE_API_KEY=", blueprint)


if __name__ == "__main__":
    unittest.main()
