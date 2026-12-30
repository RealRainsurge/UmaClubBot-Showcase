"""Offline Discord notification tests; no bot login or real DM."""
from types import SimpleNamespace
import unittest
from unittest import mock

import discord

from Game import scenario_notices
from Game.scenario_notice_views import ScenarioNoticeView, deliver_scenario_notices, notice_embed, restore_scenario_notice_views


NOTICE = {
    "notice_id":"synthetic-notice", "user_id":101, "payload":{
        "scenario":{"id":5,"name":"Grandmasters"},
        "changes":[{"team_slot":1,"deck_slot":1,"name":"Progenitors and Guides","linked":True,"unequipped":True},
                   {"team_slot":2,"deck_slot":4,"name":"Regular support","linked":False,"unequipped":False}],
    },
}


class ScenarioNoticeViewTests(unittest.IsolatedAsyncioTestCase):
    async def test_owner_button_is_persistent_and_cannot_ack_for_another_recipient(self):
        view=ScenarioNoticeView(NOTICE["notice_id"],101)
        self.assertTrue(view.is_persistent())
        user=SimpleNamespace(id=202)
        interaction=SimpleNamespace(user=user,response=SimpleNamespace(send_message=mock.AsyncMock(),defer=mock.AsyncMock()),
                                    followup=SimpleNamespace(send=mock.AsyncMock()),message=SimpleNamespace(edit=mock.AsyncMock()))
        with mock.patch.object(scenario_notices,"acknowledge_notice",return_value=True) as ack, mock.patch.object(
            scenario_notices,"pending_notice",return_value=None
        ):
            self.assertFalse(await view.interaction_check(interaction))
            await view.acknowledge(interaction)
            ack.assert_not_called()
            user.id=101
            self.assertTrue(await view.interaction_check(interaction))
            await view.acknowledge(interaction)
            ack.assert_called_once_with("synthetic-notice",101)
            self.assertTrue(view.children[0].disabled)

    async def test_deliver_to_exact_recipient_and_closed_dm_is_not_retried(self):
        closed=discord.Forbidden(SimpleNamespace(status=403,reason="Forbidden"),"Closed DM")
        user=SimpleNamespace(send=mock.AsyncMock(side_effect=closed))
        bot=SimpleNamespace(get_user=mock.Mock(return_value=user),fetch_user=mock.AsyncMock(),add_view=mock.Mock())
        with mock.patch.object(scenario_notices,"claim_undelivered_notices",side_effect=[[NOTICE],[]]), mock.patch.object(
            scenario_notices,"record_delivery_result"
        ) as record:
            self.assertEqual(await deliver_scenario_notices(bot),1)
            self.assertEqual(await deliver_scenario_notices(bot),0)
            bot.get_user.assert_called_once_with(101)
            user.send.assert_awaited_once()
            record.assert_called_once_with("synthetic-notice",101,"unavailable")
        with mock.patch.object(scenario_notices,"pending_persistent_views",return_value=[("synthetic-notice",101)]):
            await restore_scenario_notice_views(bot)
            self.assertTrue(bot.add_view.call_args.args[0].is_persistent())
        embed=notice_embed(NOTICE)
        self.assertIn("Kept equipped",embed.description)
        self.assertIn("Unequipped",embed.description)
        self.assertLessEqual(len(embed.description),4096)
