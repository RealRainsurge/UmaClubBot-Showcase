import asyncio
import tempfile
import threading
from unittest import mock
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from Game import database
from Game.club_context import (
    PermissionLevel,
    get_club_context,
    permission_level,
    require_active_club_context,
)
from Game.club_verification import (
    BUSY_MESSAGE,
    RATE_LIMIT_MESSAGE,
    ClubVerificationError,
    ClubVerificationService,
    claim_pending_ownership_review_notifications,
    complete_ownership_review_notification,
    create_pending_application,
    decide_flagged_application,
    detect_leader_change,
    get_verification_application,
    parse_verification_comment,
    set_flagged_dm_status,
)
from Game.migrations import apply_schema_migrations
from Game.uma_moe_client import ProviderResponse


NOW = datetime(2026, 8, 11, 12, 0, tzinfo=timezone.utc)


class FakeProvider:
    def __init__(self, comment, leaders=("leader-1", "leader-1")):
        self.comment = comment
        self.leaders = list(leaders)
        self.circle_calls = 0
        self.profile_calls = []
        self.started = None
        self.release = None

    async def fetch_circle(self, circle_id, year, month):
        self.circle_calls += 1
        if self.started is not None:
            self.started.set()
            await self.release.wait()
        index = min(self.circle_calls - 1, len(self.leaders) - 1)
        return ProviderResponse(
            payload={
                "circle": {
                    "circle_id": int(circle_id),
                    "name": "Verified Club",
                    "leader_viewer_id": self.leaders[index],
                },
                "members": [],
            },
            status=200,
            fetched_at=NOW,
            attempts=1,
        )

    async def fetch_profile(self, viewer_id):
        self.profile_calls.append(str(viewer_id))
        return ProviderResponse(
            payload={"trainer": {"comment": self.comment}},
            status=200,
            fetched_at=NOW,
            attempts=1,
        )


class ClubVerificationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "verification.db"
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(self.database_path)
        with database.database_connection() as connection:
            apply_schema_migrations(connection)

    def tearDown(self):
        database.DATABASE_PATH = self.original_database_path
        self.temp_dir.cleanup()

    async def test_cancelled_claim_worker_releases_token(self):
        from Game import club_verification as verification
        started = threading.Event()
        release = threading.Event()
        actual = verification._acquire_claim
        application = self.application()

        def acquire(*args):
            started.set()
            if not release.wait(5):
                raise TimeoutError("test did not release worker")
            return actual(*args)

        with mock.patch.object(verification, "_acquire_claim", side_effect=acquire):
            task = asyncio.create_task(verification._acquire_claim_async(application["application_id"], NOW))
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            task.cancel()
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        with database.database_connection() as conn:
            self.assertIsNone(conn.execute(
                "SELECT 1 FROM club_verification_claims WHERE application_id=?",
                (application["application_id"],)
            ).fetchone())

    async def test_concurrent_terminal_approvals_choose_one_owner(self):
        from Game import club_verification as verification
        from test_atomic_carats import _concurrently
        self.application()

        def approve(index):
            applicant = str(900000 + index)
            try:
                verification._approve_application("123456", applicant, "leader-1", "Club", now=NOW)
                return applicant
            except ClubVerificationError:
                return None

        results = await asyncio.to_thread(_concurrently, approve, 4)
        winners = [item for item in results if item is not None]
        self.assertEqual(len(winners), 1)
        context = get_club_context("900001")
        self.assertEqual(str(context.verified_owner_discord_id), winners[0])

    async def test_expired_automatic_claim_cannot_approve(self):
        self.application()
        times=iter((NOW,NOW+timedelta(minutes=6)))
        service=ClubVerificationService(FakeProvider("UmaClubBot. Discord: 700001"),now=lambda:next(times))
        with self.assertRaises(ClubVerificationError) as error:
            await service.verify("123456","700001","fixture",guild_available=True)
        self.assertEqual(error.exception.code,"stale")
        self.assertEqual(get_verification_application("123456")["status"],"pending")

    async def test_flagged_attempt_and_state_roll_back_together(self):
        from Game import club_verification as verification
        self.application()
        service=ClubVerificationService(FakeProvider("UmaClubBot. Discord: FLAGGED"),now=lambda:NOW)
        with mock.patch.object(verification,"_record_attempt",side_effect=RuntimeError("injected audit failure")):
            with self.assertRaisesRegex(RuntimeError,"audit failure"):
                await service.verify("123456","700001","fixture",guild_available=True)
        self.assertEqual(get_verification_application("123456")["status"],"pending")
        retry=await service.verify("123456","700001","fixture",guild_available=True)
        self.assertEqual(retry.outcome,"flagged")
        with database.database_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM club_verification_attempts WHERE outcome='flagged'").fetchone()[0],1)

    def application(self, circle="123456", guild="900001"):
        return create_pending_application(circle, guild, "700001")

    def test_comment_formats_accept_game_safe_and_legacy_forms(self):
        self.assertEqual(
            parse_verification_comment("UmaClubBot. Discord: 700001"),
            ("discord_id", "700001"),
        )
        self.assertEqual(
            parse_verification_comment('UmaClubBot. Discord: "rainsurge"'),
            ("discord_username", "rainsurge"),
        )
        self.assertEqual(
            parse_verification_comment("UmaClubBot. Discord: FLAGGED"),
            ("flagged", None),
        )
        self.assertEqual(
            parse_verification_comment("UmaClubBot． Discord： 700001"),
            ("discord_id", "700001"),
        )
        self.assertEqual(
            parse_verification_comment("UmaClubBot． Discord： ”rainsurge”"),
            ("discord_username", "rainsurge"),
        )
        self.assertEqual(
            parse_verification_comment("UmaClubBot． Discord： FLAGGED"),
            ("flagged", None),
        )
        for invalid in (
            " UmaClubBot. Discord: 700001",
            "UmaClubBot. Discord: 700001 ",
            "UmaClubBot Discord: 700001",
            "UmaClubBot. Discord： 700001",
            "UmaClubBot． Discord: 700001",
            "UmaClubBot． Discord： “rainsurge”",
            'UmaClubBot. Discord: "Rainsurge"\n',
            "UmaClubBot. Discord: flagged",
        ):
            with self.subTest(invalid=invalid):
                self.assertEqual(parse_verification_comment(invalid), (None, None))

    def test_application_uniqueness_is_fail_closed(self):
        first = self.application()
        same = self.application()
        self.assertEqual(first["application_id"], same["application_id"])
        with self.assertRaises(ClubVerificationError):
            create_pending_application("123456", "900002", "700001")
        with self.assertRaises(ClubVerificationError):
            create_pending_application("654321", "900001", "700001")

    async def test_exact_discord_id_approves_only_submitter(self):
        self.application()
        provider = FakeProvider("UmaClubBot. Discord: 700001")
        result = await ClubVerificationService(provider, now=lambda: NOW).verify(
            "123456",
            "700001",
            "rainsurge",
            guild_available=True,
        )
        self.assertEqual(result.outcome, "verified")
        self.assertEqual(provider.circle_calls, 2)
        self.assertEqual(provider.profile_calls, ["leader-1"])
        application = get_verification_application("123456")
        self.assertEqual(application["status"], "verified")
        self.assertEqual(application["verified_owner_discord_id"], "700001")
        self.assertEqual(application["installation_status"], "pending")

        with database.database_connection() as connection:
            columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(club_verification_attempts)"
                )
            }
        self.assertNotIn("comment", columns)
        self.assertNotIn("profile", columns)

    async def test_missing_intended_guild_fails_without_provider_request(self):
        self.application()
        provider = FakeProvider("UmaClubBot. Discord: 700001")
        with self.assertRaises(ClubVerificationError) as raised:
            await ClubVerificationService(provider, now=lambda: NOW).verify(
                "123456",
                "700001",
                "rainsurge",
                guild_available=False,
            )
        self.assertEqual(raised.exception.code, "guild_unavailable")
        self.assertEqual(provider.circle_calls, 0)
        self.assertEqual(get_verification_application("123456")["status"], "pending")

    async def test_identity_mismatch_stays_pending(self):
        self.application()
        provider = FakeProvider("UmaClubBot. Discord: 999999")
        result = await ClubVerificationService(provider, now=lambda: NOW).verify(
            "123456", "700001", "rainsurge", guild_available=True
        )
        self.assertEqual(result.outcome, "identity_mismatch")
        self.assertEqual(get_verification_application("123456")["status"], "pending")

    async def test_username_is_exact_and_uses_current_username(self):
        self.application()
        provider = FakeProvider('UmaClubBot. Discord: "rainsurge"')
        mismatch = await ClubVerificationService(provider, now=lambda: NOW).verify(
            "123456", "700001", "Rainsurge", guild_available=True
        )
        self.assertEqual(mismatch.outcome, "identity_mismatch")
        matched = await ClubVerificationService(provider, now=lambda: NOW).verify(
            "123456", "700001", "rainsurge", guild_available=True
        )
        self.assertEqual(matched.outcome, "verified")

    async def test_leader_change_during_fresh_checks_is_rejected(self):
        self.application()
        provider = FakeProvider(
            "UmaClubBot. Discord: 700001",
            leaders=("leader-1", "leader-2"),
        )
        with self.assertRaises(ClubVerificationError) as raised:
            await ClubVerificationService(provider, now=lambda: NOW).verify(
                "123456", "700001", "rainsurge", guild_available=True
            )
        self.assertEqual(raised.exception.code, "stale")
        self.assertEqual(get_verification_application("123456")["status"], "pending")

    async def test_flagged_requires_explicit_manual_decision(self):
        self.application()
        provider = FakeProvider("UmaClubBot. Discord: FLAGGED")
        result = await ClubVerificationService(provider, now=lambda: NOW).verify(
            "123456", "700001", "rainsurge", guild_available=True
        )
        self.assertEqual(result.outcome, "flagged")
        self.assertTrue(result.notify_owner)
        self.assertEqual(get_verification_application("123456")["status"], "flagged")
        set_flagged_dm_status(result.attempt_id, "failed")
        retry = await ClubVerificationService(provider, now=lambda: NOW).verify(
            "123456", "700001", "rainsurge", guild_available=True
        )
        self.assertFalse(retry.notify_owner)
        self.assertEqual(get_verification_application("123456")["club_status"], "pending")
        decision = decide_flagged_application(
            "123456", "800001", approve=True
        )
        self.assertEqual(decision["decision"], "approved")
        self.assertEqual(
            get_verification_application("123456")["verified_owner_discord_id"],
            "700001",
        )

    async def test_attempts_are_rate_limited_by_applicant_and_circle(self):
        self.application()
        provider = FakeProvider("bad")
        service = ClubVerificationService(provider, now=lambda: NOW)
        for _ in range(5):
            result = await service.verify(
                "123456", "700001", "rainsurge", guild_available=True
            )
            self.assertEqual(result.outcome, "invalid_comment")
        with self.assertRaises(ClubVerificationError) as raised:
            await service.verify(
                "123456", "700001", "rainsurge", guild_available=True
            )
        self.assertEqual(raised.exception.message, RATE_LIMIT_MESSAGE)

    async def test_simultaneous_attempts_are_serialized(self):
        self.application()
        provider = FakeProvider("UmaClubBot. Discord: 700001")
        provider.started = asyncio.Event()
        provider.release = asyncio.Event()
        service = ClubVerificationService(provider, now=lambda: NOW)
        first = asyncio.create_task(
            service.verify(
                "123456", "700001", "rainsurge", guild_available=True
            )
        )
        await provider.started.wait()
        with self.assertRaises(ClubVerificationError) as raised:
            await service.verify(
                "123456", "700001", "rainsurge", guild_available=True
            )
        self.assertEqual(raised.exception.message, BUSY_MESSAGE)
        provider.release.set()
        self.assertEqual((await first).outcome, "verified")

    async def test_leader_change_preserves_data_and_removes_old_owner_authority(self):
        self.application()
        provider = FakeProvider("UmaClubBot. Discord: 700001")
        await ClubVerificationService(provider, now=lambda: NOW).verify(
            "123456", "700001", "rainsurge", guild_available=True
        )
        application = get_verification_application("123456")
        with database.database_connection() as connection:
            connection.execute(
                "UPDATE guild_installations SET status = 'active' WHERE installation_id = ?",
                (application["installation_id"],),
            )
            connection.execute(
                "INSERT INTO club_rank_history (club_id, period_key, rank, recorded_at) VALUES (?, '2026-08', 10, ?)",
                (application["club_id"], NOW.isoformat()),
            )

        self.assertTrue(detect_leader_change(application["club_id"], "leader-2"))
        context = require_active_club_context("900001")
        self.assertEqual(context.club_status, "ownership_review")
        self.assertEqual(permission_level(context, "700001"), PermissionLevel.PUBLIC)
        with database.database_connection() as connection:
            rank = connection.execute(
                "SELECT rank FROM club_rank_history WHERE club_id = ?",
                (application["club_id"],),
            ).fetchone()["rank"]
        self.assertEqual(rank, 10)

        alerts = claim_pending_ownership_review_notifications()
        self.assertEqual(len(alerts), 1)
        self.assertTrue(
            complete_ownership_review_notification(
                alerts[0]["review_id"],
                alerts[0]["notification_claim_token"],
                owner_sent=True,
                bot_owner_sent=True,
            )
        )

        transfer_provider = FakeProvider(
            "UmaClubBot. Discord: 700002",
            leaders=("leader-2", "leader-2"),
        )
        transferred = await ClubVerificationService(
            transfer_provider,
            now=lambda: NOW,
        ).verify("123456", "700002", "newleader", guild_available=True)
        self.assertEqual(transferred.outcome, "verified")
        context = require_active_club_context("900001")
        self.assertEqual(context.verified_owner_discord_id, "700002")
        self.assertEqual(context.installation_status, "active")


if __name__ == "__main__":
    unittest.main()
