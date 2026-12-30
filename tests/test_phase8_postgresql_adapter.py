import unittest
from datetime import datetime, timezone
from pathlib import Path

from Game.postgres_database import HybridRow, translate_sql


ROOT = Path(__file__).resolve().parents[1]


class PostgreSQLAdapterTests(unittest.TestCase):
    def test_qmark_translation_preserves_literals_and_comments(self):
        sql = "SELECT '?' AS literal, value FROM sample WHERE id = ? -- ?\n"
        translated = translate_sql(sql)
        self.assertIn("SELECT '?'", translated)
        self.assertIn("id = %s", translated)
        self.assertTrue(translated.endswith("-- ?\n"))

    def test_insert_or_ignore_translation(self):
        translated = translate_sql(
            "INSERT OR IGNORE INTO game_metadata (key, value) VALUES (?, ?)"
        )
        self.assertIn("INSERT INTO game_metadata", translated)
        self.assertIn("VALUES (%s, %s) ON CONFLICT DO NOTHING", translated)

    def test_insert_or_replace_translation(self):
        translated = translate_sql(
            """
            INSERT OR REPLACE INTO raid_rotation (
                week_key, boss_id, created_at
            ) VALUES (?, ?, ?)
            """
        )
        self.assertIn("ON CONFLICT (week_key) DO UPDATE SET", translated)
        self.assertIn("boss_id = EXCLUDED.boss_id", translated)
        self.assertNotIn("week_key = EXCLUDED.week_key", translated)

    def test_scalar_max_and_nocase_translation(self):
        translated = translate_sql(
            "UPDATE x SET amount = MAX(0, amount - 1) "
            "WHERE name = ? COLLATE NOCASE"
        )
        self.assertIn("GREATEST(0, amount - 1)", translated)
        self.assertIn('COLLATE "C"', translated)

    def test_hybrid_row_supports_both_access_styles(self):
        row = HybridRow(
            ("identifier", "created_at", "payload"),
            (
                7,
                datetime(2026, 8, 11, tzinfo=timezone.utc),
                {"ok": True},
            ),
        )
        self.assertEqual(7, row[0])
        self.assertEqual(7, row["identifier"])
        self.assertEqual("2026-08-11T00:00:00+00:00", row["created_at"])
        self.assertEqual('{"ok": true}', row["payload"])
        self.assertEqual(7, dict(row)["identifier"])

    def test_counter_upserts_qualify_the_stored_postgresql_row(self):
        """PostgreSQL must never confuse a target counter with EXCLUDED."""
        expected = {
            "Game/attempt_reservations.py": (
                "daily_legend_progress.attempts_used + 1",
                "raid_attempts.attempts_used + 1",
            ),
            "Game/real_gacha.py": ("exchange_points.points + excluded.points",),
            "Game/raid_bosses.py": ("items.quantity + 1",),
            "Game/inventory.py": ("items.quantity + excluded.quantity", "support_inventory.copies_owned + 1"),
            "Game/ura_league.py": ("ura_uma_stats.appearances + 1",),
        }
        for filename, snippets in expected.items():
            source = (ROOT / filename).read_text(encoding="utf-8")
            for snippet in snippets:
                self.assertIn(snippet, source, filename)


if __name__ == "__main__":
    unittest.main()
