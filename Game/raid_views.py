import asyncio
import random
import time
import uuid

import discord

from .accounts import get_club_trainer_name
from .emojis import (
    DIRT_EMOJI,
    GUTS_EMOJI,
    LATE_START_EMOJI,
    LONG_EMOJI,
    MEDIUM_EMOJI,
    MILE_EMOJI,
    POWER_EMOJI,
    PUSH_EMOJI,
    RECOVER_EMOJI,
    RUN_EMOJI,
    RUSHED_EMOJI,
    SPEED_EMOJI,
    SPRINT_EMOJI,
    STAMINA_EMOJI,
    TROPHY_EMOJI,
    TURF_EMOJI,
    WIT_EMOJI,
)
from .race_dialogue import raid_encounter, raid_result_dialogue
from .race_engine import is_push_target_eligible
from .race_results import (
    format_race_results,
    format_race_results_header,
)
from .race_views import _mood_emoji
from .raid_bosses import (
    ACTIVE_RAID_LOBBIES,
    ACTIVE_RAID_RACES,
    build_raid_state,
    complete_raid_attempts,
    get_attempts_used,
    get_current_raid_boss,
    grant_raid_rewards,
    is_world_boss,
    player_unique_skill_available,
    raid_boss_image_path,
    raid_clear_carats,
    raid_day_available,
    raid_expiry_timestamp,
    raid_first_clear_bonus,
    raid_mode_label,
    raid_party_size,
    raid_won,
    refund_raid_attempts,
    reserve_raid_attempts,
    resolve_raid_turn,
    choose_raid_practice_legend_action,
)
from .stats import calculate_uma_stats
from .support_decks import deck_is_complete
from .unique_skills import get_unique_skill


def _condition_emoji(surface, distance_category):
    if str(surface).lower() == "dirt":
        return DIRT_EMOJI
    return {
        "sprint": SPRINT_EMOJI,
        "mile": MILE_EMOJI,
        "medium": MEDIUM_EMOJI,
        "long": LONG_EMOJI,
    }.get(str(distance_category).lower(), TURF_EMOJI)


def _progress_bar(position, distance, length=13):
    ratio = max(0.0, min(1.0, float(position) / max(1.0, float(distance))))
    filled = min(length, int(ratio * length))
    return "█" * filled + "░" * (length - filled)


def _racer_statuses(state, uma):
    statuses = []
    if uma.finished:
        statuses.append(f"{TROPHY_EMOJI} Finished")
    elif uma.stamina_remaining <= 0:
        statuses.append("Exhausted")
    if uma.rushed_turns > 0:
        statuses.append(f"{RUSHED_EMOJI} Rushed")
    if uma.stunned_turns > 0:
        statuses.append("Stunned")
    if state.turn_number == 1 and uma.late_start:
        statuses.append(f"{LATE_START_EMOJI} Late Start")
    return statuses


def _boss_theme(boss):
    theme = dict(boss.get("visual_theme") or {})
    return {
        "color": discord.Color(
            int(theme.get("color", discord.Color.red().value))
        ),
    }


def boss_embed(boss):
    race = boss["race"]
    condition_emoji = _condition_emoji(
        race["surface"],
        race.get("distance_category", "medium"),
    )
    mode_label = raid_mode_label(boss)
    clear_carats = raid_clear_carats(boss)
    first_bonus = raid_first_clear_bonus(boss)
    speaker = str(boss.get("dialogue_name") or boss["display_name"])
    expiry = raid_expiry_timestamp(boss)
    theme = _boss_theme(boss)
    embed = discord.Embed(
        title=(
            f"{condition_emoji} {mode_label} — "
            f"{boss['display_name']}"
        ),
        description=(
            f"**{speaker}:** "
            f"“{boss.get('intro_line', 'Bring me your strongest race.')}”\n\n"
            f"**Race:** {race['name']}\n"
            f"**Racetrack:** {race.get('venue') or 'Unknown'}\n"
            f"**Surface:** {race['surface'].title()}\n"
            f"**Distance:** {race['distance_meters']:,}m "
            f"({race.get('distance_category', 'medium').title()})\n"
            f"**Mood:** {_mood_emoji('great')}\n\n"
            f"**Unique Skill:** {boss['unique_skill']['name']}\n\n"
            f"Every clear: **{clear_carats:,} Carats**\n"
            f"First clear: **+{first_bonus:,} Carats**, "
            f"**{boss['unique_skill']['name']}**, and "
            f"**{boss['clear_title']['display_name']}**\n\n"
            f"**Time Remaining:** <t:{expiry}:R>"
        ),
        color=theme["color"],
    )
    stats = boss["stats"]
    aptitudes = boss["aptitudes"]
    embed.add_field(
        name="Stats",
        value=(
            f"{SPEED_EMOJI} Speed: **{stats['speed']:,}**\n"
            f"{STAMINA_EMOJI} Stamina: **{stats['stamina']:,}**\n"
            f"{POWER_EMOJI} Power: **{stats['power']:,}**\n"
            f"{GUTS_EMOJI} Guts: **{stats['guts']:,}**\n"
            f"{WIT_EMOJI} Wit: **{stats['wit']:,}**"
        ),
        inline=True,
    )
    embed.add_field(
        name="Aptitudes",
        value=(
            f"{TURF_EMOJI} Turf: **{aptitudes['turf']}**\n"
            f"{DIRT_EMOJI} Dirt: **{aptitudes['dirt']}**\n"
            f"{SPRINT_EMOJI} Sprint: **{aptitudes['sprint']}**\n"
            f"{MILE_EMOJI} Mile: **{aptitudes['mile']}**\n"
            f"{MEDIUM_EMOJI} Medium: **{aptitudes['medium']}**\n"
            f"{LONG_EMOJI} Long: **{aptitudes['long']}**"
        ),
        inline=True,
    )
    if raid_boss_image_path(boss):
        embed.set_thumbnail(url="attachment://raid_boss.png")
    return embed


def raid_party_ready_for_start(lobby):
    party_size = raid_party_size(lobby.boss)
    return (
        not lobby.information_only
        and len(lobby.members) == party_size
        and all(member["team_slot"] is not None for member in lobby.members)
    )


def raid_practice_ready_for_start(lobby):
    return (
        not lobby.information_only
        and bool(lobby.members)
        and all(
            member["team_slot"] is not None
            for member in lobby.members
        )
    )


