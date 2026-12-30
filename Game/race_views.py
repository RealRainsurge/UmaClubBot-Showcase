import asyncio
import math
from dataclasses import dataclass, field

import discord

from .accounts import get_club_trainer_name
from .challenges import (
    cancel_active_race,
    save_race_state,
    settle_race_wager,
)
from .emojis import (
    AWFUL_MOOD_EMOJI,
    BAD_MOOD_EMOJI,
    CARAT_EMOJI,
    DIRT_EMOJI,
    GOOD_MOOD_EMOJI,
    GREAT_MOOD_EMOJI,
    LATE_START_EMOJI,
    LONG_EMOJI,
    MEDIUM_EMOJI,
    MILE_EMOJI,
    NORMAL_MOOD_EMOJI,
    PUSH_EMOJI,
    RECOVER_EMOJI,
    RUN_EMOJI,
    RUSHED_EMOJI,
    SPRINT_EMOJI,
    STAMINA_EMOJI,
)
from .race_engine import (
    add_wit_unique_event,
    get_uma,
    is_push_target_eligible,
    resolve_turn,
    roll_action_success,
)
from .race_results import (
    format_race_results,
    format_race_results_header,
)
from .unique_skills import build_unique_skill_presentation, get_unique_skill

ACTIVE_RACES_BY_USER: dict[int, "DiscordRaceSession"] = {}


EVENT_SECTION_TITLES = {
    "movement": "🏃 Movement",
    "interactions": "💥 Interactions",
    "status": "⚡ Status",
    "other": "📌 Other",
}


def _progress_bar(
    position: float,
    distance: float,
    length: int = 13,
) -> str:
    if distance <= 0:
        return "░" * length
    ratio = max(
        0.0,
        min(1.0, position / distance),
    )
    filled = min(
        length,
        int(math.floor(ratio * length)),
    )
    return "█" * filled + "░" * (length - filled)


def _event_category(event) -> str:
    if isinstance(event, dict):
        return str(
            event.get(
                "category",
                "other",
            )
        )
    text = str(event).lower()
    if any(
        keyword in text
        for keyword in (
            "ran ",
            "recover",
            "finish line",
        )
    ):
        return "movement"
    if any(
        keyword in text
        for keyword in (
            "push",
            "clash",
            "duel",
            "guts defense",
            "collided",
            "resisted",
        )
    ):
        return "interactions"
    if any(
        keyword in text
        for keyword in (
            "rushed",
            "stunned",
            "exhausted",
            "late start",
        )
    ):
        return "status"
    return "other"


def _event_message(event) -> str:
    if isinstance(event, dict):
        return str(
            event.get(
                "message",
                "",
            )
        )
    return str(event)


def _condition_emoji(state) -> str:
    conditions = state.conditions
    if str(conditions.surface).lower() == "dirt":
        return DIRT_EMOJI
    return {
        "sprint": SPRINT_EMOJI,
        "mile": MILE_EMOJI,
        "medium": MEDIUM_EMOJI,
        "long": LONG_EMOJI,
    }.get(
        str(conditions.distance_category).lower(),
        RUN_EMOJI,
    )


def _mood_emoji(mood):
    return {
        "great": GREAT_MOOD_EMOJI,
        "good": GOOD_MOOD_EMOJI,
        "normal": NORMAL_MOOD_EMOJI,
        "bad": BAD_MOOD_EMOJI,
        "awful": AWFUL_MOOD_EMOJI,
    }.get(str(mood).lower(), NORMAL_MOOD_EMOJI)


@dataclass
class TurnSubmission:
    actions: dict = field(default_factory=dict)
    submitted: bool = False


