"""Discord UI for durable scenario-link notifications. No network at import."""
import asyncio

import discord

from . import scenario_notices


class ScenarioNoticeView(discord.ui.View):
    # A trainer must be able to acknowledge their own DM even after changing
    # club. This is owner-bound, not a public permission to modify accounts.
    club_access_level = "public"

    def __init__(self, notice_id, owner_id):
        super().__init__(timeout=None)
        self.notice_id = str(notice_id)
        self.owner_id = int(owner_id)
        button = discord.ui.Button(
            label="I understand", style=discord.ButtonStyle.success,
            custom_id=f"scenario_link_ack:{self.notice_id}",
        )
        button.callback = self.acknowledge
        self.add_item(button)

    async def interaction_check(self, interaction):
        if int(interaction.user.id) == self.owner_id:
            return True
        await interaction.response.send_message("This notice belongs to another trainer.",ephemeral=True)
        return False

    async def acknowledge(self, interaction):
        # Defense in depth even if called outside Discord's interaction check.
        if int(interaction.user.id) != self.owner_id:
            return
        await interaction.response.defer(ephemeral=True,thinking=True)
        confirmed = await asyncio.to_thread(
            scenario_notices.acknowledge_notice,self.notice_id,self.owner_id,
        )
        if not confirmed:
            await interaction.followup.send(
                "That notice is no longer available. Use !scenarioack to review a current notice.",
                ephemeral=True,
            )
            return
        for child in self.children:
            child.disabled = True
        if getattr(interaction,"message",None) is not None:
            try:
                await interaction.message.edit(view=self)
            except discord.HTTPException:
                pass
        remaining = await asyncio.to_thread(scenario_notices.pending_notice,self.owner_id)
        text = (
            "Acknowledged. You still have another scenario notice; check DMs or use !scenarioack."
            if remaining else
            "Acknowledged. You can race again when your teams satisfy the usual equipment requirements."
        )
        await interaction.followup.send(text,ephemeral=True)
        self.stop()


def notice_embed(notice):
    payload = notice["payload"]
    scenario = payload.get("scenario") or {}
    name = scenario.get("name") or "Scenario links updated"
    lines = [
        "The scenario-link bonuses changed. Ordinary support cards stay equipped and their stats are recalculated.",
        (
            "Affected Pal/Group cards were unequipped so you can re-equip and allocate any required stats."
            if any(card["unequipped"] for card in payload.get("changes", []))
            else "No cards were automatically unequipped."
        ),
        "",
    ]
    for card in payload.get("changes",[]):
        action = "Unequipped; review your deck" if card["unequipped"] else "Kept equipped"
        status = "Now linked" if card["linked"] else "No longer linked"
        lines.append(
            f"**Team {card['team_slot']} / Support {card['deck_slot']}:** "
            f"{card['name'][:80]} — {status}; {action}."
        )
    lines.append("\nAcknowledge before starting another race. You can still edit your team, and races already underway may finish.")
    embed = discord.Embed(title=f"Scenario link update: {name}"[:256],
                          description="\n".join(lines)[:4000],color=discord.Color.gold())
    embed.set_footer(text="Closed DMs? Use !scenarioack in the bot's game channel.")
    return embed


async def restore_scenario_notice_views(bot):
    records = await asyncio.to_thread(scenario_notices.pending_persistent_views)
    for notice_id,user_id in records:
        bot.add_view(ScenarioNoticeView(notice_id,user_id))


async def deliver_scenario_notices(bot):
    pending = await asyncio.to_thread(scenario_notices.claim_undelivered_notices)
    for notice in pending:
        user_id = notice["user_id"]
        result = "error"
        try:
            user = bot.get_user(user_id)
            if user is None:
                user = await bot.fetch_user(user_id)
            await user.send(embed=notice_embed(notice),view=ScenarioNoticeView(notice["notice_id"],user_id))
            result = "sent"
        except (discord.Forbidden,discord.NotFound):
            result = "unavailable"
        except discord.HTTPException:
            pass
        finally:
            await asyncio.to_thread(scenario_notices.record_delivery_result,
                                    notice["notice_id"],user_id,result)
    return len(pending)