def reset_raid_ready_check(lobby):
    lobby.confirmed.clear()

    if (
        lobby.start_timer_task is not None
        and not lobby.start_timer_task.done()
    ):
        lobby.start_timer_task.cancel()

    lobby.start_timer_task = None
async def start_raid_practice(lobby, interaction):
    if interaction.user.id != lobby.leader.id:
        await interaction.response.send_message(
            "❌ Only the party leader can start a Raid Practice.",
            ephemeral=True,
        )
        return

    if lobby.id not in ACTIVE_RAID_LOBBIES:
        await interaction.response.send_message(
            "❌ This Raid lobby is no longer active.",
            ephemeral=True,
        )
        return

    if not raid_practice_ready_for_start(lobby):
        await interaction.response.send_message(
            "❌ Every trainer currently in the party must choose "
            "a trainee before Raid Practice can begin.",
            ephemeral=True,
        )
        return

    reset_raid_ready_check(lobby)
    lobby.requests.clear()
    await interaction.response.defer()

    try:
        await begin_raid(
            lobby,
            practice_mode=True,
        )
    except ValueError as error:
        await interaction.followup.send(
            f"❌ Raid Practice could not start: {error}",
            ephemeral=True,
        )
        await refresh_lobby(lobby)

class RaidLobby:
    def __init__(self, leader, boss, *, information_only=False):
        self.id = uuid.uuid4().hex
        self.leader = leader
        self.boss = boss
        self.information_only = bool(information_only)
        self.members = (
            []
            if self.information_only
            else [
                {
                    "user_id": leader.id,
                    "user": leader,
                    "team_slot": None,
                }
            ]
        )
        self.requests = {}
        self.created = time.time()
        self.confirmed = set()
        self.message = None
        self.start_timer_task = None


class RaidTraineeSelect(discord.ui.Select):
    def __init__(self, lobby, user_id):
        self.lobby = lobby
        self.user_id = int(user_id)
        options = []
        for slot in range(1, 4):
            calculated = calculate_uma_stats(self.user_id, slot)
            if calculated and deck_is_complete(self.user_id, slot):
                options.append(
                    discord.SelectOption(
                        label=calculated["display_name"][:100],
                        value=str(slot),
                        description=f"Team Slot {slot}",
                    )
                )
        super().__init__(
            placeholder="Choose your Raid trainee",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "❌ This trainee selector belongs to another trainer.",
                ephemeral=True,
            )
            return

        member = next(
            (
                member
                for member in self.lobby.members
                if member["user_id"] == self.user_id
            ),
            None,
        )
        if member is None:
            await interaction.response.send_message(
                "❌ You are not in this Raid party.",
                ephemeral=True,
            )
            return
        member["team_slot"] = int(self.values[0])
        reset_raid_ready_check(self.lobby)
        await interaction.response.send_message(
            "✅ Raid trainee selected.",
            ephemeral=True,
        )
        await refresh_lobby(self.lobby)
        if raid_party_ready_for_start(self.lobby) and (
            self.lobby.start_timer_task is None or self.lobby.start_timer_task.done()
        ):
            self.lobby.start_timer_task = asyncio.create_task(start_timer(self.lobby))


class RaidTraineeView(discord.ui.View):
    def __init__(self, lobby, user_id):
        super().__init__(timeout=600)
        self.user_id = int(user_id)
        self.add_item(RaidTraineeSelect(lobby, user_id))

    async def interaction_check(self, interaction):
        if interaction.user.id == self.user_id:
            return True
        await interaction.response.send_message(
            "❌ This trainee selector belongs to another trainer.",
            ephemeral=True,
        )
        return False


class RaidApprovalView(discord.ui.View):
    def __init__(self, lobby, requester):
        super().__init__(timeout=600)
        self.lobby = lobby
        self.requester = requester

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.success)
    async def accept(self, interaction, button):
        if self.lobby.id not in ACTIVE_RAID_LOBBIES:
            await interaction.response.edit_message(
                content="❌ That Raid lobby is no longer active.",
                view=None,
            )
            return
        if interaction.user.id != self.lobby.leader.id:
            await interaction.response.send_message(
                "❌ Only the party leader can approve requests.",
                ephemeral=True,
            )
            return
        if self.lobby.information_only:
            await interaction.response.send_message(
                "❌ This is an information-only Raid window.",
                ephemeral=True,
            )
            return
        if len(self.lobby.members) >= raid_party_size(self.lobby.boss):
            await interaction.response.send_message(
                "❌ The Raid party is full.",
                ephemeral=True,
            )
            return
        if get_attempts_used(self.requester.id) >= 1:
            await interaction.response.send_message(
                "❌ That trainer no longer has a Raid attempt available.",
                ephemeral=True,
            )
            return
        if any(member["user_id"] == self.requester.id for member in self.lobby.members):
            await interaction.response.edit_message(
                content="✅ That trainer is already in the party.",
                view=None,
            )
            return
        self.lobby.members.append(
            {
                "user_id": self.requester.id,
                "user": self.requester,
                "team_slot": None,
            }
        )
        self.lobby.requests.pop(self.requester.id, None)
        await interaction.response.edit_message(
            content=f"✅ Accepted {self.requester.display_name}.",
            view=None,
        )
        await refresh_lobby(self.lobby)

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.danger)
    async def decline(self, interaction, button):
        if self.lobby.id not in ACTIVE_RAID_LOBBIES:
            await interaction.response.edit_message(
                content="❌ That Raid lobby is no longer active.",
                view=None,
            )
            return
        if interaction.user.id != self.lobby.leader.id:
            await interaction.response.send_message(
                "❌ Only the party leader can decline requests.",
                ephemeral=True,
            )
            return
        self.lobby.requests.pop(self.requester.id, None)
        await interaction.response.edit_message(content="Declined.", view=None)


