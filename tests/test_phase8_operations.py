import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Game.observability import JsonLogFormatter, redact_text
from Game.operations import HealthServer, RuntimeHealth
from scripts.build_release_manifest import build_manifest


class Phase8OperationsTests(unittest.TestCase):
    def test_runtime_health_requires_database_and_discord(self):
        health = RuntimeHealth()
        self.assertEqual(health.snapshot()["status"], "not_ready")
        health.mark_database_ready(17)
        self.assertEqual(health.snapshot()["status"], "not_ready")
        health.mark_discord_ready()
        self.assertEqual(health.snapshot()["status"], "ready")
        health.mark_discord_unavailable()
        self.assertEqual(health.snapshot()["status"], "not_ready")

    def test_job_metrics_contain_no_player_or_club_data(self):
        health = RuntimeHealth()
        health.record_job("auto_sync", True)
        health.record_job("auto_sync", False)
        metrics = health.prometheus_metrics()
        self.assertIn('job="auto_sync",result="success"} 1', metrics)
        self.assertIn('job="auto_sync",result="failure"} 1', metrics)
        self.assertNotIn("user_id", metrics)
        self.assertNotIn("circle_id", metrics)

    def test_health_server_is_disabled_without_a_port(self):
        with mock.patch.dict(
            os.environ,
            {"UMACLUB_HEALTH_PORT": "0", "PORT": "0"},
            clear=False,
        ):
            self.assertFalse(HealthServer().enabled)
        with mock.patch.dict(
            os.environ,
            {"UMACLUB_HEALTH_PORT": "8080"},
            clear=False,
        ):
            self.assertTrue(HealthServer().enabled)

    def test_json_logs_redact_known_secret_shapes_and_fields(self):
        token = "A" * 24 + "." + "B" * 6 + "." + "C" * 30
        record = logging.LogRecord(
            "test",
            logging.ERROR,
            __file__,
            1,
            "failed with "
            + token
            + " at postgresql://"
            + "user:password@db/uma",
            (),
            None,
        )
        record.event = "test_failure"
        record.operation_fields = {
            "api_key": "should-not-appear",
            "safe_count": 3,
        }
        payload = json.loads(JsonLogFormatter().format(record))
        serialized = json.dumps(payload)
        self.assertNotIn(token, serialized)
        self.assertNotIn("password", serialized)
        self.assertNotIn("should-not-appear", serialized)
        self.assertEqual(payload["api_key"], "[REDACTED]")
        self.assertEqual(payload["safe_count"], 3)

    def test_environment_secret_value_is_redacted_from_text(self):
        with mock.patch.dict(
            os.environ,
            {
                "UMA_MOE_API_KEY": "private-test-key-value",
                "UMACLUB_BACKUP_KEY": "private-backup-key-value",
                "RESTORE_DATABASE_URL": (
                    "postgresql://" + "restore:private-password@localhost/drill"
                ),
            },
            clear=False,
        ):
            redacted = redact_text(
                "error private-test-key-value private-backup-key-value "
                "postgresql://" + "restore:private-password@localhost/drill"
            )
            self.assertNotIn("private-test-key-value", redacted)
            self.assertNotIn("private-backup-key-value", redacted)
            self.assertNotIn("private-password", redacted)

    def test_container_uses_non_root_user_and_persistent_database(self):
        root = Path(__file__).resolve().parents[1]
        dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("USER umaclubbot", dockerfile)
        self.assertIn("UMACLUB_DATABASE_PATH=/data/game_data.db", dockerfile)
        self.assertIn("UMACLUB_GACHA_DATA_DIR=/data/gacha-data", dockerfile)
        self.assertIn('VOLUME ["/data", "/backups"]', dockerfile)
        self.assertIn("HEALTHCHECK", dockerfile)
        self.assertIn("postgresql-client-16", dockerfile)
        self.assertIn("bookworm-pgdg", dockerfile)
        self.assertNotIn("DISCORD_BOT_TOKEN=", dockerfile)
        self.assertNotIn("UMA_MOE_API_KEY=", dockerfile)

    def test_render_release_falls_back_to_the_deployed_commit(self):
        health = RuntimeHealth()
        with mock.patch.dict(
            os.environ,
            {
                "UMACLUB_RELEASE": "",
                "RENDER_GIT_COMMIT": "a" * 40,
            },
            clear=False,
        ):
            self.assertEqual(health.snapshot()["release"], "a" * 40)

    def test_database_path_can_be_mounted_outside_source_tree(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "Game" / "database.py").read_text(encoding="utf-8")
        self.assertIn('os.environ.get("UMACLUB_DATABASE_PATH")', source)
        self.assertIn('UMACLUB_DATABASE_ENGINE", "sqlite"', source)
        self.assertIn('{"sqlite", "postgresql"}', source)
        self.assertIn('if DATABASE_ENGINE == "postgresql"', source)
        self.assertIn("DATABASE_URL is required", source)

    def test_release_manifest_pins_code_dependencies_and_migrations(self):
        manifest = build_manifest(allow_dirty=True)
        self.assertEqual(len(manifest["git_commit"]), 40)
        self.assertEqual(len(manifest["requirements_lock_sha256"]), 64)
        self.assertEqual(len(manifest["dockerfile_sha256"]), 64)
        self.assertEqual(len(manifest["render_blueprint_sha256"]), 64)
        self.assertTrue(manifest["postgresql_migrations"])
        self.assertTrue(
            all(len(item["sha256"]) == 64 for item in manifest["postgresql_migrations"])
        )

    def test_secret_scan_includes_untracked_committable_files(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "scan_tracked_secrets.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('"--cached"', source)
        self.assertIn('"--others"', source)
        self.assertIn('"--exclude-standard"', source)


if __name__ == "__main__":
    unittest.main()
