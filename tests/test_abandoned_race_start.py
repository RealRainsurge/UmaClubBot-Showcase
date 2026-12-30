"""Offloaded acceptance and post-accept UI errors must refund abandoned starts."""
import ast
import asyncio
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


def functions(**namespace):
    path = Path(__file__).resolve().parents[1] / "Discord Bot" / "bot.py"
    nodes = [n for n in ast.parse(path.read_text(encoding="utf8")).body
             if isinstance(n,ast.AsyncFunctionDef) and n.name in ("_accept_starting_race","accept")]
    for node in nodes:
        node.decorator_list = []
    namespace["asyncio"] = asyncio
    exec(compile(ast.Module(nodes, type_ignores=[]),str(path),"exec"),namespace)
    return namespace


class AbandonedRaceTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_thread_acceptance_refunds_after_commit(self):
        entered, release = threading.Event(), threading.Event()
        refunded=[]
        def accept_challenge(*args,**kwargs):
            entered.set()
            if not release.wait(5): raise TimeoutError("fixture")
            return {"race_id":93},None
        ns=functions(accept_challenge=accept_challenge,cancel_active_race=refunded.append)
        task=asyncio.create_task(ns["_accept_starting_race"](2))
        self.assertTrue(await asyncio.to_thread(entered.wait,5))
        task.cancel()
        release.set()
        with self.assertRaises(asyncio.CancelledError): await task
        self.assertEqual(refunded,[93])

    async def test_missing_member_after_acceptance_refunds(self):
        refunded=[]
        context=SimpleNamespace(club_id=1,guild_id="g",installation_id=1)
        member=SimpleNamespace(id=1)
        guild=SimpleNamespace(get_member=mock.Mock(side_effect=[member,None,SimpleNamespace(id=2)]))
        ctx=SimpleNamespace(author=SimpleNamespace(id=2),guild=guild,channel=None,send=mock.AsyncMock())
        ns=functions(is_bot_channel=lambda ctx: True,require_linked_game_player=mock.AsyncMock(return_value={}),
                     context_for_command=lambda ctx:context,
                     get_pending_challenge_for_user=lambda *a,**k:{"challenge_id":12,"opponent_id":2,"challenger_id":1,"challenge_type":"race"},
                     linked_race_viewers=lambda *a,**k:{1:"v1",2:"v2"},
                     accept_challenge=lambda *a,**k:({"race_id":93,"player_one_id":1,"player_two_id":2},None),
                     cancel_active_race=refunded.append)
        await ns["accept"](ctx)
        self.assertEqual(refunded,[93])
        self.assertIn("refunded",ctx.send.await_args.args[0])