class RaidLobbyView(discord.ui.View):
    def __init__(self, lobby):
        super().__init__(timeout=600)
        self.lobby = lobby
        self.start_practice.disabled = not raid_practice_ready_for_start(lobby)
        if lobby.information_only:
            self.join.disabled = True
            self.choose.disabled = True
            self.start_practice.disabled = True

    @discord.ui.button(
        label="Request to Join",
        style=discord.ButtonStyle.primary,
    )
    async def join(self, interaction, button):
        if self.lobby.information_only:
            await interaction.response.send_message(
                "❌ You have no Raid attempt available today.",
                ephemeral=True,
            )
            return
        if any(
            member["user_id"] == interaction.user.id for member in self.lobby.members
        ):
            await interaction.response.send_message(
                "✅ You are already in this party.",
                ephemeral=True,
            )
            return
        if interaction.user.id in self.lobby.requests:
            await interaction.response.send_message(
                "✅ Your join request is already pending.",
                ephemeral=True,
            )
            return
        if len(self.lobby.members) >= raid_party_size(self.lobby.boss):
            await interaction.response.send_message(
                "❌ The Raid party is full.",
                ephemeral=True,
            )
            return
        if get_attempts_used(interaction.user.id) >= 1:
            await interaction.response.send_message(
                "❌ Your Raid attempt was already used today.",
                ephemeral=True,
            )
            return
        self.lobby.requests[interaction.user.id] = interaction.user
        await interaction.response.send_message(
            "✅ Join request sent to the party leader.",
            ephemeral=True,
        )
        try:
            await self.lobby.leader.send(
                f"{RUN_EMOJI} **{interaction.user.display_name}** "
                f"requested to join the {raid_mode_label(self.lobby.boss)}.",
                view=RaidApprovalView(self.lobby, interaction.user),
            )
        except discord.HTTPException:
            self.lobby.requests.pop(interaction.user.id, None)

    @discord.ui.button(
        label="Choose Trainee",
        style=discord.ButtonStyle.secondary,
    )
    async def choose(self, interaction, button):
        if self.lobby.information_only:
            await interaction.response.send_message(
                "❌ You have no Raid attempt available today.",
                ephemeral=True,
            )
            return
        if not any(
            member["user_id"] == interaction.user.id for member in self.lobby.members
        ):
            await interaction.response.send_message(
                "❌ The party leader must accept you first.",
                ephemeral=True,
            )
            return

        # Calculating all three builds and checking their support decks can
        # exceed Discord's interaction acknowledgement window.
        # ``thinking=True`` forces a new ephemeral response. Without it, a
        # component defer becomes a public message update and editing the
        # original response replaces the shared Raid lobby.
        await interaction.response.defer(
            ephemeral=True,
            thinking=True,
        )

        ready_slots = [
            slot
            for slot in range(1, 4)
            if calculate_uma_stats(interaction.user.id, slot)
            and deck_is_complete(interaction.user.id, slot)
        ]
        if not ready_slots:
            await interaction.edit_original_response(
                content=(
                    "❌ A Raid entrant needs an equipped trainee with "
                    "all six support cards equipped."
                ),
                view=None,
            )
            return

        await interaction.edit_original_response(
            content="Choose your Raid trainee:",
            view=RaidTraineeView(self.lobby, interaction.user.id),
        )

    @discord.ui.button(
        label="Start Practice",
        style=discord.ButtonStyle.secondary,
    )
    async def start_practice(self, interaction, button):
        await start_raid_practice(
            self.lobby,
            interaction,
        )

    @discord.ui.button(
        label="Exit",
        style=discord.ButtonStyle.danger,
    )
    async def exit(self, interaction, button):
        member = next(
            (
                member
                for member in self.lobby.members
                if member["user_id"] == interaction.user.id
            ),
            None,
        )

        if member is None:
            await interaction.response.send_message(
                "❌ You are not in this Raid party.",
                ephemeral=True,
            )
            return

        reset_raid_ready_check(self.lobby)

        if interaction.user.id == self.lobby.leader.id:
            ACTIVE_RAID_LOBBIES.pop(self.lobby.id, None)

            await interaction.response.defer()
            await interaction.edit_original_response(
                content=(
                    "❌ The Raid party was disbanded by its leader. "
                    "No Raid attempts were consumed."
                ),
                embed=lobby_embed(self.lobby),
                view=None,
            )
            return

        self.lobby.members.remove(member)

        await interaction.response.send_message(
            "✅ You left the Raid party.",
            ephemeral=True,
        )
        await refresh_lobby(self.lobby)


class RaidReadyView(discord.ui.View):
    def __init__(self, lobby):
        super().__init__(timeout=60)
        self.lobby = lobby
        self.start_practice.disabled = not raid_practice_ready_for_start(lobby)

    @discord.ui.button(
        label="Ready",
        style=discord.ButtonStyle.success,
    )
    async def ready(self, interaction, button):
        if not any(
            member["user_id"] == interaction.user.id
            for member in self.lobby.members
        ):
            await interaction.response.send_message(
                "❌ You are not in this Raid party.",
                ephemeral=True,
            )
            return
        if not raid_party_ready_for_start(self.lobby):
            await interaction.response.send_message(
                f"❌ All {raid_party_size(self.lobby.boss)} trainers must "
                "choose a trainee first.",
                ephemeral=True,
            )
            return
        if interaction.user.id in self.lobby.confirmed:
            await interaction.response.send_message(
                "✅ You already pressed Ready.",
                ephemeral=True,
            )
            return
        self.lobby.confirmed.add(interaction.user.id)
        party_size = raid_party_size(self.lobby.boss)
        await interaction.response.send_message(
            f"✅ Ready ({len(self.lobby.confirmed)}/{party_size}).",
            ephemeral=True,
        )
        await refresh_lobby(self.lobby)
        if len(self.lobby.confirmed) == party_size:
            try:
                await begin_raid(self.lobby)
            except ValueError as error:
                reset_raid_ready_check(self.lobby)
                await interaction.followup.send(
                    f"❌ The Raid could not start: {error}",
                    ephemeral=True,
                )
                await refresh_lobby(self.lobby)

    @discord.ui.button(
        label="Start Practice",
        style=discord.ButtonStyle.secondary,
    )
    async def start_practice(self, interaction, button):
        await start_raid_practice(
            self.lobby,
            interaction,
        )

    @discord.ui.button(
        label="Exit",
        style=discord.ButtonStyle.danger,
    )
    async def exit(self, interaction, button):
        member = next(
            (
                member
                for member in self.lobby.members
                if member["user_id"] == interaction.user.id
            ),
            None,
        )
        if member is None:
            await interaction.response.send_message(
                "❌ You are not in this Raid party.",
                ephemeral=True,
            )
            return
        reset_raid_ready_check(self.lobby)
        if interaction.user.id == self.lobby.leader.id:
            ACTIVE_RAID_LOBBIES.pop(self.lobby.id, None)
            await interaction.response.defer()
            await interaction.edit_original_response(
                content=(
                    "❌ The Raid party was disbanded by its leader. "
                    "No Raid attempts were consumed."
                ),
                embed=lobby_embed(self.lobby),
                view=None,
            )
            return
        self.lobby.members.remove(member)
        await interaction.response.send_message(
            "✅ You left the Raid party. The Ready check was cancelled.",
            ephemeral=True,
        )
        await refresh_lobby(self.lobby)