class UmaActionSelect(discord.ui.Select):
    def __init__(
        self,
        panel: "RaceActionPanel",
        team_slot: int,
    ):
        self.panel = panel
        self.team_slot = int(team_slot)
        uma = get_uma(
            panel.session.state,
            panel.team_number,
            self.team_slot,
        )
        current_action = panel.selected_actions.get(
            self.team_slot,
            {"action_type": "run"},
        )
        current_value = current_action.get(
            "action_type",
            "run",
        )
        if current_value == "unique" and current_action.get("skill_id"):
            current_value = f"unique:{current_action['skill_id']}"
        if current_value == "push":
            current_value = (
                f"push:"
                f"{current_action.get('target_team')}:"
                f"{current_action.get('target_slot')}"
            )
        options = []
        skill_ids = tuple(getattr(uma, "_held_unique_skill_ids", ()) or ())
        if not skill_ids:
            skill_ids = (getattr(uma, "_held_unique_skill_id", None),)
        unique_definitions = [
            definition for skill_id in skill_ids
            if (definition := get_unique_skill(skill_id)) is not None and definition.active
        ]
        run_replacement = next(
            (definition for definition in unique_definitions
             if definition.metadata.get("run_replacement")),
            None,
        )
        if uma.finished:
            options.append(
                discord.SelectOption(
                    label="Finished",
                    value="finished",
                    description="This trainee has already finished.",
                    default=True,
                )
            )
        else:
            if uma.stunned_turns <= 0:
                options.append(
                    discord.SelectOption(
                        label=(
                            run_replacement.name
                            if run_replacement
                            else "Run"
                        ),
                        value=(f"unique:{run_replacement.skill_id}" if run_replacement else "run"),
                        description=(
                            "Use the held item's Run-replacement skill."
                            if run_replacement
                            else "Move toward the finish line."
                        ),
                        emoji=RUN_EMOJI,
                        default=current_value
                        == (f"unique:{run_replacement.skill_id}" if run_replacement else "run"),
                    )
                )
            # Normal PvP resolves a selected unique as a Run replacement.
            # The other inheritable skills are passive and still apply through
            # the race engine, but are not presented as unusable actions here.
            options.append(
                discord.SelectOption(
                    label="Recover",
                    value="recover",
                    description="Restore 55% of maximum Stamina.",
                    emoji=RECOVER_EMOJI,
                    default=(current_value == "recover"),
                )
            )
            if panel.session.state.turn_number > 1 and uma.stunned_turns <= 0:
                enemy_team = 2 if panel.team_number == 1 else 1
                for target in panel.session.state.teams[enemy_team]:
                    if not is_push_target_eligible(
                        attacker=uma,
                        defender=target,
                        turn_number=(panel.session.state.turn_number),
                    ):
                        continue
                    option_value = f"push:{enemy_team}:{target.team_slot}"
                    options.append(
                        discord.SelectOption(
                            label=(f"Push {target.display_name}")[:100],
                            value=option_value,
                            description=(
                                f"{abs(uma.position - target.position):.1f}m away"
                            )[:100],
                            emoji=PUSH_EMOJI,
                            default=(current_value == option_value),
                        )
                    )
        super().__init__(
            placeholder=(f"{uma.display_name}: choose an action")[:150],
            min_values=1,
            max_values=1,
            options=options,
            row=self.team_slot - 1,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):
        value = self.values[0]
        if value == "run":
            action = {
                "action_type": "run",
            }
        elif value.startswith("unique:"):
            action = {
                "action_type": "unique",
                "skill_id": value.split(":", 1)[1],
            }
        elif value == "recover":
            action = {
                "action_type": "recover",
            }
        elif value == "finished":
            action = {
                "action_type": "finished",
            }
        else:
            _, target_team, target_slot = value.split(":")
            action = {
                "action_type": "push",
                "target_team": int(target_team),
                "target_slot": int(target_slot),
            }
        self.panel.selected_actions[self.team_slot] = action
        self.panel.session.turn_drafts[self.panel.owner_id][self.team_slot] = dict(
            action
        )
        await interaction.response.defer()


