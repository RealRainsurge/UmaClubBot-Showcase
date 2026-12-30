"""Exercise scheduled bot functions without importing or running Discord bot."""

import ast
import asyncio
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import discord


def load_functions(*names, **namespace):
    path = Path(__file__).resolve().parents[1] / "Discord Bot" / "bot.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodes = [
        node for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name in names
    ]
    if len(nodes) != len(names):
        raise AssertionError("Missing requested bot function")
    namespace.update(asyncio=asyncio, discord=discord, datetime=datetime, timezone=timezone)
    exec(compile(ast.Module(nodes, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


class ScheduledSyncOffloadingTests(unittest.IsolatedAsyncioTestCase):
    def test_ready_and_scenario_watcher_offload_reconciliation(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "Discord Bot" / "bot.py").read_text(encoding="utf8"))
        nodes = {node.name: node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)}
        for name in ("on_ready", "watch_scenario_links"):
            calls = [node for node in ast.walk(nodes[name]) if isinstance(node,ast.Call)]
            self.assertTrue(any(isinstance(call.func, ast.Attribute) and call.func.attr == "to_thread"
                                and call.args and isinstance(call.args[0],ast.Name)
                                and call.args[0].id == "sync_scenario_link_changes" for call in calls))
        self.assertTrue(any(isinstance(node, ast.keyword) and node.arg=="started_before"
                            for node in ast.walk(nodes["on_ready"])))

    async def test_weekly_report_io_off_loop_and_delivery_stays_on_loop(self):
        loop_thread = threading.get_ident()
        report = {
            "month": "2026-07", "week": "week1", "club_rank": 100,
            "passes": 1, "warnings": 0, "strikes": 0, "top_3": [],
            "warning_players": [], "strike_players": [], "flagged_players": [],
        }
        context = SimpleNamespace(club_id=1)
        calls = []
        should_fail = False

        def load(club_id, *, pending_only):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.assertEqual((club_id, pending_only), (1, True))
            calls.append("load")
            return {"2026-07-week1": report}

        def claim(club_id, report_id):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.assertEqual((club_id, report_id), (1, "2026-07-week1"))
            calls.append("claim")
            return "token"

        def finish(club_id, report_id, token, channel_id, message_id):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.assertEqual(
                (club_id, report_id, token, channel_id, message_id),
                (1, "2026-07-week1", "token", 10, 20),
            )
            calls.append("complete")

        def release(club_id, report_id, token):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.assertEqual((club_id, report_id, token), (1, "2026-07-week1", "token"))
            calls.append("release")

        async def send(**kwargs):
            self.assertEqual(threading.get_ident(), loop_thread)
            self.assertIsInstance(kwargs["embed"], discord.Embed)
            calls.append("send")
            if should_fail:
                raise RuntimeError("test send error")
            return SimpleNamespace(id=20)

        channel = SimpleNamespace(id=10, send=send)
        ns = load_functions(
            "post_pending_weekly_reports",
            get_installation_channel=lambda *args: channel,
            load_weekly_reports=load,
            weekly_period_completed_at=lambda *args: datetime(2026, 7, 1, tzinfo=timezone.utc),
            claim_report_delivery=claim, complete_report_delivery=finish,
            release_report_delivery=release, set_uma_moe_footer=lambda embed: None,
        )
        await ns["post_pending_weekly_reports"](context)
        self.assertEqual(calls, ["load", "claim", "send", "complete"])
        calls.clear()
        should_fail = True
        with self.assertRaisesRegex(RuntimeError, "test send error"):
            await ns["post_pending_weekly_reports"](context)
        self.assertEqual(calls, ["load", "claim", "send", "release"])

    async def test_ura_calendar_is_off_loop_and_serialized_per_club(self):
        loop_thread = threading.get_ident()
        active = 0
        peak = 0
        calls = 0
        count_lock = threading.Lock()

        def calendar(enabled, *, club_id):
            nonlocal active, peak, calls
            self.assertNotEqual(threading.get_ident(), loop_thread)
            self.assertEqual((enabled, club_id), (False, 1))
            with count_lock:
                active += 1
                calls += 1
                peak = max(peak, active)
            time.sleep(0.02)
            with count_lock:
                active -= 1

        ns = load_functions(
            "process_ura_league", "_process_ura_league",
            ura_league_locks={},
            get_installation_channel=lambda *args: None,
            process_ura_calendar=calendar,
        )
        context = SimpleNamespace(club_id=1)
        await asyncio.gather(
            ns["process_ura_league"](context),
            ns["process_ura_league"](context),
        )
        self.assertEqual(calls, 2)
        self.assertEqual(peak, 1)

    async def test_ownership_and_archive_queries_do_not_block_loop(self):
        loop_thread = threading.get_ident()
        calls = []

        def claim():
            self.assertNotEqual(threading.get_ident(), loop_thread)
            calls.append("claim")
            return []

        def list_contexts():
            self.assertNotEqual(threading.get_ident(), loop_thread)
            calls.append("list")
            return []

        ns = load_functions(
            "announce_pending_ownership_reviews",
            "_announce_pending_ownership_reviews",
            "announce_pending_provider_archived_suspensions",
            ownership_notice_lock=asyncio.Lock(),
            claim_pending_ownership_review_notifications=claim,
            list_club_contexts=list_contexts,
        )
        await ns["announce_pending_ownership_reviews"]()
        await ns["announce_pending_provider_archived_suspensions"]()
        self.assertEqual(calls, ["claim", "list"])


if __name__ == "__main__":
    unittest.main()