def lobby_embed(lobby):
    embed = boss_embed(lobby.boss)
    if lobby.information_only:
        embed.add_field(
            name="Attempt Status",
            value=(
                f"You already used today's {raid_mode_label(lobby.boss)} attempt. "
                "The Raid information remains available, but joining "
                "and starting are disabled."
            ),
            inline=False,
        )
        embed.add_field(
            name="Raid Practice",
            value=(
                "The party leader may start a no-reward practice once every "
                "accepted trainer has selected a trainee. Empty positions are "
                "filled by distinct Daily Legends with at least B aptitude "
                "for this race. Practice consumes no Raid attempts and grants "
                "no rewards or clear progress."
            ),
            inline=False,
        )
        return embed
    lines = []
    party_size = raid_party_size(lobby.boss)
    for index in range(party_size):
        if index >= len(lobby.members):
            lines.append(f"**{index + 1}. Empty**")
            continue
        member = lobby.members[index]
        trainee_name = "Not selected"
        if member["team_slot"]:
            calculated = calculate_uma_stats(
                member["user_id"],
                member["team_slot"],
            )
            if calculated:
                trainee_name = calculated["display_name"]
        lines.append(f"**{index + 1}. {member['user'].display_name}** — {trainee_name}")
    embed.add_field(name="Raid Party", value="\n".join(lines), inline=False)
    if raid_party_ready_for_start(lobby):
        embed.add_field(
            name="Ready Check",
            value=(
                "Everyone must press **Ready** within 1 minute. "
                f"**{len(lobby.confirmed)}/{party_size}** ready."
            ),
            inline=False,
        )
    return embed


async def refresh_lobby(lobby):
    if not lobby.message:
        return
    try:
        view = (
            RaidReadyView(lobby)
            if raid_party_ready_for_start(lobby)
            else RaidLobbyView(lobby)
        )
        await lobby.message.edit(embed=lobby_embed(lobby), view=view)
    except discord.HTTPException:
        return


async def start_timer(lobby):
    try:
        await refresh_lobby(lobby)
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        return
    if lobby.id not in ACTIVE_RAID_LOBBIES:
        return
    if not raid_party_ready_for_start(lobby):
        return
    if len(lobby.confirmed) < raid_party_size(lobby.boss):
        try:
            await lobby.message.edit(
                content=(
                    "❌ Ready check expired. No attempts were consumed."
                ),
                view=None,
            )
        except discord.HTTPException:
            pass
        ACTIVE_RAID_LOBBIES.pop(lobby.id, None)