class RaceActionPanel(discord.ui.View):
    def __init__(
        self,
        session: "DiscordRaceSession",
        owner_id: int,
        team_number: int,
        turn_number: int,
    ):
        super().__init__(
            timeout=None,
        )
        self.session = session
        self.owner_id = int(owner_id)
        self.team_number = int(team_number)
        self.turn_number = int(turn_number)
        self.selected_actions = self.session.turn_drafts[self.owner_id]
        self.finished = False
        for slot in range(1, 4):
            self.add_item(
                UmaActionSelect(
                    self,
                    slot,
                )
            )

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "❌ This action panel belongs to the other trainer.",
                ephemeral=True,
            )
            return False
        if self.session.state.completed:
            await interaction.response.send_message(
                "❌ This race has already ended.",
                ephemeral=True,
            )
            return False
        if self.turn_number != self.session.state.turn_number:
            await interaction.response.send_message(
                "❌ This action panel is from an earlier turn. "
                "Use **Choose Actions** on the race message "
                "for the current turn.",
                ephemeral=True,
            )
            return False
        submission = self.session.turn_submissions.get(self.owner_id)
        if submission is None:
            await interaction.response.send_message(
                "❌ The current turn is no longer accepting actions.",
                ephemeral=True,
            )
            return False
        if submission.submitted:
            await interaction.response.send_message(
                f"✅ You already submitted your actions for Turn {self.turn_number}.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(
        label="Submit Actions",
        style=discord.ButtonStyle.success,
        emoji="✅",
        row=3,
    )
    async def submit_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):
        push_count = sum(
            1
            for action in self.selected_actions.values()
            if action["action_type"] == "push"
        )
        if push_count > 1:
            await interaction.response.send_message(
                "❌ Only one trainee per team may choose Push each turn.",
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        submitted = await self.session.submit_actions(
            user_id=self.owner_id,
            actions=self.selected_actions,
        )
        if not submitted:
            await interaction.edit_original_response(
                content=("✅ These actions were already submitted for this turn."),
                embed=None,
                view=None,
            )
            return
        self.finished = True
        for child in self.children:
            child.disabled = True
        await interaction.edit_original_response(
            content=(
                f"✅ Actions locked in for Turn "
                f"{self.turn_number}.\n"
                "Waiting for the other trainer."
            ),
            embed=None,
            view=self,
        )


class RaceLogView(discord.ui.View):
    def __init__(
        self,
        session: "DiscordRaceSession",
        viewer_id: int,
    ):
        super().__init__(
            timeout=600,
        )
        self.session = session
        self.viewer_id = int(viewer_id)
        self.page = max(
            0,
            len(session.turn_logs) - 1,
        )
        self.refresh_buttons()

    def refresh_buttons(self):
        self.previous_button.disabled = self.page <= 0
        # Intentionally never disable Next. If the player keeps
        # this window open and a new turn resolves, the same
        # button can immediately move to the newly-created page.
        self.next_button.disabled = False

    def current_embed(self):
        return self.session.build_race_log_embed(
            viewer_id=self.viewer_id,
            page_index=self.page,
        )

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id == self.viewer_id:
            return True
        await interaction.response.send_message(
            "❌ Open your own Race Log from the race message.",
            ephemeral=True,
        )
        return False

    @discord.ui.button(
        label="Previous",
        emoji="◀️",
        style=discord.ButtonStyle.secondary,
        row=0,
    )
    async def previous_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):
        if self.page > 0:
            self.page -= 1
        self.refresh_buttons()
        await interaction.response.edit_message(
            embed=self.current_embed(),
            view=self,
        )

    @discord.ui.button(
        label="Next",
        emoji="▶️",
        style=discord.ButtonStyle.secondary,
        row=0,
    )
    async def next_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):
        latest_page = len(self.session.turn_logs) - 1
        if self.page < latest_page:
            self.page += 1
            self.refresh_buttons()
            await interaction.response.edit_message(
                embed=self.current_embed(),
                view=self,
            )
            return
        await interaction.response.send_message(
            "⏳ No newer turn has been resolved yet.",
            ephemeral=True,
        )

    @discord.ui.button(
        label="Close",
        emoji="✖️",
        style=discord.ButtonStyle.danger,
        row=0,
    )
    async def close_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):
        await interaction.response.edit_message(
            content="Race Log closed.",
            embed=None,
            view=None,
        )


class RacePublicView(discord.ui.View):
    def __init__(
        self,
        session: "DiscordRaceSession",
    ):
        super().__init__(
            timeout=None,
        )
        self.session = session

    @discord.ui.button(
        label="Choose Actions",
        emoji=RUN_EMOJI,
        style=discord.ButtonStyle.primary,
        row=0,
    )
    async def select_actions_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):
        user_id = int(interaction.user.id)
        if user_id not in self.session.user_to_team:
            await interaction.response.send_message(
                "❌ Only the two trainers in this race can select actions.",
                ephemeral=True,
            )
            return
        if self.session.state.completed:
            await interaction.response.send_message(
                "❌ This race has already ended.",
                ephemeral=True,
            )
            return
        submission = self.session.turn_submissions.get(user_id)
        if submission is None:
            await interaction.response.send_message(
                "❌ The next turn is not ready yet.",
                ephemeral=True,
            )
            return
        if submission.submitted:
            await interaction.response.send_message(
                f"✅ You already submitted your actions for "
                f"Turn {self.session.state.turn_number}.",
                ephemeral=True,
            )
            return
        team_number = self.session.user_to_team[user_id]
        view = RaceActionPanel(
            session=self.session,
            owner_id=user_id,
            team_number=team_number,
            turn_number=(self.session.state.turn_number),
        )
        await interaction.response.send_message(
            embed=(self.session.build_action_embed(user_id)),
            view=view,
            ephemeral=True,
        )

    @discord.ui.button(
        label="Race Log",
        emoji="📜",
        style=discord.ButtonStyle.secondary,
        row=0,
    )
    async def race_log_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):
        if not self.session.turn_logs:
            await interaction.response.send_message(
                "📜 No turns have been resolved yet.",
                ephemeral=True,
            )
            return
        view = RaceLogView(
            session=self.session,
            viewer_id=interaction.user.id,
        )
        await interaction.response.send_message(
            embed=view.current_embed(),
            view=view,
            ephemeral=True,
        )


