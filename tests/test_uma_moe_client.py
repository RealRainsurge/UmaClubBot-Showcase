import asyncio
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from Game import database
from Game.migrations import apply_schema_migrations
from Game.uma_moe_cache import (
    UmaMoeCircleCache,
    rank_refresh_minutes,
    record_request_event,
    request_health,
)
from Game.club_context import manual_sync_request_health
from Game.uma_moe_client import (
    MAX_TRANSIENT_ATTEMPTS,
    TransportResponse,
    UmaMoeClient,
    UmaMoeRequestError,
)


def response(status=200, payload=None, headers=None):
    return TransportResponse(
        status=status,
        headers=headers or {},
        body=json.dumps(payload if payload is not None else {}),
    )


class FakeClock:
    def __init__(self):
        self.seconds = 0.0
        self.base = datetime(2026, 8, 10, tzinfo=timezone.utc)
        self.sleeps = []

    def monotonic(self):
        return self.seconds

    def utcnow(self):
        return self.base + timedelta(seconds=self.seconds)

    async def sleep(self, seconds):
        self.sleeps.append(float(seconds))
        self.seconds += float(seconds)


class UmaMoeClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_profile_fetch_uses_direct_profile_endpoint_and_no_stale_cache(self):
        calls = []

        async def transport(**kwargs):
            calls.append(kwargs)
            return response(200, {"trainer": {"comment": "verification"}})

        client = UmaMoeClient(
            "test-key",
            transport=transport,
            request_interval_seconds=0,
        )
        first = await client.fetch_profile("419445888093")
        second = await client.fetch_profile("419445888093")
        self.assertEqual(first.payload["trainer"]["comment"], "verification")
        self.assertEqual(second.payload["trainer"]["comment"], "verification")
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            calls[0]["url"],
            "https://uma.moe/api/v4/user/profile/419445888093",
        )
        self.assertEqual(calls[0]["params"], {})

    async def test_permanent_http_errors_and_404_are_not_retried(self):
        for status, kind in (
            (400, "permanent_http"),
            (401, "permanent_http"),
            (403, "permanent_http"),
            (404, "not_found"),
        ):
            with self.subTest(status=status):
                calls = []

                async def transport(**kwargs):
                    calls.append(kwargs)
                    return response(status)

                client = UmaMoeClient(
                    "test-key",
                    transport=transport,
                    request_interval_seconds=0,
                )
                with self.assertRaises(UmaMoeRequestError) as raised:
                    await client.fetch_circle(f"circle-{status}", 2026, 8)
                self.assertEqual(raised.exception.kind, kind)
                self.assertEqual(len(calls), 1)

    async def test_backend_429_obeys_retry_after_and_adds_jitter(self):
        clock = FakeClock()
        responses = [
            response(429, headers={"Retry-After": "7"}),
            response(200, {"circle": {}, "members": []}),
        ]

        async def transport(**kwargs):
            return responses.pop(0)

        client = UmaMoeClient(
            "test-key",
            transport=transport,
            request_interval_seconds=0,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
            utcnow=clock.utcnow,
            jitter=lambda: 0.25,
        )
        result = await client.fetch_circle("123", 2026, 8)
        self.assertEqual(result.attempts, 2)
        self.assertEqual(clock.sleeps, [7.25])

    async def test_cloudflare_429_waits_at_least_sixty_seconds(self):
        clock = FakeClock()
        responses = [
            response(429),
            response(200, {"circle": {}, "members": []}),
        ]

        async def transport(**kwargs):
            return responses.pop(0)

        client = UmaMoeClient(
            "test-key",
            transport=transport,
            request_interval_seconds=0,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
            utcnow=clock.utcnow,
            jitter=lambda: 0.1,
        )
        await client.fetch_circle("123", 2026, 8)
        self.assertGreaterEqual(clock.sleeps[0], 60.0)

    async def test_timeouts_and_server_errors_stop_after_five_attempts(self):
        for mode in ("timeout", "server"):
            with self.subTest(mode=mode):
                clock = FakeClock()
                calls = 0

                async def transport(**kwargs):
                    nonlocal calls
                    calls += 1
                    if mode == "timeout":
                        raise asyncio.TimeoutError()
                    return response(503)

                client = UmaMoeClient(
                    "test-key",
                    transport=transport,
                    request_interval_seconds=0,
                    sleep=clock.sleep,
                    monotonic=clock.monotonic,
                    utcnow=clock.utcnow,
                    jitter=lambda: 0,
                )
                with self.assertRaises(UmaMoeRequestError):
                    await client.fetch_circle(f"{mode}-circle", 2026, 8)
                self.assertEqual(calls, MAX_TRANSIENT_ATTEMPTS)
                self.assertEqual(clock.sleeps, [1.0, 2.0, 4.0, 8.0])

    async def test_repeated_simultaneous_request_is_coalesced(self):
        calls = 0
        release = asyncio.Event()

        async def transport(**kwargs):
            nonlocal calls
            calls += 1
            await release.wait()
            return response(200, {"circle": {}, "members": []})

        client = UmaMoeClient(
            "test-key",
            transport=transport,
            request_interval_seconds=0,
        )
        tasks = [
            asyncio.create_task(client.fetch_circle("same", 2026, 8))
            for _ in range(20)
        ]
        await asyncio.sleep(0)
        release.set()
        results = await asyncio.gather(*tasks)
        self.assertEqual(calls, 1)
        self.assertEqual(len(results), 20)

    async def test_cancelling_one_waiter_keeps_shared_request_alive(self):
        for resource in ("circle", "profile"):
            with self.subTest(resource=resource):
                calls = 0
                started = asyncio.Event()
                release = asyncio.Event()

                async def transport(**kwargs):
                    nonlocal calls
                    calls += 1
                    started.set()
                    await release.wait()
                    return response(200, {"result": "ok"})

                client = UmaMoeClient(
                    "test-key", transport=transport, request_interval_seconds=0
                )

                def fetch():
                    if resource == "circle":
                        return client.fetch_circle("same", 2026, 8)
                    return client.fetch_profile("same")

                one = asyncio.create_task(fetch())
                await started.wait()
                two = asyncio.create_task(fetch())
                await asyncio.sleep(0)
                one.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await one
                release.set()
                result = await two
                self.assertEqual(result.payload, {"result": "ok"})
                self.assertEqual(calls, 1)
                self.assertFalse(client._inflight)
                await fetch()
                self.assertEqual(calls, 2)
                await client.close()

    async def test_orphaned_request_is_forgotten_even_if_it_fails(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def transport(**kwargs):
            started.set()
            await release.wait()
            return response(404)

        client = UmaMoeClient("test-key", transport=transport, request_interval_seconds=0)
        waiter = asyncio.create_task(client.fetch_profile("same"))
        await started.wait()
        underlying = next(iter(client._inflight.values()))
        waiter.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiter
        release.set()
        # Wait without reading the exception: cleanup callback must observe it.
        await asyncio.wait((underlying,))
        await asyncio.sleep(0)
        self.assertFalse(client._inflight)
        await client.close()

    async def test_close_cancels_outstanding_request_without_reopening(self):
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def transport(**kwargs):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        events = []
        client = UmaMoeClient(
            "test-key", transport=transport, request_interval_seconds=0,
            metric_recorder=lambda **event: events.append(event),
        )
        waiter = asyncio.create_task(client.fetch_circle("same", 2026, 8))
        await started.wait()
        await client.close()
        self.assertTrue(stopped.is_set())
        self.assertEqual([event["outcome"] for event in events], ["cancelled"])
        with self.assertRaises(asyncio.CancelledError):
            await waiter
        self.assertFalse(client._inflight)
        with self.assertRaisesRegex(RuntimeError, "closed"):
            await client.fetch_circle("same", 2026, 8)

    async def test_concurrency_never_exceeds_four(self):
        active = 0
        peak = 0
        four_started = asyncio.Event()
        release = asyncio.Event()

        async def transport(**kwargs):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            if active == 4:
                four_started.set()
            await release.wait()
            active -= 1
            return response(200, {"circle": {}, "members": []})

        client = UmaMoeClient(
            "test-key",
            transport=transport,
            request_interval_seconds=0,
            max_concurrent=99,
        )
        tasks = [
            asyncio.create_task(client.fetch_circle(str(index), 2026, 8))
            for index in range(12)
        ]
        await asyncio.wait_for(four_started.wait(), timeout=1)
        self.assertEqual(peak, 4)
        release.set()
        await asyncio.gather(*tasks)
        self.assertEqual(peak, 4)

    async def test_request_spreading_prevents_a_120_request_burst(self):
        clock = FakeClock()
        starts = []

        async def transport(**kwargs):
            starts.append(clock.monotonic())
            return response(200, {"circle": {}, "members": []})

        client = UmaMoeClient(
            "test-key",
            transport=transport,
            request_interval_seconds=1.05,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
            utcnow=clock.utcnow,
            jitter=lambda: 0,
        )
        await asyncio.gather(
            *(
                client.fetch_circle(f"circle-{index}", 2026, 8)
                for index in range(120)
            )
        )
        self.assertEqual(len(starts), 120)
        self.assertGreaterEqual(starts[-1] - starts[0], 124.0)
        for start in starts:
            requests_in_window = sum(
                1 for candidate in starts if start <= candidate < start + 60
            )
            self.assertLess(requests_in_window, 60)


class UmaMoeCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "provider.db"
        self.original_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(self.database_path)
        with database.database_connection() as connection:
            apply_schema_migrations(connection)

    def tearDown(self):
        database.DATABASE_PATH = self.original_database_path
        self.temp_dir.cleanup()

    async def test_concurrent_cache_refresh_serializes_provider_and_offloads_database(self):
        clock = FakeClock()
        loop_thread = threading.get_ident()
        calls = 0
        payload = {
            "circle": {
                "circle_id": 123,
                "monthly_rank": 50,
                "last_updated": clock.utcnow().isoformat(),
                "last_live_update": clock.utcnow().isoformat(),
            },
            "members": [],
        }

        async def transport(**kwargs):
            nonlocal calls
            self.assertEqual(threading.get_ident(), loop_thread)
            calls += 1
            await asyncio.sleep(0)
            return response(200, payload)

        client = UmaMoeClient(
            "test-key", transport=transport, request_interval_seconds=0,
            sleep=clock.sleep, monotonic=clock.monotonic, utcnow=clock.utcnow,
            jitter=lambda: 0,
        )
        cache = UmaMoeCircleCache(client, now=clock.utcnow)
        original_load = cache._load_refresh_state
        original_store = cache._store_success

        def load(*args):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            return original_load(*args)

        def store(*args):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            return original_store(*args)

        with (
            mock.patch.object(cache, "_load_refresh_state", side_effect=load),
            mock.patch.object(cache, "_store_success", side_effect=store),
        ):
            first, second = await asyncio.gather(
                cache.get_circle("123", 2026, 8),
                cache.get_circle("123", 2026, 8),
            )
        self.assertEqual(calls, 1)
        self.assertEqual(first.payload, second.payload)
        self.assertEqual({first.from_cache, second.from_cache}, {True, False})

    async def test_cache_reuse_and_stale_fallback_preserve_valid_payload(self):
        clock = FakeClock()
        calls = 0
        failing = False
        payload = {
            "circle": {
                "circle_id": 123,
                "monthly_rank": 50,
                "last_updated": clock.utcnow().isoformat(),
                "last_live_update": clock.utcnow().isoformat(),
            },
            "members": [
                {
                    "viewer_id": 1,
                    "last_updated": clock.utcnow().isoformat(),
                }
            ],
        }

        async def transport(**kwargs):
            nonlocal calls
            calls += 1
            if failing:
                return response(503)
            return response(200, payload)

        client = UmaMoeClient(
            "test-key",
            transport=transport,
            request_interval_seconds=0,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
            utcnow=clock.utcnow,
            jitter=lambda: 0,
        )
        cache = UmaMoeCircleCache(client, now=clock.utcnow)

        first = await cache.get_circle("123", 2026, 8)
        second = await cache.get_circle("123", 2026, 8)
        self.assertFalse(first.from_cache)
        self.assertTrue(second.from_cache)
        self.assertEqual(calls, 1)

        clock.seconds += 301
        failing = True
        stale = await cache.get_circle("123", 2026, 8)
        self.assertTrue(stale.from_cache)
        self.assertTrue(stale.stale)
        self.assertEqual(stale.payload, payload)
        self.assertEqual(stale.failure_count, 1)
        self.assertEqual(calls, 1 + MAX_TRANSIENT_ATTEMPTS)

    async def test_failure_without_cache_obeys_persistent_backoff(self):
        clock = FakeClock()
        calls = 0

        async def transport(**kwargs):
            nonlocal calls
            calls += 1
            return response(404)

        client = UmaMoeClient(
            "test-key",
            transport=transport,
            request_interval_seconds=0,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
            utcnow=clock.utcnow,
            jitter=lambda: 0,
        )
        cache = UmaMoeCircleCache(client, now=clock.utcnow)

        with self.assertRaises(UmaMoeRequestError) as first:
            await cache.get_circle("missing", 2026, 9)
        self.assertEqual(first.exception.kind, "not_found")
        self.assertEqual(calls, 1)

        with self.assertRaises(UmaMoeRequestError) as deferred:
            await cache.get_circle("missing", 2026, 9)
        self.assertEqual(deferred.exception.kind, "refresh_backoff")
        self.assertEqual(calls, 1)

        clock.seconds += 601
        with self.assertRaises(UmaMoeRequestError) as later:
            await cache.get_circle("missing", 2026, 9)
        self.assertEqual(later.exception.kind, "not_found")
        self.assertEqual(calls, 2)

    def test_rank_refresh_intervals_match_provider_rules(self):
        self.assertEqual(rank_refresh_minutes(100), 5)
        self.assertEqual(rank_refresh_minutes(101), 10)
        self.assertEqual(rank_refresh_minutes(1000), 10)
        self.assertEqual(rank_refresh_minutes(1001), 20)
        self.assertEqual(rank_refresh_minutes(5001), 30)

    def test_request_health_only_counts_current_active_club_traffic(self):
        now = datetime(2026, 8, 14, 12, 0, tzinfo=timezone.utc)
        with database.database_connection() as connection:
            for club_id, circle_id, club_status, installation_status in (
                (2, "active-circle", "active", "active"),
                (3, "suspended-circle", "suspended", "suspended"),
                (4, "pending-circle", "pending", "pending"),
            ):
                connection.execute(
                    """
                    INSERT INTO clubs (
                        club_id, circle_id, club_name, status,
                        timezone_name, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'Asia/Ho_Chi_Minh', ?, ?)
                    """,
                    (
                        club_id,
                        circle_id,
                        f"Club {club_id}",
                        club_status,
                        now.isoformat(),
                        now.isoformat(),
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO guild_installations (
                        club_id, guild_id, pass_quota, warning_quota, status,
                        created_at, updated_at
                    ) VALUES (?, ?, 21000000, 18000000, ?, ?, ?)
                    """,
                    (
                        club_id,
                        f"guild-{club_id}",
                        installation_status,
                        now.isoformat(),
                        now.isoformat(),
                    ),
                )

        def add_event(circle_id, requested_at):
            record_request_event(
                circle_id=circle_id,
                period_key="2026-08",
                requested_at=requested_at,
                completed_at=requested_at,
                status_code=200,
                outcome="success",
                attempt_number=1,
                latency_ms=12.0,
            )

        add_event("active-circle", now - timedelta(seconds=30))
        add_event("active-circle", now - timedelta(hours=12))
        add_event("suspended-circle", now - timedelta(seconds=10))
        add_event("pending-circle", now - timedelta(seconds=10))
        add_event("profile:123456", now - timedelta(seconds=10))
        add_event("active-circle", now - timedelta(days=2))

        health = request_health(now=now)
        self.assertEqual(health["requests_last_minute"], 1)
        self.assertEqual(health["requests_last_day"], 2)
        self.assertEqual(health["unique_clubs_last_day"], 1)

    def test_manual_sync_health_counts_audited_commands_not_provider_traffic(self):
        now = datetime(2026, 8, 14, 12, 0, tzinfo=timezone.utc)
        with database.database_connection() as connection:
            for club_id, circle_id, club_status, installation_status in (
                (2, "active-circle", "active", "active"),
                (3, "suspended-circle", "suspended", "suspended"),
            ):
                connection.execute(
                    """
                    INSERT INTO clubs (
                        club_id, circle_id, club_name, status,
                        timezone_name, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'Asia/Ho_Chi_Minh', ?, ?)
                    """,
                    (
                        club_id,
                        circle_id,
                        f"Club {club_id}",
                        club_status,
                        now.isoformat(),
                        now.isoformat(),
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO guild_installations (
                        club_id, guild_id, pass_quota, warning_quota, status,
                        created_at, updated_at
                    ) VALUES (?, ?, 21000000, 18000000, ?, ?, ?)
                    """,
                    (
                        club_id,
                        f"guild-{club_id}",
                        installation_status,
                        now.isoformat(),
                        now.isoformat(),
                    ),
                )

            def add_audit(club_id, created_at):
                connection.execute(
                    """
                    INSERT INTO club_audit_log (
                        club_id, event_type, created_at
                    ) VALUES (?, 'manual_sync_requested', ?)
                    """,
                    (club_id, created_at.isoformat()),
                )

            add_audit(2, now - timedelta(seconds=20))
            add_audit(2, now - timedelta(hours=5))
            add_audit(3, now - timedelta(seconds=10))
            add_audit(2, now - timedelta(days=2))
            connection.execute(
                """
                INSERT INTO club_audit_log (club_id, event_type, created_at)
                VALUES (2, 'club_configuration_updated', ?)
                """,
                ((now - timedelta(seconds=10)).isoformat(),),
            )

        health = manual_sync_request_health(now=now)
        self.assertEqual(health["requests_last_minute"], 1)
        self.assertEqual(health["requests_last_day"], 2)
        self.assertEqual(health["unique_clubs_last_day"], 1)


if __name__ == "__main__":
    unittest.main()