class RaidRaceSession:
    def __init__(
        self,
        lobby,
        state,
        *,
        practice_mode=False,
    ):
        self.lobby = lobby
        self.state = state
        self.practice_mode = bool(practice_mode)
        self.actions = {}
        self.message = None
        self.timer_generation = 0
        self.resolving = False
        self.resolve_lock = asyncio.Lock()
        self.encounter = None
        # A simulation is opt-in for every human party member. Votes are
        # intentionally in-memory because a race session cannot survive a
        # restart and an unfinished attempt is recovered by the existing
        # reservation flow.
        self.simulation_voters = set()

        for slot, uma in enumerate(self.state.teams[1], 1):
            if slot <= len(self.lobby.members):
                member_entry = self.lobby.members[slot - 1]
                member = member_entry["user"]
                member_id = int(
                    member_entry.get(
                        "user_id",
                        getattr(member, "id", 0),
                    )
                )
                uma._trainer_name = get_club_trainer_name(
                    member_id,
                    member.display_name,
                )
            else:
                uma._trainer_name = "Tracen Academy"

        self.state.teams[2][0]._trainer_name = str(
            self.lobby.boss.get("trainer_name")
            or "Tracen Academy"
        )
        self.recent_events = [
            event.get("message", "")
            for event in state.event_log
            if event.get("message")
        ][-8:]

    def participant_for_user(self, user_id):
        return next(
            (
                (slot, member)
                for slot, member in enumerate(self.lobby.members, 1)
                if member["user_id"] == int(user_id)
            ),
            (None, None),
        )

    def simulation_participant_ids(self):
        return {
            int(member["user_id"])
            for member in self.lobby.members
        }

    def simulation_vote_count(self):
        return len(self.simulation_voters & self.simulation_participant_ids())

    def toggle_simulation_vote(self, user_id):
        """Toggle one participant's consent to simulate the remaining race."""
        user_id = int(user_id)
        participant_ids = self.simulation_participant_ids()
        if user_id not in participant_ids:
            raise ValueError("Only Raid participants can vote to simulate.")
        if user_id in self.simulation_voters:
            self.simulation_voters.remove(user_id)
            voted = False
        else:
            self.simulation_voters.add(user_id)
            voted = True
        all_agree = participant_ids.issubset(self.simulation_voters)
        return {
            "voted": voted,
            "all_agree": all_agree,
            "votes": self.simulation_vote_count(),
            "participants": len(participant_ids),
        }

    @staticmethod
    def simulated_action_for(uma):
        """Use a safe, predictable default for a fast-forwarded racer."""
        stamina_maximum = max(1.0, float(uma.stamina_maximum))
        return {
            "action_type": (
                "recover"
                if float(uma.stamina_remaining) <= stamina_maximum * 0.25
                else "run"
            )
        }

    def ally_label(self, team_slot):
        team_slot = int(team_slot)

        if team_slot <= len(self.lobby.members):
            return self.lobby.members[team_slot - 1]["user"].display_name

        return "Daily Legend"


    def human_actions_submitted(self):
        human_slots = set(range(1, len(self.lobby.members) + 1))
        return sum(
            1
            for team_slot in self.actions
            if team_slot in human_slots
        )


    def add_practice_legend_actions(self):
        if not self.practice_mode:
            return

        for uma in self.state.teams[1]:
            team_slot = int(uma.team_slot)

            if team_slot in self.actions:
                continue

            if not getattr(uma, "_raid_practice_legend", False):
                continue

            self.actions[team_slot] = (
                choose_raid_practice_legend_action(
                    self.state,
                    uma,
                )
            )

    def reveal_boss_identity(self):
        reveal_name = str(
            self.lobby.boss.get("reveal_name") or ""
        ).strip()
        if not reveal_name:
            return False
        self.state.teams[2][0].display_name = reveal_name

        reveal_artwork = str(
            self.lobby.boss.get("reveal_artwork") or ""
        ).strip()
        if reveal_artwork:
            original_artwork = self.lobby.boss.get("artwork")
            self.lobby.boss["artwork"] = reveal_artwork
            if raid_boss_image_path(self.lobby.boss) is None:
                self.lobby.boss["artwork"] = original_artwork
        return True

    def build_public_embed(self):
        conditions = self.state.conditions
        distance = float(conditions.distance_meters)
        category = str(conditions.distance_category).replace("_", " ").title()
        surface = str(conditions.surface).replace("_", " ").title()
        condition_emoji = _condition_emoji(surface, category)
        thresholds = ", ".join(
            str(stat).replace("_", " ").title() for stat in conditions.bonus_stats
        )
        revealed = bool(
            self.state.completed
            and self.state.winner_team == 1
            and self.lobby.boss.get("reveal_name")
        )
        if revealed:
            boss_name = str(self.lobby.boss["reveal_name"])
            boss_line = str(
                self.lobby.boss.get("reveal_status_line")
                or "The vision has faded, and the present has returned."
            )
        else:
            boss_name = self.lobby.boss.get(
                "dialogue_name",
                self.lobby.boss.get(
                    "display_name",
                    self.state.teams[2][0].display_name,
                ),
            )
            boss_line = self.lobby.boss.get(
                "intro_line",
                "Bring me your strongest race.",
            )
        theme = _boss_theme(self.lobby.boss)
        embed = discord.Embed(
            title=(
                f"{condition_emoji} "
                f"{self.lobby.boss['race']['name']}"
            ),
            description=(
                f"**{boss_name}:** "
                f"“{boss_line}”\n\n"
                f"**Race:** {self.lobby.boss['race']['name']}\n"
                f"**Racetrack:** {conditions.venue or 'Unknown'}\n"
                f"**Turn:** {self.state.turn_number}\n"
                f"**Surface:** {surface}\n"
                f"**Distance:** {distance:,.0f}m ({category})\n"
                + (
                    "**Practice Mode:** No attempts or rewards\n"
                    if self.practice_mode
                    else (
                        "**Raid Attempts:** 1 per participant, "
                        "consumed at race start\n"
                    )
                )
                + f"**Stat Thresholds:** {thresholds or 'None'}"
            ),
            color=(
                discord.Color.green()
                if self.state.completed and self.state.winner_team == 1
                else theme["color"]
            ),
        )
        if (
            not self.state.completed
            and raid_boss_image_path(self.lobby.boss)
        ):
            embed.set_thumbnail(url="attachment://raid_boss.png")
        for slot, uma in enumerate(self.state.teams[1], 1):
            ally_label = self.ally_label(slot)
            displayed_position = min(float(uma.position), distance)
            statuses = _racer_statuses(self.state, uma)
            status_text = "\n" + " • ".join(statuses) if statuses else ""
            embed.add_field(
                name=ally_label,
                value=(
                    f"**{uma.display_name}** {_mood_emoji(uma.mood)}\n"
                    f"{STAMINA_EMOJI} Stamina: "
                    f"**{max(0.0, uma.stamina_remaining):,.1f}/"
                    f"{max(0.0, uma.stamina_maximum):,.1f}**\n"
                    f"`{_progress_bar(displayed_position, distance)}` "
                    f"{displayed_position:,.1f}/{distance:,.0f}m"
                    f"{status_text}"
                ),
                inline=False,
            )
        boss = self.state.teams[2][0]
        boss_position = min(float(boss.position), distance)
        boss_statuses = _racer_statuses(self.state, boss)
        boss_status_text = "\n" + " • ".join(boss_statuses) if boss_statuses else ""
        embed.add_field(
            name=raid_mode_label(self.lobby.boss),
            value=(
                f"**{boss.display_name}** {_mood_emoji(boss.mood)}\n"
                f"`{_progress_bar(boss_position, distance)}` "
                f"{boss_position:,.1f}/{distance:,.0f}m"
                f"{boss_status_text}"
            ),
            inline=False,
        )
        if self.recent_events:
            embed.add_field(
                name="Latest Turn",
                value="\n".join(f"• {event}" for event in self.recent_events)[:1024],
                inline=False,
            )
        if self.state.completed:
            results_table = format_race_results(self.state)
            results_header = format_race_results_header(self.state)
            if results_table:
                embed.add_field(
                    name=f"Final Results\n{results_header}",
                    value=results_table,
                    inline=False,
                )
            embed.set_footer(text="Raid completed")
        else:
            footer = (
                f"Actions submitted: {self.human_actions_submitted()}/"
                f"{len(self.lobby.members)} • Simulation votes: "
                f"{self.simulation_vote_count()}/{len(self.lobby.members)} "
                "• Choose your action below."
            )
            if self.practice_mode and len(self.lobby.members) < raid_party_size(self.lobby.boss):
                footer += " Daily Legend allies act automatically."
            embed.set_footer(text=footer)
        return embed

    def build_private_embed(self, user_id):
        slot, _ = self.participant_for_user(user_id)
        distance = float(self.state.conditions.distance_meters)
        theme = _boss_theme(self.lobby.boss)
        embed = discord.Embed(
            title=(
                f"{RUN_EMOJI} Turn "
                f"{self.state.turn_number} • Select Action"
            ),
            description=(
                "Choose one action for your trainee. Your allied trainers' "
                "current race information is shown below."
            ),
            color=theme["color"],
        )
        for ally_slot, uma in enumerate(self.state.teams[1], 1):
            displayed_position = min(float(uma.position), distance)
            statuses = _racer_statuses(self.state, uma)
            status_text = "\n" + " • ".join(statuses) if statuses else ""
            label = self.ally_label(ally_slot)
            if ally_slot == slot:
                label += " (You)"
            embed.add_field(
                name=label,
                value=(
                    f"**{uma.display_name}** {_mood_emoji(uma.mood)}\n"
                    f"{STAMINA_EMOJI} "
                    f"{max(0.0, uma.stamina_remaining):,.1f}/"
                    f"{max(0.0, uma.stamina_maximum):,.1f}\n"
                    f"`{_progress_bar(displayed_position, distance)}` "
                    f"{displayed_position:,.1f}/{distance:,.0f}m"
                    f"{status_text}"
                ),
                inline=False,
            )
        private_events = self.state.private_event_logs.get(int(user_id), [])
        messages = [
            event.get("message", "") for event in private_events if event.get("message")
        ][-6:]
        if messages:
            embed.add_field(
                name="Your Latest Race Log",
                value="\n".join(f"• {message}" for message in messages)[:1024],
                inline=False,
            )
        embed.set_footer(text="Only you can see this action window.")
        return embed

    def push_available(self, team_slot):
        player = self.state.teams[1][int(team_slot) - 1]
        boss = self.state.teams[2][0]
        return is_push_target_eligible(
            attacker=player,
            defender=boss,
            turn_number=self.state.turn_number,
        )

    async def submit(self, interaction, action, *, expected_turn):
        slot, member = self.participant_for_user(interaction.user.id)
        if member is None:
            await interaction.response.send_message(
                "❌ Only Raid participants can submit actions.",
                ephemeral=True,
            )
            return
        if self.state.completed:
            await interaction.response.send_message(
                "❌ This Raid has already ended.",
                ephemeral=True,
            )
            return
        if int(expected_turn) != int(self.state.turn_number):
            await interaction.response.send_message(
                "❌ This action window is from an earlier turn. "
                "Open the current action window from the Raid message.",
                ephemeral=True,
            )
            return
        if self.resolving:
            await interaction.response.send_message(
                "⏳ This turn is already resolving.",
                ephemeral=True,
            )
            return
        if slot in self.actions:
            await interaction.response.send_message(
                f"✅ You already submitted an action for "
                f"Turn {self.state.turn_number}.",
                ephemeral=True,
            )
            return
        action_type = str(action.get("action_type", "")).lower()
        if action_type == "push":
            if any(
                submitted.get("action_type") == "push"
                for submitted in self.actions.values()
            ):
                await interaction.response.send_message(
                    "❌ One of your teammates already chose Push this turn.",
                    ephemeral=True,
                )
                return
            if not self.push_available(slot):
                await interaction.response.send_message(
                    "❌ The Raid Boss is not currently an eligible Push target.",
                    ephemeral=True,
                )
                return
        if action_type == "unique" and not player_unique_skill_available(
            self.state,
            slot,
        ):
            await interaction.response.send_message(
                "❌ That active unique skill is not available right now.",
                ephemeral=True,
            )
            return
        # A valid manually selected action starts a new consent decision.
        # A duplicate or rejected click must not silently withdraw another
        # participant's pending simulation vote.
        self.simulation_voters.clear()
        self.actions[slot] = dict(action)
        human_total = len(self.lobby.members)
        human_submitted = self.human_actions_submitted()
        waiting = human_total - human_submitted
        await interaction.response.edit_message(
            content=(
                f"✅ Action submitted for Turn {self.state.turn_number}."
                + (
                    f"\nWaiting for {waiting} teammate{'s' if waiting != 1 else ''}."
                    if waiting
                    else "\nAll actions are in. Resolving the turn..."
                )
            ),
            embed=None,
            view=None,
        )
        await self.refresh_public_message()
        if waiting == 0:
            self.add_practice_legend_actions()
            self.timer_generation += 1
            await self.resolve()

    async def refresh_public_message(self):
        if not self.message:
            return
        try:
            await self.message.edit(
                embed=self.build_public_embed(),
                view=None if self.state.completed else RaidPublicView(self),
            )
        except discord.HTTPException:
            return

    async def _show_skill_presentations(self, presentations):
        if not self.message:
            return
        for presentation in presentations:
            color = discord.Color(
                int(
                    presentation.get(
                        "color",
                        _boss_theme(self.lobby.boss)["color"].value,
                    )
                )
            )
            activation_message = await self.message.channel.send(
                embed=discord.Embed(
                    title=presentation["title"],
                    description=presentation["description"],
                    color=color,
                ),
                delete_after=3 if presentation.get("rapid") else None,
            )
            if presentation.get("rapid"):
                await asyncio.sleep(float(presentation.get("delay", 0.15)))
                continue
            await asyncio.sleep(3)
            try:
                await activation_message.delete()
            except discord.HTTPException:
                pass

    async def _announce_turn(self):
        if not self.message:
            return
        await self.message.channel.send(
            f"{RUN_EMOJI} **Turn {self.state.turn_number} begins!**",
            delete_after=3,
        )

    async def _complete_race(self):
        """Finish one completed Raid through the normal rewards path."""
        won = raid_won(self.state)
        if not self.practice_mode and not won:
            complete_raid_attempts(self.lobby.id)
        if won:
            self.reveal_boss_identity()
        text = (
            f"{TROPHY_EMOJI} **RAID CLEARED!**"
            if won
            else f"**The {raid_mode_label(self.lobby.boss)} won.**"
        )
        if won and not self.practice_mode:
            rewards = grant_raid_rewards(
                self.lobby.members,
                self.lobby.boss,
                session_id=self.lobby.id,
            )
            text += "\n" + "\n".join(
                (
                    f"<@{reward['user_id']}>: "
                    f"**{reward['carats']:,} Carats**"
                    + (
                        " + first-clear rewards!"
                        if reward["first_clear"]
                        else ""
                    )
                )
                for reward in rewards
            )
        if self.practice_mode:
            text += (
                "\n\n**Raid Practice:** No attempts were consumed and "
                "no Carats, items, titles, clear records, or first-clear "
                "rewards were granted."
            )
        winning_trainee_card_id = None
        if won:
            winning_uma = next(
                (
                    uma
                    for uma in self.state.teams.get(1, [])
                    if uma.team_slot == self.state.winning_uma_slot
                ),
                None,
            )
            if winning_uma is not None:
                winning_trainee_card_id = winning_uma.trainee_card_id
        outcome_dialogue = raid_result_dialogue(
            self.lobby.boss,
            won,
            self.encounter,
            winning_trainee_card_id,
        )
        if outcome_dialogue:
            text += "\n\n" + "\n".join(
                f"**{speaker}:** “{line}”"
                for speaker, line in outcome_dialogue
            )
        if self.message:
            boss_art = raid_boss_image_path(self.lobby.boss)
            attachments = []
            if boss_art:
                attachments.append(
                    discord.File(
                        str(boss_art),
                        filename="raid_boss.png",
                    )
                )
            await self.message.edit(
                content=text,
                embed=self.build_public_embed(),
                attachments=attachments,
                view=None,
            )
        ACTIVE_RAID_RACES.pop(self.lobby.id, None)

    async def simulate_remaining(self):
        """Resolve every remaining Raid turn after unanimous consent."""
        async with self.resolve_lock:
            if self.resolving or self.state.completed:
                return False
            participant_ids = self.simulation_participant_ids()
            if not participant_ids.issubset(self.simulation_voters):
                return False
            self.resolving = True
            self.timer_generation += 1
            self.simulation_voters.clear()
            start_turn = int(self.state.turn_number)
            simulated_turns = 0
            try:
                while not self.state.completed:
                    self.actions = {
                        int(uma.team_slot): self.simulated_action_for(uma)
                        for uma in self.state.teams[1]
                        if int(uma.team_slot) <= len(self.lobby.members)
                    }
                    self.add_practice_legend_actions()
                    resolve_raid_turn(
                        self.state,
                        self.lobby.boss,
                        self.actions,
                    )
                    self.actions = {}
                    self.recent_events = [
                        event.get("message", "")
                        for event in self.state.event_log
                        if event.get("message")
                    ][-8:]
                    simulated_turns += 1
                    if simulated_turns > 200:
                        raise RuntimeError("Raid simulation exceeded 200 turns.")
                await self._complete_race()
                if self.message:
                    await self.message.channel.send(
                        f"⏩ Simulated the remaining {simulated_turns} turn"
                        f"{'s' if simulated_turns != 1 else ''} "
                        f"from Turn {start_turn}.",
                    )
                return True
            except Exception as error:
                if self.state.completed:
                    restored = 0 if self.practice_mode else refund_raid_attempts(self.lobby.id)
                    outcome = (
                        "Attempts restored because rewards could not be saved."
                        if restored else "No additional attempts were refunded."
                    )
                    ACTIVE_RAID_RACES.pop(self.lobby.id, None)
                    print(
                        "[RAID SIMULATION COMPLETION ERROR] "
                        f"{type(error).__name__}: {error}"
                    )
                    if self.message:
                        try:
                            await self.message.edit(
                                content=(
                                    "❌ The Raid completed, but its simulation "
                                    "display or rewards hit an internal error. "
                                    + outcome
                                ),
                                embed=self.build_public_embed(),
                                view=None,
                            )
                        except discord.HTTPException:
                            pass
                else:
                    await self.abort(
                        "The Raid simulation was interrupted. Every party "
                        "member's attempt was restored.",
                        error=error,
                    )
                return False
            finally:
                self.resolving = False

    async def resolve(self):
        async with self.resolve_lock:
            if self.resolving or self.state.completed:
                return
            self.resolving = True
            try:
                self.simulation_voters.clear()
                self.add_practice_legend_actions()
                result = resolve_raid_turn(
                    self.state,
                    self.lobby.boss,
                    self.actions,
                )
                self.actions = {}
                self.recent_events = [
                    event.get("message", "")
                    for event in self.state.event_log
                    if event.get("message")
                ][-8:]
                await self._show_skill_presentations(
                    result.get("skill_presentations", [])
                )
                if self.state.completed:
                    await self._complete_race()
                    return
                await self.refresh_public_message()
                await self._announce_turn()
                self.timer_generation += 1
                asyncio.create_task(self.timer(self.timer_generation))
            except Exception as error:
                if self.state.completed:
                    restored = 0 if self.practice_mode else refund_raid_attempts(self.lobby.id)
                    outcome = (
                        "Attempts restored because rewards could not be saved."
                        if restored else "No additional attempts were refunded."
                    )
                    ACTIVE_RAID_RACES.pop(self.lobby.id, None)
                    print(f"[RAID COMPLETION ERROR] {type(error).__name__}: {error}")
                    if self.message:
                        try:
                            await self.message.edit(
                                content=(
                                    "❌ The Raid finished, but its completion "
                                    "message or rewards hit an internal error. "
                                    + outcome
                                ),
                                embed=self.build_public_embed(),
                                view=None,
                            )
                        except discord.HTTPException:
                            pass
                else:
                    await self.abort(
                        "The Raid was interrupted by an internal error. "
                        "Every party member's attempt was restored.",
                        error=error,
                    )
            finally:
                self.resolving = False

    async def abort(self, message, *, error=None):
        if not self.practice_mode:
            refund_raid_attempts(self.lobby.id)
        ACTIVE_RAID_RACES.pop(self.lobby.id, None)
        self.timer_generation += 1
        if error is not None:
            print(f"[RAID ERROR] {type(error).__name__}: {error}")
        if self.message:
            try:
                await self.message.edit(
                    content=f"❌ {message}",
                    embed=self.build_public_embed(),
                    view=None,
                )
            except discord.HTTPException:
                pass

    async def timer(self, generation):
        await asyncio.sleep(30)
        if (
            generation != self.timer_generation
            or self.state.completed
            or self.resolving
        ):
            return
        for slot in range(1, len(self.lobby.members) + 1):
            if slot not in self.actions:
                self.actions[slot] = {"action_type": random.choice(["run", "recover"])}
        self.add_practice_legend_actions()
        await self.resolve()


