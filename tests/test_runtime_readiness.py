"""Regression tests for readiness and event-loop-safe runtime checks."""
import ast
import asyncio
import json
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from club import api
from Game import maintenance, operations


class ReadinessTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_probe_recovers_without_restart(self):
        health = operations.RuntimeHealth()
        health.mark_database_ready(17)
        health.mark_discord_ready()
        server = operations.HealthServer()
        with mock.patch.object(operations, "runtime_health", health), \
             mock.patch.object(operations, "probe_database", side_effect=[
                 RuntimeError("temporary database failure"), True
             ]), \
             mock.patch.object(operations, "log_event"):
            failed = await server._ready(None)
            self.assertEqual(failed.status, 503)
            self.assertFalse(json.loads(failed.text)["database_ready"])
            recovered = await server._ready(None)
            self.assertEqual(recovered.status, 200)
            self.assertTrue(json.loads(recovered.text)["database_ready"])
            self.assertEqual(health.snapshot()["database_schema_version"], 17)

    async def test_probe_cannot_bypass_schema_initialization_or_discord(self):
        health = operations.RuntimeHealth()
        health.mark_discord_ready()
        server = operations.HealthServer()
        with mock.patch.object(operations, "runtime_health", health), \
             mock.patch.object(operations, "probe_database", return_value=True):
            self.assertEqual((await server._ready(None)).status, 503)
            health.mark_database_ready(17)
            health.mark_discord_unavailable()
            self.assertEqual((await server._ready(None)).status, 503)
            health.mark_discord_ready()
            health.mark_shutting_down()
            self.assertEqual((await server._ready(None)).status, 503)

    async def test_gateway_resume_restores_ready_without_full_ready_event(self):
        health = operations.RuntimeHealth()
        health.mark_database_ready(22)
        health.mark_discord_ready()
        server = operations.HealthServer()
        source = Path(__file__).resolve().parents[1] / "Discord Bot" / "bot.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        handlers = [
            node for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name in {"on_disconnect", "on_resumed"}
        ]
        self.assertEqual({node.name for node in handlers}, {"on_disconnect", "on_resumed"})
        for node in handlers:
            node.decorator_list = []
        ns = {"runtime_health": health, "log_event": mock.Mock(),
              "OPERATIONS_LOGGER": operations.LOGGER}
        exec(compile(ast.Module(handlers, type_ignores=[]), str(source), "exec"), ns)
        with mock.patch.object(operations, "runtime_health", health), \
             mock.patch.object(operations, "probe_database", return_value=True):
            self.assertEqual((await server._ready(None)).status, 200)
            await ns["on_disconnect"]()
            self.assertEqual((await server._ready(None)).status, 503)
            await ns["on_resumed"]()
            self.assertEqual((await server._ready(None)).status, 200)
            self.assertTrue(health.snapshot()["discord_ready"])
            self.assertEqual(health.snapshot()["database_schema_version"], 22)
            ns["log_event"].assert_called_with(
                operations.LOGGER, "discord_resumed", readiness_restored=True
            )

    async def test_gateway_resume_does_not_bypass_startup_database_or_shutdown(self):
        health = operations.RuntimeHealth()
        server = operations.HealthServer()
        with mock.patch.object(operations, "runtime_health", health), \
             mock.patch.object(operations, "probe_database", return_value=True):
            health.mark_database_ready(22)
            self.assertFalse(health.mark_discord_resumed())
            self.assertEqual((await server._ready(None)).status, 503)
            health.mark_discord_ready()
            health.mark_discord_unavailable()
            self.assertTrue(health.mark_discord_resumed())
            self.assertTrue(health.mark_discord_resumed())
            self.assertEqual((await server._ready(None)).status, 200)
            with mock.patch.object(operations, "probe_database", return_value=False), \
                 mock.patch.object(operations, "log_event"):
                self.assertEqual((await server._ready(None)).status, 503)
            health.mark_shutting_down()
            self.assertFalse(health.mark_discord_resumed())
            self.assertEqual((await server._ready(None)).status, 503)

    async def test_timeout_returns_503_and_does_not_duplicate_probe(self):
        health = operations.RuntimeHealth()
        health.mark_database_ready(17)
        health.mark_discord_ready()
        server = operations.HealthServer(probe_timeout_seconds=0.05)
        release = threading.Event()
        started = threading.Event()
        loop_thread = threading.get_ident()

        def blocked():
            self.assertNotEqual(threading.get_ident(), loop_thread)
            started.set()
            if not release.wait(2):
                raise AssertionError("test failed to release probe")
            return True

        with mock.patch.object(operations, "runtime_health", health), \
             mock.patch.object(operations, "probe_database", side_effect=blocked) as probe, \
             mock.patch.object(operations, "log_event"):
            try:
                responses = await asyncio.gather(
                    *(server._ready(None) for _ in range(10))
                )
                self.assertTrue(started.is_set())
                self.assertTrue(all(response.status == 503 for response in responses))
                self.assertTrue(all(not json.loads(response.text)["database_ready"] for response in responses))
                self.assertEqual(probe.call_count, 1)
                self.assertEqual((await server._ready(None)).status, 503)
                self.assertEqual(probe.call_count, 1)
            finally:
                release.set()
                if server._probe_task is not None:
                    await server._probe_task
            self.assertEqual((await server._ready(None)).status, 200)
            self.assertEqual(probe.call_count, 2)


class OffLoopRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_maintenance_interaction_checks_database_off_loop(self):
        loop_thread = threading.get_ident()
        response = SimpleNamespace(
            is_done=lambda: False,
            send_message=mock.AsyncMock(),
        )
        interaction = SimpleNamespace(response=response)
        def enabled():
            self.assertNotEqual(threading.get_ident(), loop_thread)
            return True
        with mock.patch.object(maintenance, "maintenance_is_enabled", side_effect=enabled):
            self.assertFalse(await maintenance.allow_interaction_during_maintenance(interaction))
        response.send_message.assert_awaited_once_with(
            maintenance.MAINTENANCE_MESSAGE, ephemeral=True
        )

    async def test_provider_request_event_runs_off_loop(self):
        loop_thread = threading.get_ident()
        events = []
        def write_event(**event):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            events.append(event)
        with mock.patch.object(api, "record_request_event", side_effect=write_event):
            await api._record_request_event_async(outcome="success")
        self.assertEqual(events, [{"outcome": "success"}])


class AuthorizationOffLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_club_authorization_is_off_loop_and_fails_closed(self):
        from Game import interaction_security
        from Game.club_context import ClubAccessError

        loop_thread = threading.get_ident()
        view = SimpleNamespace(club_access_level="member")
        interaction = SimpleNamespace(guild_id=99, user=SimpleNamespace(id=123))
        context = object()
        calls = []

        def require_context(guild_id):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.assertEqual(guild_id, 99)
            calls.append("context")
            return context

        def require_member(actual_context, user_id):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.assertIs(actual_context, context)
            self.assertEqual(user_id, 123)
            calls.append("membership")
            raise ClubAccessError("wrong_club")

        with mock.patch.object(interaction_security, "require_active_club_context", side_effect=require_context), \
             mock.patch.object(interaction_security, "require_active_member", side_effect=require_member):
            with self.assertRaises(ClubAccessError):
                await interaction_security.authorize_view_interaction(view, interaction)
            self.assertEqual(calls, ["context", "membership"])
            view.club_access_level = "public"
            self.assertTrue(await interaction_security.authorize_view_interaction(view, interaction))
            self.assertEqual(calls, ["context", "membership"])



if __name__ == "__main__":
    unittest.main()
