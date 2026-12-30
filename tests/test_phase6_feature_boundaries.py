import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from Game import database
from Game.challenges import (
    create_challenge,
    decline_challenge,
    get_pending_challenge_for_user,
)
from Game.club_admin import (
    claim_provider_archived_alert,
    complete_provider_archived_alert,
    suspend_provider_archived_club,
)
from Game.club_context import get_club_context_by_club_id
from Game.database import database_connection
from Game.ura_league import (
    claim_pending_reports,
    get_standings,
    grant_milestone,
    mark_report_posted,
    process_ura_calendar,
)


class Phase6FeatureBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.old_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(Path(self.temp_dir.name) / "game_data.db")
        database.initialize_database()
        database.initialize_extended_feature_tables()
        now = "2026-08-01T00:00:00+00:00"
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO clubs (
                    club_id, circle_id, club_name, status, created_at, updated_at
                ) VALUES (2, '2002', 'Second Club', 'active', ?, ?)
                """,
                (now, now),
            )
            for user_id, name in ((101, "One"), (102, "Two"), (201, "Three")):
                connection.execute(
                    """
                    INSERT INTO players (
                        user_id, display_name, carats, created_at, updated_at,
                        economy_started_at, last_seen_at
                    ) VALUES (?, ?, 100000, ?, ?, ?, ?)
                    """,
                    (user_id, name, now, now, now, now),
                )

    def tearDown(self):
        database.DATABASE_PATH = self.old_database_path
        self.temp_dir.cleanup()

    def test_challenge_origin_cannot_be_used_from_another_guild(self):
        challenge = create_challenge(
            101,
            102,
            30,
            club_id=1,
            guild_id="guild-one",
            installation_id=11,
        )
        self.assertIsNone(
            get_pending_challenge_for_user(
                102,
                club_id=2,
                guild_id="guild-two",
                installation_id=22,
            )
        )
        with self.assertRaisesRegex(ValueError, "different club server"):
            decline_challenge(
                102,
                club_id=2,
                guild_id="guild-two",
                installation_id=22,
            )
        row = decline_challenge(
            102,
            club_id=1,
            guild_id="guild-one",
            installation_id=11,
        )
        self.assertEqual(int(row["challenge_id"]), challenge["challenge_id"])

    def test_ura_reports_and_standings_are_isolated_by_club(self):
        now = "2026-08-01T00:00:00+00:00"
        with database_connection() as connection:
            for club_id, user_id, wins in ((1, 101, 8), (2, 201, 3)):
                connection.execute(
                    """
                    INSERT INTO ura_seasons (club_id, month_key, started_at)
                    VALUES (?, '2026-08', ?)
                    """,
                    (club_id, now),
                )
                connection.execute(
                    """
                    INSERT INTO ura_participants (
                        club_id, month_key, user_id, wins, losses, joined_at
                    ) VALUES (?, '2026-08', ?, ?, 1, ?)
                    """,
                    (club_id, user_id, wins, now),
                )
        self.assertEqual(get_standings("2026-08", club_id=1)[0]["user_id"], 101)
        self.assertEqual(get_standings("2026-08", club_id=2)[0]["user_id"], 201)

        with mock.patch(
            "Game.ura_league.effective_data_date",
            return_value=date(2026, 8, 8),
        ):
            process_ura_calendar(True, club_id=1)
            process_ura_calendar(True, club_id=2)
        club_one = claim_pending_reports("one", club_id=1)
        club_two = claim_pending_reports("two", club_id=2)
        self.assertTrue(club_one)
        self.assertTrue(club_two)
        self.assertTrue(all(int(row["club_id"]) == 1 for row in club_one))
        self.assertTrue(all(int(row["club_id"]) == 2 for row in club_two))
        mark_report_posted(
            club_one[0]["report_key"],
            "one",
            club_id=1,
        )
        with database_connection() as connection:
            other = connection.execute(
                """
                SELECT posted_at FROM ura_reports
                WHERE club_id = 2 AND report_key = ?
                """,
                (club_one[0]["report_key"],),
            ).fetchone()
        self.assertIsNone(other["posted_at"])

    def test_period_reward_cannot_be_reclaimed_after_club_transfer(self):
        before = 100_000
        with database_connection() as connection:
            for club_id in (1, 2):
                connection.execute(
                    """
                    INSERT INTO ura_seasons (club_id, month_key, started_at)
                    VALUES (?, '2026-08', '2026-08-01T00:00:00+00:00')
                    """,
                    (club_id,),
                )
        self.assertTrue(
            grant_milestone("2026-08", 101, "qualifier", club_id=1)
        )
        self.assertFalse(
            grant_milestone("2026-08", 101, "qualifier", club_id=2)
        )
        with database_connection() as connection:
            player = connection.execute(
                "SELECT carats FROM players WHERE user_id = 101"
            ).fetchone()
            rewards = connection.execute(
                """
                SELECT club_id FROM ura_rewards
                WHERE month_key = '2026-08' AND user_id = 101
                  AND reward_key = 'qualifier'
                """
            ).fetchall()
        self.assertEqual(int(player["carats"]), before + 1_000)
        self.assertEqual([int(row["club_id"]) for row in rewards], [1])

    def test_provider_archived_club_is_suspended_without_data_loss(self):
        now = "2026-08-01T00:00:00+00:00"
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, status, created_at, updated_at
                ) VALUES (2, 'guild-two', 'active', ?, ?)
                """,
                (now, now),
            )
            connection.execute(
                """
                INSERT INTO club_memberships (
                    club_id, viewer_id, trainer_name, joined_at,
                    last_synced_at
                ) VALUES (2, 'viewer-201', 'Three', ?, ?)
                """,
                (now, now),
            )
        self.assertTrue(suspend_provider_archived_club(2, detected_at=now))
        self.assertFalse(suspend_provider_archived_club(2, detected_at=now))
        with database_connection() as connection:
            club = connection.execute(
                "SELECT status, suspended_at FROM clubs WHERE club_id = 2"
            ).fetchone()
            installation = connection.execute(
                """
                SELECT status FROM guild_installations WHERE club_id = 2
                """
            ).fetchone()
            membership = connection.execute(
                """
                SELECT trainer_name FROM club_memberships
                WHERE club_id = 2 AND viewer_id = 'viewer-201'
                """
            ).fetchone()
            audits = connection.execute(
                """
                SELECT COUNT(*) AS total FROM club_audit_log
                WHERE club_id = 2
                  AND event_type = 'provider_archived_club_suspended'
                """
            ).fetchone()
        self.assertEqual(club["status"], "suspended")
        self.assertEqual(club["suspended_at"], now)
        self.assertEqual(installation["status"], "suspended")
        self.assertEqual(membership["trainer_name"], "Three")
        self.assertEqual(int(audits["total"]), 1)

    def test_provider_archive_alert_is_once_only_after_success(self):
        now = "2026-08-01T00:00:00+00:00"
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, status, created_at, updated_at
                ) VALUES (2, 'guild-two', 'active', ?, ?)
                """,
                (now, now),
            )
        self.assertTrue(suspend_provider_archived_club(2, detected_at=now))
        context = get_club_context_by_club_id(2)
        self.assertTrue(
            claim_provider_archived_alert(
                context,
                "owner-two",
                "first-claim",
                now=now,
            )
        )
        self.assertFalse(
            claim_provider_archived_alert(
                context,
                "owner-two",
                "overlapping-claim",
                now=now,
            )
        )
        self.assertTrue(
            complete_provider_archived_alert(
                context,
                "owner-two",
                "first-claim",
                sent=True,
                now=now,
            )
        )
        self.assertFalse(
            claim_provider_archived_alert(
                context,
                "owner-two",
                "after-success",
                now=now,
            )
        )

    def test_failed_provider_archive_alert_can_be_retried(self):
        now = "2026-08-01T00:00:00+00:00"
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO guild_installations (
                    club_id, guild_id, status, created_at, updated_at
                ) VALUES (2, 'guild-two', 'active', ?, ?)
                """,
                (now, now),
            )
        self.assertTrue(suspend_provider_archived_club(2, detected_at=now))
        context = get_club_context_by_club_id(2)
        self.assertTrue(
            claim_provider_archived_alert(
                context,
                "owner-two",
                "failed-claim",
                now=now,
            )
        )
        self.assertTrue(
            complete_provider_archived_alert(
                context,
                "owner-two",
                "failed-claim",
                sent=False,
                error="Discord unavailable",
                now=now,
            )
        )
        self.assertTrue(
            claim_provider_archived_alert(
                context,
                "owner-two",
                "retry-claim",
                now=now,
            )
        )


if __name__ == "__main__":
    unittest.main()