class RaidPrivateActionView(discord.ui.View):
    def __init__(self, session, owner_id, team_slot):
        super().__init__(timeout=120)
        self.session = session
        self.owner_id = int(owner_id)
        self.team_slot = int(team_slot)
        self.turn_number = int(session.state.turn_number)
        self.push.disabled = not session.push_available(team_slot)
        uma = session.state.teams[1][team_slot - 1]
        skill_ids = tuple(getattr(uma, "_held_unique_skill_ids", ()) or ())
        if not skill_ids:
            skill_ids = (getattr(uma, "_held_unique_skill_id", None),)
        definitions = [
            definition
            for skill_id in skill_ids
            if player_unique_skill_available(session.state, team_slot, skill_id)
            and (definition := get_unique_skill(skill_id)) is not None
        ]
        if any(definition.metadata.get("run_replacement") for definition in definitions):
            self.remove_item(self.run)
        for definition in definitions:
            run_replacement = bool(definition.metadata.get("run_replacement"))
            unique_button = discord.ui.Button(
                label=definition.name[:80], emoji="✨",
                style=(discord.ButtonStyle.success if run_replacement else discord.ButtonStyle.secondary),
                row=0 if run_replacement else 1,
            )

            async def unique_callback(interaction, skill_id=definition.skill_id):
                await self.session.submit(
                    interaction,
                    {"action_type": "unique", "skill_id": skill_id},
                    expected_turn=self.turn_number,
                )

            unique_button.callback = unique_callback
            self.add_item(unique_button)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "❌ This private Raid action window belongs to another trainer.",
            ephemeral=True,
        )
        return False

    @discord.ui.button(
        label="Run",
        emoji=RUN_EMOJI,
        style=discord.ButtonStyle.success,
    )
    async def run(self, interaction, button):
        await self.session.submit(
            interaction,
            {"action_type": "run"},
            expected_turn=self.turn_number,
        )

    @discord.ui.button(
        label="Recover",
        emoji=RECOVER_EMOJI,
        style=discord.ButtonStyle.primary,
    )
    async def recover(self, interaction, button):
        await self.session.submit(
            interaction,
            {"action_type": "recover"},
            expected_turn=self.turn_number,
        )

    @discord.ui.button(
        label="Push Boss",
        emoji=PUSH_EMOJI,
        style=discord.ButtonStyle.danger,
    )
    async def push(self, interaction, button):
        await self.session.submit(
            interaction,
            {
                "action_type": "push",
                "target_team": 2,
                "target_slot": 1,
            },
            expected_turn=self.turn_number,
        )