class DiscordRaceSession:
    def __init__(
        self,
        *,
        bot,
        race_id: int,
        state,
        player_one,
        player_two,
        wager: int,
        public_channel,
        race_info=None,
    ):
        self.bot = bot
        self.race_id = int(race_id)
        self.state = state
        self.players = {
            1: player_one,
            2: player_two,
        }
        for team_number, member in self.players.items():
            trainer_name = get_club_trainer_name(
                member.id,
                member.display_name,
            )
            for uma in self.state.teams[team_number]:
                uma._trainer_name = trainer_name
        self.user_to_team = {
            int(player_one.id): 1,
            int(player_two.id): 2,
        }
        self.wager = int(wager)
        self.race_info = dict(race_info or {})
        self.challenge_type = str(
            self.race_info.get("challenge_type") or "race"
        )
        self.public_channel = public_channel
        self.public_message = None
        self.public_view = RacePublicView(self)
        self.action_timeout_seconds = 30
        self.turn_submissions: dict[
            int,
            TurnSubmission,
        ] = {}
        self.turn_drafts: dict[
            int,
            dict,
        ] = {}
        self.turn_logs: list[dict] = []
        self.league_metrics = {
            "umas": {
                f"{int(uma.owner_id)}:{int(uma.trainee_card_id)}": {
                    "successful_actions": 0,
                    "push_impact": 0,
                    "late_entry": None,
                    "comeback_win": 0,
                }
                for team in self.state.teams.values()
                for uma in team
            }
        }
        self.turn_lock = asyncio.Lock()
        self.resolve_lock = asyncio.Lock()
        self.turn_generation = 0
        self.deadline_task = None
        ACTIVE_RACES_BY_USER[int(player_one.id)] = self
        ACTIVE_RACES_BY_USER[int(player_two.id)] = self

    def build_default_actions(
        self,
        user_id: int,
    ) -> dict:
        user_id = int(user_id)
        team_number = self.user_to_team[user_id]
        actions = {}
        for slot in range(1, 4):
            uma = get_uma(
                self.state,
                team_number,
                slot,
            )
            if uma.finished:
                action_type = "finished"
            elif uma.stunned_turns > 0:
                action_type = "recover"
            else:
                skill_ids = tuple(getattr(uma, "_held_unique_skill_ids", ()) or ())
                if not skill_ids:
                    skill_ids = (getattr(uma, "_held_unique_skill_id", None),)
                definition = next(
                    (
                        candidate
                        for skill_id in skill_ids
                        if (candidate := get_unique_skill(skill_id)) is not None
                        and candidate.metadata.get("run_replacement")
                    ),
                    None,
                )
                action_type = (
                    "unique"
                    if definition
                    and definition.metadata.get("run_replacement")
                    else "run"
                )
            actions[slot] = {"action_type": action_type}
            if action_type == "unique":
                actions[slot]["skill_id"] = definition.skill_id
        return actions

    def build_timeout_actions(
        self,
        user_id: int,
    ) -> dict:
        user_id = int(user_id)
        team_number = self.user_to_team[user_id]
        draft = self.turn_drafts.get(user_id, {})
        actions = {}
        push_used = False
        for slot in range(1, 4):
            uma = get_uma(
                self.state,
                team_number,
                slot,
            )
            if uma.finished:
                actions[slot] = {"action_type": "finished"}
                continue
            if uma.stunned_turns > 0:
                actions[slot] = {"action_type": "recover"}
                continue
            skill_ids = tuple(getattr(uma, "_held_unique_skill_ids", ()) or ())
            if not skill_ids:
                skill_ids = (getattr(uma, "_held_unique_skill_id", None),)
            definition = next(
                (
                    candidate
                    for skill_id in skill_ids
                    if (candidate := get_unique_skill(skill_id)) is not None
                    and candidate.metadata.get("run_replacement")
                ),
                None,
            )
            default_type = (
                "unique"
                if definition
                and definition.metadata.get("run_replacement")
                else "run"
            )
            action = dict(draft.get(slot, {"action_type": default_type}))
            if default_type == "unique" and "skill_id" not in action:
                action["skill_id"] = definition.skill_id
            #
            # Only one trainee per team may Push.
            # If an unfinished draft contains multiple
            # Pushes, keep the first one and turn the
            # others into Run.
            #
            if action.get("action_type") == "push":
                if self.state.turn_number == 1 or push_used:
                    action = {"action_type": "run"}
                else:
                    push_used = True
            actions[slot] = action
        return actions

    def build_public_embed(self):
        conditions = self.state.conditions
        distance = float(conditions.distance_meters)
        condition_emoji = _condition_emoji(self.state)
        distance_category = (
            str(conditions.distance_category)
            .replace(
                "_",
                " ",
            )
            .title()
        )
        surface = (
            str(conditions.surface)
            .replace(
                "_",
                " ",
            )
            .title()
        )
        stat_thresholds = ", ".join(
            str(stat).replace("_", " ").title() for stat in conditions.bonus_stats
        )
        league_lines = []
        if self.challenge_type == "season":
            league_lines = [
                "**URA League — Regular Season**",
                f"**{self.players[1].display_name}:** "
                f"Game {self.race_info.get('league_challenger_game_number')}/21",
                f"**{self.players[2].display_name}:** "
                f"Game {self.race_info.get('league_opponent_game_number')}/21",
            ]
        elif self.challenge_type == "season_tiebreak":
            league_lines = ["**URA League — Day 22 Tiebreak**"]
        elif self.challenge_type == "tournament":
            league_lines = [
                "**URA League — Tournament**",
                f"**Series Game:** {self.race_info.get('league_game_number')}",
            ]
        league_text = "\n".join(league_lines)
        if league_text:
            league_text += "\n\n"
        wager_text = (
            "**Free tiebreak — no Carats wagered**"
            if self.challenge_type == "season_tiebreak"
            else f"{CARAT_EMOJI} Wager: **{self.wager:,} Carats each**"
        )
        embed = discord.Embed(
            title=(
                f"{condition_emoji} "
                f"{distance_category} {surface} "
                f"• Turn {self.state.turn_number}"
            ),
            description=(
                league_text
                + f"**Racetrack:** {conditions.venue or 'Unknown'}\n"
                f"**Surface:** {surface}\n"
                f"**Distance:** {distance:,.0f}m ({distance_category})\n"
                f"{wager_text}\n"
                f"**Stat Thresholds:** {stat_thresholds or 'None'}"
            ),
            color=discord.Color.gold(),
        )
        for team_number in (1, 2):
            member = self.players[team_number]
            team_lines = []
            for uma in self.state.teams[team_number]:
                displayed_position = min(
                    float(uma.position),
                    distance,
                )
                statuses = []
                if uma.finished:
                    statuses.append("🏁")
                if self.state.turn_number == 1 and uma.late_start and not uma.finished:
                    statuses.append(LATE_START_EMOJI)
                if uma.rushed_turns > 0 and not uma.finished:
                    statuses.append(RUSHED_EMOJI)
                if uma.stunned_turns > 0 and not uma.finished:
                    statuses.append("💫")
                if uma.stamina_remaining <= 0 and not uma.finished:
                    statuses.append("💔")
                status_text = " " + " ".join(statuses) if statuses else ""
                progress = _progress_bar(
                    displayed_position,
                    distance,
                )
                team_lines.append(
                    f"**{uma.display_name}** "
                    f"{_mood_emoji(uma.mood)}"
                    f"{status_text}\n"
                    f"`{progress}` "
                    f"**{displayed_position:,.1f}m**"
                    f"/{distance:,.0f}m"
                )
            embed.add_field(
                name=member.display_name,
                value="\n\n".join(team_lines),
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
            embed.set_footer(
                text="Race completed • Open Race Log for turn-by-turn results"
            )
        else:
            submitted_count = sum(
                1
                for submission in self.turn_submissions.values()
                if submission.submitted
            )
            embed.set_footer(
                text=(
                    f"Actions submitted: {submitted_count}/2 • "
                    "Missing actions lock in automatically at the deadline"
                )
            )
        return embed

    def build_action_embed(
        self,
        user_id: int,
    ):
        user_id = int(user_id)
        team_number = self.user_to_team[user_id]
        condition_emoji = _condition_emoji(self.state)
        stamina_lines = []

        for slot in range(1, 4):
            uma = get_uma(
                self.state,
                team_number,
                slot,
            )
            stamina_lines.append(
                f"**{uma.display_name}**\n"
                f"{STAMINA_EMOJI} Stamina: "
                f"**{max(0.0, uma.stamina_remaining):,.1f}/"
                f"{max(0.0, uma.stamina_maximum):,.1f}**"
            )

        return discord.Embed(
            title=(
                f"{condition_emoji} Turn "
                f"{self.state.turn_number} • Choose Actions"
            ),
            description="\n\n".join(stamina_lines),
            color=discord.Color.blue(),
        )

    def build_race_log_embed(
        self,
        *,
        viewer_id: int,
        page_index: int,
    ):
        if not self.turn_logs:
            return discord.Embed(
                title="📜 Race Log",
                description="No turns have been resolved yet.",
                color=discord.Color.blue(),
            )
        page_index = max(
            0,
            min(
                int(page_index),
                len(self.turn_logs) - 1,
            ),
        )
        turn_log = self.turn_logs[page_index]
        turn_number = int(turn_log["turn_number"])
        sections = {
            "movement": [],
            "interactions": [],
            "status": [],
            "other": [],
        }
        for event in turn_log["public"]:
            category = _event_category(event)
            sections.setdefault(
                category,
                [],
            ).append(_event_message(event))
        condition_emoji = _condition_emoji(self.state)
        embed = discord.Embed(
            title=(f"{condition_emoji} Turn {turn_number} Results"),
            color=discord.Color.gold(),
        )
        for category in (
            "movement",
            "interactions",
            "status",
            "other",
        ):
            lines = sections.get(
                category,
                [],
            )
            if not lines:
                continue
            embed.add_field(
                name=EVENT_SECTION_TITLES[category],
                value="\n".join(f"• {line}" for line in lines)[:1024],
                inline=False,
            )
        viewer_id = int(viewer_id)
        if viewer_id in self.user_to_team:
            private_events = turn_log["private"].get(
                viewer_id,
                [],
            )
            if private_events:
                embed.add_field(
                    name="🔒 Your Details",
                    value="\n".join(
                        f"• {_event_message(event)}" for event in private_events
                    )[:1024],
                    inline=False,
                )
        if not embed.fields:
            embed.description = "Nothing notable happened this turn."
        embed.set_footer(text=(f"Turn {page_index + 1}/{len(self.turn_logs)}"))
        return embed

    async def refresh_public_message(self):
        if not self.public_message:
            return
        try:
            await self.public_message.edit(
                embed=self.build_public_embed(),
                view=self.public_view,
            )
        except discord.HTTPException:
            pass

    async def show_skill_presentations(self):
        messages = []
        for presentation in self.state.skill_presentations:
            try:
                message = await self.public_channel.send(
                    embed=discord.Embed(
                        title=presentation["title"],
                        description=presentation["description"],
                        color=discord.Color(
                            int(
                                presentation.get(
                                    "color",
                                    discord.Color.purple().value,
                                )
                            )
                        ),
                    ),
                    delete_after=3 if presentation.get("rapid") else None,
                )
                if presentation.get("rapid"):
                    await asyncio.sleep(
                        float(presentation.get("delay", 0.15))
                    )
                    continue
                messages.append(message)
            except discord.HTTPException:
                continue
        if not messages:
            return
        await asyncio.sleep(3)
        for message in messages:
            try:
                await message.delete()
            except discord.HTTPException:
                pass

    async def start(self):
        try:
            self.public_message = await self.public_channel.send(
                embed=self.build_public_embed(),
                view=self.public_view,
            )
            await self.start_turn()
        except Exception as error:
            print("[RACE START ERROR]", repr(error))
            await self.abort_race()

    async def start_turn(self):
        if self.state.completed:
            await self.finish_race()
            return
        #
        # Cancel any deadline still belonging
        # to the previous turn.
        #
        if self.deadline_task is not None and not self.deadline_task.done():
            self.deadline_task.cancel()
        self.turn_generation += 1
        generation = self.turn_generation
        player_one_id = int(self.players[1].id)
        player_two_id = int(self.players[2].id)
        self.turn_submissions = {
            player_one_id: TurnSubmission(),
            player_two_id: TurnSubmission(),
        }
        self.turn_drafts = {
            player_one_id: self.build_default_actions(player_one_id),
            player_two_id: self.build_default_actions(player_two_id),
        }
        await self.refresh_public_message()
        await self.public_channel.send(
            f"{RUN_EMOJI} **Turn {self.state.turn_number} begins!**",
            delete_after=3,
        )
        #
        # Exactly one owned deadline task
        # controls this turn.
        #
        self.deadline_task = asyncio.create_task(self._turn_deadline(generation))

    async def submit_actions(
        self,
        *,
        user_id: int,
        actions: dict,
    ) -> bool:
        user_id = int(user_id)

        if self.state.completed:
            return False

        if user_id not in self.turn_submissions:
            return False

        resolve_generation = None

        async with self.turn_lock:
            submission = self.turn_submissions[user_id]

            if submission.submitted:
                return False

            submission.actions = {
                int(slot): dict(action)
                for slot, action in actions.items()
            }
            submission.submitted = True

            if all(
                item.submitted
                for item in self.turn_submissions.values()
            ):
                resolve_generation = self.turn_generation

        await self.refresh_public_message()

        if resolve_generation is not None:
            try:
                await self.resolve_current_turn(resolve_generation)
            except Exception as error:
                print("[RACE TURN ERROR]", repr(error))
                await self.abort_race()

        return True

    async def _turn_deadline(
        self,
        generation: int,
    ):
        try:
            await asyncio.sleep(self.action_timeout_seconds)
        except asyncio.CancelledError:
            return

        resolve_generation = None

        async with self.turn_lock:
            if (
                generation != self.turn_generation
                or self.state.completed
            ):
                return

            for user_id, submission in self.turn_submissions.items():
                if submission.submitted:
                    continue

                submission.actions = self.build_timeout_actions(user_id)
                submission.submitted = True

            resolve_generation = generation

        await self.refresh_public_message()

        if resolve_generation is not None:
            try:
                await self.resolve_current_turn(resolve_generation)
            except asyncio.CancelledError:
                return
            except Exception as error:
                print("[RACE DEADLINE ERROR]", repr(error))
                await self.abort_race()

    async def resolve_current_turn(
        self,
        expected_generation: int,
    ):
        async with self.resolve_lock:
            if self.state.completed:
                return

            if int(expected_generation) != int(self.turn_generation):
                print(
                    "[RACE RESOLUTION SKIPPED] "
                    f"Expected generation {expected_generation}, "
                    f"current generation {self.turn_generation}."
                )
                return

            await self._resolve_current_turn_locked()


    async def _resolve_current_turn_locked(self):
        current_task = asyncio.current_task()
        #
        # Stop the active deadline unless this function is being called by that deadline.
        #
        if (
            self.deadline_task is not None
            and self.deadline_task is not current_task
            and not self.deadline_task.done()
        ):
            self.deadline_task.cancel()
        self.deadline_task = None
        #
        # Invalidate any stale deadline callbacks.
        #
        self.turn_generation += 1
        player_one_id = int(self.players[1].id)
        player_two_id = int(self.players[2].id)
        resolved_turn_number = self.state.turn_number
        submitted_actions = {
            (team_number, int(slot)): dict(action)
            for team_number, user_id in (
                (1, player_one_id),
                (2, player_two_id),
            )
            for slot, action in self.turn_submissions[user_id].actions.items()
        }
        pending_presentations = []
        for team_number, user_id in (
            (1, player_one_id),
            (2, player_two_id),
        ):
            actions = self.turn_submissions[user_id].actions
            for team_slot, action in actions.items():
                uma = get_uma(self.state, team_number, team_slot)
                uma._using_run_replacement = False
                if action.get("action_type") != "unique":
                    continue
                skill_id = str(action.get("skill_id") or "").strip()
                held_skill_ids = tuple(
                    getattr(uma, "_held_unique_skill_ids", ()) or ()
                )
                if not held_skill_ids:
                    held_skill_ids = (
                        getattr(uma, "_held_unique_skill_id", None),
                    )
                definition = get_unique_skill(skill_id)
                if definition is None or skill_id not in held_skill_ids:
                    definition = None
                if not definition or not definition.metadata.get("run_replacement"):
                    action["action_type"] = "run"
                    continue
                check = roll_action_success(
                    uma.race_stats["wit"],
                    state=self.state,
                    uma=uma,
                )
                add_wit_unique_event(self.state, uma, check)
                uma._forced_run_check = check
                uma._using_run_replacement = True
                action["action_type"] = "run"
                if check["succeeded"] and not getattr(
                    uma,
                    "_run_replacement_presented",
                    False,
                ):
                    presentation = build_unique_skill_presentation(
                        definition.skill_id,
                        uma.display_name,
                    )
                    if presentation:
                        pending_presentations.append(presentation)
                    uma._run_replacement_presented = True
        self.state = resolve_turn(
            self.state,
            self.turn_submissions[player_one_id].actions,
            self.turn_submissions[player_two_id].actions,
        )
        self.state.skill_presentations.extend(pending_presentations)
        public_turn_events = list(self.state.event_log)
        private_turn_events = {
            int(owner_id): list(events)
            for owner_id, events in self.state.private_event_logs.items()
        }
        self._record_league_turn_metrics(
            resolved_turn_number,
            submitted_actions,
            public_turn_events,
        )
        self.turn_logs.append(
            {
                "turn_number": resolved_turn_number,
                "public": public_turn_events,
                "private": private_turn_events,
            }
        )
        await self.show_skill_presentations()
        if not save_race_state(self.race_id, self.state, status="active"):
            await self.abort_race()
            return
        await self.refresh_public_message()
        if self.state.completed:
            await self.finish_race()
        else:
            await self.start_turn()

    async def finish_race(self):
        winner_id = self.state.winner_owner_id
        winner_team = self.state.winner_team
        if winner_id is None or winner_team is None:
            raise ValueError("The completed race has no winner.")
        self._finalize_league_metrics()
        self.state._league_metrics = self.league_metrics
        settled = settle_race_wager(
            race_id=self.race_id,
            winner_id=winner_id,
            race_state=self.state,
        )
        if not settled:
            await self.abort_race()
            return
        winner_member = self.players[winner_team]
        loser_team = 2 if winner_team == 1 else 1
        loser_member = self.players[loser_team]
        self._remove_active_registration()
        embed = self.build_public_embed()
        embed.title = f"🏆 {winner_member.display_name} Wins!"
        reward_line = (
            "**This tiebreak was free.**"
            if self.challenge_type == "season_tiebreak"
            else f"**Wager prize:** {self.wager * 2:,} Carats"
        )
        embed.description = (
            f"## {self.state.winning_uma_name} "
            "crossed the finish line first!\n\n"
            f"**Winner:** {winner_member.mention}\n"
            f"**Opponent:** {loser_member.mention}\n"
            f"{reward_line}"
        )
        embed.color = discord.Color.green()
        embed.set_footer(
            text=("Race complete • Open Race Log for the full turn-by-turn history")
        )
        self.public_view.select_actions_button.disabled = True
        if self.public_message:
            await self.public_message.edit(
                embed=embed,
                view=self.public_view,
            )

    async def abort_race(self):
        current_task = asyncio.current_task()
        if (
            self.deadline_task is not None
            and self.deadline_task is not current_task
            and not self.deadline_task.done()
        ):
            self.deadline_task.cancel()
        self.deadline_task = None
        cancelled = cancel_active_race(self.race_id)
        self._remove_active_registration()
        self.public_view.select_actions_button.disabled = True
        if self.public_message:
            try:
                await self.public_message.edit(view=self.public_view)
            except discord.HTTPException:
                pass
        if cancelled:
            try:
                await self.public_channel.send(
                    "❌ The race was cancelled after an internal error. "
                    "Both escrowed wagers were refunded."
                )
            except discord.HTTPException:
                pass

    def _remove_active_registration(self):
        for player in self.players.values():
            user_id = int(player.id)
            if ACTIVE_RACES_BY_USER.get(user_id) is self:
                ACTIVE_RACES_BY_USER.pop(user_id, None)

    def _record_league_turn_metrics(
        self,
        turn_number,
        submitted_actions,
        public_events,
    ):
        distance = float(self.state.conditions.distance_meters)
        threshold = distance * 0.80
        for team in self.state.teams.values():
            for uma in team:
                key = f"{int(uma.owner_id)}:{int(uma.trainee_card_id)}"
                metric = self.league_metrics["umas"][key]
                action = submitted_actions.get(
                    (int(uma.team_number), int(uma.team_slot)), {}
                )
                if (
                    action.get("action_type") in {"run", "recover", "push", "unique"}
                    and uma.last_action_succeeded is True
                ):
                    metric["successful_actions"] += 1
                if metric["late_entry"] is None and float(uma.position) >= threshold:
                    metric["late_entry"] = [int(turn_number), float(uma.position)]
        severity_points = {
            "narrow": 1,
            "clear": 2,
            "dominant": 3,
            "overwhelming": 4,
        }
        for event in public_events:
            message = str(event.get("message", event))
            lowered = message.casefold()
            severity = next(
                (name for name in severity_points if name in lowered),
                None,
            )
            if severity is None:
                continue
            for team in self.state.teams.values():
                for uma in team:
                    name = str(uma.display_name)
                    winner_phrases = (
                        f"{name} won a {severity}",
                        f"{name} broke through",
                        f"{name} resisted",
                        f"{name}'s Tremendous Machine",
                    )
                    if any(phrase.casefold() in lowered for phrase in winner_phrases):
                        key = f"{int(uma.owner_id)}:{int(uma.trainee_card_id)}"
                        self.league_metrics["umas"][key]["push_impact"] += (
                            severity_points[severity]
                        )
                        break

    def _finalize_league_metrics(self):
        if self.state.winner_team is None or self.state.winning_uma_slot is None:
            return
        winner = get_uma(
            self.state,
            int(self.state.winner_team),
            int(self.state.winning_uma_slot),
        )
        winner_key = f"{int(winner.owner_id)}:{int(winner.trainee_card_id)}"
        winner_entry = self.league_metrics["umas"][winner_key]["late_entry"]
        if winner_entry is None:
            return
        for team in self.state.teams.values():
            for uma in team:
                if int(uma.team_number) == int(winner.team_number):
                    continue
                key = f"{int(uma.owner_id)}:{int(uma.trainee_card_id)}"
                enemy_entry = self.league_metrics["umas"][key]["late_entry"]
                if enemy_entry is None:
                    continue
                entered_later = winner_entry[0] > enemy_entry[0]
                entered_behind_same_turn = (
                    winner_entry[0] == enemy_entry[0]
                    and winner_entry[1] < enemy_entry[1]
                )
                if entered_later or entered_behind_same_turn:
                    self.league_metrics["umas"][winner_key]["comeback_win"] = 1
                    return
def get_active_discord_race(
    user_id: int,
):
    return ACTIVE_RACES_BY_USER.get(int(user_id))