class RaidPublicView(discord.ui.View):
    def __init__(self, session):
        super().__init__(timeout=None)
        self.session = session
        participants = len(session.lobby.members)
        self.simulate_rest.label = (
            f"Simulate Rest ({session.simulation_vote_count()}/{participants})"
        )
        self.simulate_rest.disabled = bool(
            session.state.completed or session.resolving
        )

    @discord.ui.button(
        label="Select Action",
        emoji=RUN_EMOJI,
        style=discord.ButtonStyle.primary,
    )
    async def select_action(self, interaction, button):
        slot, member = self.session.participant_for_user(interaction.user.id)
        if member is None:
            await interaction.response.send_message(
                "❌ Only Raid participants can select actions.",
                ephemeral=True,
            )
            return
        if self.session.state.completed:
            await interaction.response.send_message(
                "❌ This Raid has already ended.",
                ephemeral=True,
            )
            return
        if self.session.resolving:
            await interaction.response.send_message(
                "⏳ This Raid is already resolving.",
                ephemeral=True,
            )
            return
        if slot in self.session.actions:
            await interaction.response.send_message(
                f"✅ You already submitted an action for "
                f"Turn {self.session.state.turn_number}.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            (
                f"{RUN_EMOJI} **Choose an action for "
                f"Turn {self.session.state.turn_number}.**"
            ),
            view=RaidPrivateActionView(
                self.session,
                interaction.user.id,
                slot,
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Simulate Rest",
        emoji="⏩",
        style=discord.ButtonStyle.secondary,
    )
    async def simulate_rest(self, interaction, button):
        """Toggle one participant's unanimous-consent fast-forward vote."""
        _slot, member = self.session.participant_for_user(interaction.user.id)
        if member is None:
            await interaction.response.send_message(
                "❌ Only Raid participants can vote to simulate.",
                ephemeral=True,
            )
            return
        if self.session.state.completed:
            await interaction.response.send_message(
                "❌ This Raid has already ended.",
                ephemeral=True,
            )
            return
        if self.session.resolving:
            await interaction.response.send_message(
                "⏳ This Raid is already resolving.",
                ephemeral=True,
            )
            return

        vote = self.session.toggle_simulation_vote(interaction.user.id)
        if vote["all_agree"]:
            await interaction.response.send_message(
                "⏩ All participants agreed. Simulating the rest of the race now.",
                ephemeral=True,
            )
            await self.session.simulate_remaining()
            return

        verb = "Added" if vote["voted"] else "Removed"
        await interaction.response.send_message(
            (
                f"{verb} your simulation consent. "
                f"**{vote['votes']}/{vote['participants']}** participants agree."
            ),
            ephemeral=True,
        )
        await self.session.refresh_public_message()


# Backward-compatible name used by older imports.
RaidActionView = RaidPublicView


async def begin_raid(
    lobby,
    *,
    practice_mode=False,
):
    from .scenario_notices import current_scenario_revision, require_race_acknowledgements, require_current_scenario_revision
    users = [member["user_id"] for member in lobby.members]
    await asyncio.to_thread(require_race_acknowledgements,users)
    revision = await asyncio.to_thread(current_scenario_revision)
    state = build_raid_state(
        lobby.members,
        lobby.boss,
        practice_mode=practice_mode,
    )
    if not practice_mode:
        reserve_raid_attempts(
            lobby.id,
            lobby.members,
            expected_scenario_revision=revision,
        )
    else:
        await asyncio.to_thread(require_current_scenario_revision, revision)
        await asyncio.to_thread(require_race_acknowledgements,users)
    try:
        session = RaidRaceSession(
            lobby,
            state,
            practice_mode=practice_mode,
        )
        ACTIVE_RAID_RACES[lobby.id] = session
        ACTIVE_RAID_LOBBIES.pop(lobby.id, None)
        session.message = lobby.message
        encounter = raid_encounter(
            lobby.boss,
            [uma.trainee_card_id for uma in state.teams[1]],
        )
        session.encounter = encounter
        if encounter:
            theme = _boss_theme(lobby.boss)
            await lobby.message.edit(
                content=None,
                embed=discord.Embed(
                    title=(
                        f"{RUN_EMOJI} "
                        f"{lobby.boss['race']['name']}"
                    ),
                    description=(
                        f"**Race:** {lobby.boss['race']['name']}\n"
                        f"**Racetrack:** "
                        f"{lobby.boss['race'].get('venue') or 'Unknown'}\n\n"
                        + "\n\n".join(
                            f"**{speaker}:** “{line}”"
                            for speaker, line in encounter["dialogue"]
                        )
                    ),
                    color=theme["color"],
                ),
                view=None,
            )
            await asyncio.sleep(15)
        await lobby.message.edit(
            content=(
                f"{RUN_EMOJI} **{raid_mode_label(lobby.boss)} started!**"
            ),
            embed=session.build_public_embed(),
            view=RaidPublicView(session),
        )
        await session._announce_turn()
        session.timer_generation += 1
        asyncio.create_task(session.timer(session.timer_generation))
    except BaseException:
        if not practice_mode:
            refund_raid_attempts(lobby.id)
        ACTIVE_RAID_RACES.pop(lobby.id, None)
        ACTIVE_RAID_LOBBIES[lobby.id] = lobby
        raise


def create_lobby(user):
    if not raid_day_available():
        raise ValueError("PvE Raid encounters are currently unavailable.")
    boss = get_current_raid_boss()
    information_only = get_attempts_used(user.id) >= 1
    lobby = RaidLobby(
        user,
        boss,
        information_only=information_only,
    )
    if not information_only:
        ACTIVE_RAID_LOBBIES[lobby.id] = lobby
    return lobby
