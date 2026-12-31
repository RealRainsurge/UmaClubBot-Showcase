import asyncio
import re

import discord
from app_core.time_utils import next_data_day_start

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
    TURF_EMOJI,
    WIT_EMOJI,
)
from .game_config import (
    DAILY_LEGEND_ATTEMPTS_PER_DAY,
    DAILY_LEGEND_CLEAR_CARATS,
    DAILY_LEGEND_CLEAR_STAR_PIECES,
    DAILY_LEGEND_NORMAL_STAT_MULTIPLIER,
)
from .legend_races import (
    build_daily_legend_state,
    calculate_legend_build_stats,
    complete_legend_attempt,
    consume_legend_attempt,
    get_daily_legend,
    get_legend_progress,
    player_legend_unique_skill_available,
    record_legend_victory,
    refund_legend_attempt,
    resolve_daily_legend_turn,
)
from .interaction_security import interaction_belongs_to_owner
from .race_dialogue import legend_encounter, legend_line
from .race_engine import is_push_target_eligible
from .race_result_dialogue import legend_result_dialogue
from .race_results import (
    format_race_results,
    format_race_results_header,
)
from .race_views import _mood_emoji
from .stats import calculate_uma_stats, load_raw_trainee_cards
from .support_decks import deck_is_complete
from .unique_skills import get_unique_skill

ACTIVE_DAILY_LEGEND_RACES = {}
PENDING_DAILY_LEGEND_STARTS = set()


def _bar(position, distance, length=15):
    ratio = max(0.0, min(1.0, float(position) / max(1.0, float(distance))))
    filled = min(length, int(ratio * length))
    return "█" * filled + "░" * (length - filled)


def _legend_title(legend):
    if str(legend.get("surface") or "").lower() == "dirt":
        condition_emoji = DIRT_EMOJI
    else:
        condition_emoji = {
            "sprint": SPRINT_EMOJI,
            "mile": MILE_EMOJI,
            "medium": MEDIUM_EMOJI,
            "long": LONG_EMOJI,
        }.get(
            str(legend.get("distance_category") or "").lower(),
            RUN_EMOJI,
        )
    display_name = re.sub(
        r"\s+\([^()]+\)$",
        "",
        str(legend.get("display_name") or "Daily Legend"),
    ).strip()
    return f"{condition_emoji} Daily Legend Race — {display_name}"


def build_legend_overview_embed(user_id):
    legend = get_daily_legend()
    progress = get_legend_progress(user_id, legend["date"])
    boost_key = str(legend.get("aptitude_boost", "")).strip().lower()
    card_data = legend.get("card_data", {})
    stat_values = {
        name: int(round(value))
        for name, value in calculate_legend_build_stats(
            card_data,
            DAILY_LEGEND_NORMAL_STAT_MULTIPLIER,
        ).items()
    }
    raw_aptitudes = list(card_data.get("aptitude", []))
    aptitude_keys = ("turf", "dirt", "sprint", "mile", "medium", "long")
    aptitudes = {
        key: str(raw_aptitudes[index] if index < len(raw_aptitudes) else "G").upper()
        for index, key in enumerate(aptitude_keys)
    }
    # Preview the configured +1 aptitude only when it actually improves a
    # weaker grade. A and S are intentionally left unchanged.
    if boost_key in aptitudes:
        order = ["G", "F", "E", "D", "C", "B", "A", "S"]
        current = aptitudes[boost_key]
        if current in order and current not in {"A", "S"}:
            aptitudes[boost_key] = order[
                min(order.index(current) + 1, order.index("A"))
            ]
    unique_skill_name = str(legend.get("unique_skill_name") or "None")
    expiry = int(next_data_day_start().timestamp())
    embed = discord.Embed(
        title=_legend_title(legend),
        description=(
            f"**{legend['display_name']}:** “{legend_line(legend)}”\n\n"
            f"**Race:** {legend['race_name']}\n"
            f"**Racetrack:** {legend.get('venue') or 'Unknown'}\n"
            f"**Surface:** {str(legend['surface']).title()}\n"
            f"**Distance:** {int(legend['distance_meters']):,}m "
            f"({str(legend['distance_category']).title()})\n"
            f"**Legend Aptitude Boost:** "
            f"{boost_key.replace('_', ' ').title() + ' +1 tier' if boost_key else 'None'}\n\n"
            f"**Attempts Remaining:** {progress['attempts_remaining']}/"
            f"{DAILY_LEGEND_ATTEMPTS_PER_DAY}\n"
            f"**Today's Clear Reward:** {DAILY_LEGEND_CLEAR_CARATS:,} Carats "
            f"and {DAILY_LEGEND_CLEAR_STAR_PIECES:,} Star Pieces\n"
            f"**Reward Status:** "
            f"{'Claimed' if progress['reward_claimed'] else 'Available'}\n"
            f"**Time Remaining:** <t:{expiry}:R>\n\n"
            "Choose one of your equipped trainees to challenge today's Legend. "
            "Any version of the same Umamusume as the Legend is prohibited."
        ),
        color=discord.Color.gold(),
    )
    embed.add_field(
        name="Unique Skill",
        value=f"**{unique_skill_name}**",
        inline=False,
    )
    embed.add_field(
        name="Stats",
        value=(
            f"{SPEED_EMOJI} Speed: **{stat_values['speed']:,}**\n"
            f"{STAMINA_EMOJI} Stamina: **{stat_values['stamina']:,}**\n"
            f"{POWER_EMOJI} Power: **{stat_values['power']:,}**\n"
            f"{GUTS_EMOJI} Guts: **{stat_values['guts']:,}**\n"
            f"{WIT_EMOJI} Wit: **{stat_values['wit']:,}**"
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
    return embed


class DailyLegendOwnedView(discord.ui.View):
    def __init__(self, owner_id, timeout=600):
        super().__init__(timeout=timeout)
        self.owner_id = int(owner_id)

    async def interaction_check(self, interaction):
        return await interaction_belongs_to_owner(
            interaction,
            self.owner_id,
            message="This Daily Legend Race belongs to another trainer.",
        )


class DailyLegendTraineeSelect(discord.ui.Select):
    def __init__(self, parent_view, options):
        self.parent_view = parent_view
        super().__init__(
            placeholder="Choose your challenger",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction):
        await interaction.response.defer()
        team_slot = int(self.values[0])

        if (
            self.parent_view.owner_id in ACTIVE_DAILY_LEGEND_RACES
            or self.parent_view.owner_id in PENDING_DAILY_LEGEND_STARTS
        ):
            await interaction.followup.send(
                "❌ You already have an active Daily Legend Race.",
                ephemeral=True,
            )
            return

        legend = get_daily_legend()
        progress = get_legend_progress(self.parent_view.owner_id, legend["date"])

        if progress["attempts_remaining"] <= 0:
            await interaction.followup.send(
                "❌ You have already used all 3 Daily Legend attempts today.",
                ephemeral=True,
            )
            return

        try:
            from .scenario_notices import current_scenario_revision, require_current_scenario_revision, require_race_acknowledgements
            await asyncio.to_thread(require_race_acknowledgements,(self.parent_view.owner_id,))
            scenario_revision = await asyncio.to_thread(current_scenario_revision)
            calculated = calculate_uma_stats(
                self.parent_view.owner_id,
                team_slot,
            )
            if not calculated:
                raise ValueError("That team slot does not have an equipped trainee.")
            encounter = legend_encounter(
                legend,
                calculated["trainee_card_id"],
            )
            secret_difficulty = bool(
                encounter and encounter.get("title")
            )
            state = build_daily_legend_state(
                self.parent_view.owner_id,
                team_slot,
                legend,
                secret_difficulty=secret_difficulty,
            )
            await asyncio.to_thread(require_current_scenario_revision,scenario_revision)
        except ValueError as error:
            await interaction.edit_original_response(
                content=f"❌ {error}",
                embed=None,
                view=None,
            )
            return

        player = state.teams[1][0]
        difficulty_name = (
            "Secret"
            if secret_difficulty
            else "Normal"
        )
        confirm_view = DailyLegendConfirmView(
            owner_id=self.parent_view.owner_id,
            legend=legend,
            state=state,
            encounter=encounter,
            scenario_revision=scenario_revision,
        )

        embed = discord.Embed(
            title="🏆 Confirm Daily Legend Race",
            description=(
                f"**Your Challenger:** {player.display_name}\n"
                f"**Daily Legend:** {legend['display_name']}\n\n"
                f"**Race:** {legend['race_name']}\n"
                f"**Racetrack:** {legend.get('venue') or 'Unknown'}\n"
                f"**Surface:** {str(legend['surface']).title()}\n"
                f"**Distance:** {int(legend['distance_meters']):,}m "
                f"({str(legend['distance_category']).title()})\n\n"
                f"**Attempts Remaining:** {progress['attempts_remaining']}/"
                f"{DAILY_LEGEND_ATTEMPTS_PER_DAY}\n"
                f"**Difficulty:** {difficulty_name}\n\n"
                "Press **Begin Race** when you are ready. "
                "Your attempt is not used until the race begins."
            ),
            color=discord.Color.gold(),
        )

        await interaction.edit_original_response(
            content=None,
            embed=embed,
            view=confirm_view,
        )


class DailyLegendConfirmView(DailyLegendOwnedView):
    def __init__(self, owner_id, legend, state, encounter, *, scenario_revision=Ellipsis):
        super().__init__(owner_id, timeout=180)
        self.legend = legend
        self.state = state
        self.encounter = encounter
        from .scenario_notices import current_scenario_revision
        self.scenario_revision = current_scenario_revision() if scenario_revision is Ellipsis else scenario_revision

    @discord.ui.button(
        label="Begin Race",
        style=discord.ButtonStyle.success,
    )
    async def begin_race(self, interaction, button):
        if (
            self.owner_id in ACTIVE_DAILY_LEGEND_RACES
            or self.owner_id in PENDING_DAILY_LEGEND_STARTS
        ):
            await interaction.response.send_message(
                "❌ You already have an active Daily Legend Race.",
                ephemeral=True,
            )
            return

        progress = get_legend_progress(self.owner_id, self.legend["date"])
        if progress["attempts_remaining"] <= 0:
            await interaction.response.send_message(
                "❌ You have already used all 3 Daily Legend attempts today.",
                ephemeral=True,
            )
            return

        PENDING_DAILY_LEGEND_STARTS.add(self.owner_id)
        attempt_session_id = None

        try:
            await interaction.response.defer()
            from .scenario_notices import require_race_acknowledgements, require_current_scenario_revision
            await asyncio.to_thread(require_race_acknowledgements,(self.owner_id,))
            await asyncio.to_thread(require_current_scenario_revision,self.scenario_revision)

            if self.encounter:
                await interaction.edit_original_response(
                    content=None,
                    embed=discord.Embed(
                        title=_legend_title(self.legend),
                        description=(
                            f"**Race:** {self.legend['race_name']}\n"
                            f"**Racetrack:** "
                            f"{self.legend.get('venue') or 'Unknown'}\n\n"
                            + "\n\n".join(
                                f"**{speaker}:** “{line}”"
                                for speaker, line in self.encounter["dialogue"]
                            )
                        ),
                        color=discord.Color.gold(),
                    ),
                    view=None,
                )
                await asyncio.sleep(15)

            attempt = consume_legend_attempt(
                self.owner_id,
                self.legend["date"],
                expected_scenario_revision=self.scenario_revision,
            )
            attempt_session_id = attempt["session_id"]

            session = DailyLegendRaceSession(
                owner=interaction.user,
                legend=self.legend,
                state=self.state,
                attempt_session_id=attempt_session_id,
                encounter=self.encounter,
            )
            ACTIVE_DAILY_LEGEND_RACES[self.owner_id] = session

            await interaction.edit_original_response(
                content=None,
                embed=session.build_embed(),
                view=session.view,
            )
            await interaction.channel.send(
                f"{RUN_EMOJI} **Turn {self.state.turn_number} begins!**",
                delete_after=3,
            )
        except BaseException as error:
            if attempt_session_id:
                refund_legend_attempt(attempt_session_id)

            ACTIVE_DAILY_LEGEND_RACES.pop(self.owner_id, None)
            if not isinstance(error, Exception):
                raise

            await interaction.edit_original_response(
                content=f"❌ The Daily Legend Race could not start: {error}",
                embed=None,
                view=None,
            )
        finally:
            PENDING_DAILY_LEGEND_STARTS.discard(self.owner_id)

    @discord.ui.button(
        label="Choose Another Trainee",
        style=discord.ButtonStyle.secondary,
    )
    async def choose_another(self, interaction, button):
        await interaction.response.defer()

        await interaction.edit_original_response(
            content=None,
            embed=build_legend_overview_embed(self.owner_id),
            view=DailyLegendSelectView(self.owner_id),
        )


class DailyLegendSelectView(DailyLegendOwnedView):
    def __init__(self, owner_id):
        super().__init__(owner_id, timeout=600)
        legend = get_daily_legend()
        cards = load_raw_trainee_cards()
        options = []
        for slot in range(1, 4):
            try:
                calculated = calculate_uma_stats(owner_id, slot)
            except ValueError:
                calculated = None
            if not calculated:
                continue
            if not deck_is_complete(owner_id, slot):
                continue
            card = cards.get(int(calculated["trainee_card_id"]), {})
            same_character = int(card.get("char_id", 0)) == int(legend["char_id"])
            label = calculated["display_name"][:100]
            description = f"Team Slot {slot}"
            if same_character:
                description += " • Cannot challenge this Legend"
            options.append(
                discord.SelectOption(
                    label=label,
                    value=str(slot),
                    description=description[:100],
                    default=False,
                )
            )
        self.has_eligible_trainee = bool(options)
        if options:
            self.add_item(DailyLegendTraineeSelect(self, options))


class DailyLegendRaceView(DailyLegendOwnedView):
    def __init__(self, session):
        super().__init__(session.owner.id, timeout=1800)
        self.session = session
        player = session.state.teams[1][0]
        skill_ids = tuple(getattr(player, "_held_unique_skill_ids", ()) or ())
        if not skill_ids:
            skill_ids = (getattr(player, "_held_unique_skill_id", None),)
        active_definitions = [
            definition
            for skill_id in skill_ids
            if (definition := get_unique_skill(skill_id)) is not None and definition.active
        ]
        if any(definition.metadata.get("run_replacement") for definition in active_definitions):
            self.remove_item(self.run)
        self.unique_buttons = []
        self._unique_button_skill_ids = {}
        for definition in active_definitions:
            run_replacement = bool(definition.metadata.get("run_replacement"))
            unique_button = discord.ui.Button(
                label=definition.name[:80],
                style=(
                    discord.ButtonStyle.success
                    if run_replacement
                    else discord.ButtonStyle.secondary
                ),
                row=0 if run_replacement else 1,
            )

            async def unique_callback(interaction, skill_id=definition.skill_id):
                await self._act(
                    interaction,
                    {"action_type": "unique", "skill_id": skill_id},
                )

            unique_button.callback = unique_callback
            self.unique_buttons.append(unique_button)
            self._unique_button_skill_ids[id(unique_button)] = definition.skill_id
            self.add_item(unique_button)
        self.refresh_buttons()

    def refresh_buttons(self):
        player = self.session.state.teams[1][0]
        legend = self.session.state.teams[2][0]
        for child in self.children:
            child.disabled = (
                self.session.state.completed
                or bool(getattr(self.session, "resolving", False))
            )
        if self.run in self.children:
            self.run.disabled = (
                self.session.state.completed or player.stunned_turns > 0
            )
        self.recover.disabled = self.session.state.completed
        self.push.disabled = (
            self.session.state.completed
            or player.stunned_turns > 0
            or self.session.state.turn_number == 1
            or not is_push_target_eligible(
                attacker=player,
                defender=legend,
                turn_number=self.session.state.turn_number,
            )
        )
        for unique_button in self.unique_buttons:
            skill_id = self._unique_button_skill_ids.get(id(unique_button))
            unique_button.disabled = (
                self.session.state.completed
                or not player_legend_unique_skill_available(
                    self.session.state,
                    skill_id,
                )
            )

    async def _act(self, interaction, action):
        try:
            if not interaction.response.is_done():
                await interaction.response.defer()
        except discord.HTTPException as error:
            print(
                "[DAILY LEGEND INTERACTION EXPIRED] "
                f"{type(error).__name__}: {error}"
            )
            return

        if self.session.resolving:
            try:
                await interaction.followup.send(
                    "⏳ This turn is already resolving.",
                    ephemeral=True,
                )
            except discord.HTTPException:
                pass
            return

        self.session.resolving = True
        turn_number = self.session.state.turn_number
        action_type = str(action.get("action_type", "unknown"))

        print(
            "[DAILY LEGEND ACTION] "
            f"user={self.session.owner.id} "
            f"turn={turn_number} "
            f"action={action_type}"
        )

        try:
            try:
                presentations = self.session.resolve(action)
            except Exception as error:
                race_completed = self.session.attempt_finalized
                self.session.abort()
                self.stop()

                try:
                    await asyncio.wait_for(
                        interaction.message.edit(
                            content=(
                                (
                                    "❌ The Daily Legend Race finished, but its "
                                    "completion message or reward hit an internal "
                                    "error. The completed attempt remains consumed."
                                )
                                if race_completed
                                else (
                                    "❌ The Daily Legend Race was interrupted by an "
                                    "internal error. Your attempt was restored."
                                )
                            ),
                            embed=self.session.build_embed(),
                            view=None,
                        ),
                        timeout=20,
                    )
                except (asyncio.TimeoutError, discord.HTTPException):
                    pass

                print(
                    "[DAILY LEGEND RESOLUTION ERROR] "
                    f"{type(error).__name__}: {error}"
                )
                return

            print(
                "[DAILY LEGEND ACTION RESOLVED] "
                f"user={self.session.owner.id} "
                f"next_turn={self.session.state.turn_number}"
            )

            for presentation in presentations:
                try:
                    activation_message = await asyncio.wait_for(
                        interaction.channel.send(
                            embed=discord.Embed(
                                title=presentation["title"],
                                description=presentation["description"],
                                color=discord.Color(
                                    int(
                                        presentation.get(
                                            "color",
                                            discord.Color.red().value,
                                        )
                                    )
                                ),
                            ),
                            delete_after=(
                                3 if presentation.get("rapid") else None
                            ),
                        ),
                        timeout=15,
                    )
                except (asyncio.TimeoutError, discord.HTTPException) as error:
                    print(
                        "[DAILY LEGEND PRESENTATION DELAYED] "
                        f"{type(error).__name__}: {error}"
                    )
                    continue

                if presentation.get("rapid"):
                    await asyncio.sleep(
                        float(presentation.get("delay", 0.15))
                    )
                    continue

                await asyncio.sleep(3)

                try:
                    await activation_message.delete()
                except discord.HTTPException:
                    pass

            self.refresh_buttons()

            panel_updated = True
            try:
                await asyncio.wait_for(
                    interaction.message.edit(
                        embed=self.session.build_embed(),
                        view=self,
                    ),
                    timeout=20,
                )
            except (asyncio.TimeoutError, discord.HTTPException) as error:
                panel_updated = False
                print(
                    "[DAILY LEGEND PANEL UPDATE DELAYED] "
                    f"{type(error).__name__}: {error}"
                )

                try:
                    await interaction.followup.send(
                        "⚠️ The turn was resolved, but Discord delayed the action "
                        "panel update. Use `!legend` to receive a fresh panel.",
                        ephemeral=True,
                    )
                except discord.HTTPException:
                    pass

            if panel_updated and not self.session.state.completed:
                try:
                    await asyncio.wait_for(
                        interaction.channel.send(
                            f"{RUN_EMOJI} **Turn "
                            f"{self.session.state.turn_number} begins!**",
                            delete_after=3,
                        ),
                        timeout=10,
                    )
                except (asyncio.TimeoutError, discord.HTTPException):
                    pass

        except asyncio.CancelledError:
            print(
                "[DAILY LEGEND ACTION CANCELLED] "
                f"user={self.session.owner.id} "
                f"turn={turn_number}"
            )
            raise
        except Exception as error:
            # At this point, the race turn may already have resolved. Do not
            # refund or abort the race merely because Discord failed to display
            # an animation or message.
            print(
                "[DAILY LEGEND DISPLAY ERROR] "
                f"{type(error).__name__}: {error}"
            )
        finally:
            self.session.resolving = False
            self.refresh_buttons()

    async def _simulate_remaining(self, interaction):
        """Resolve a solo Legend without further manual action choices."""
        try:
            if not interaction.response.is_done():
                await interaction.response.defer()
        except discord.HTTPException as error:
            print(
                "[DAILY LEGEND SIMULATION INTERACTION EXPIRED] "
                f"{type(error).__name__}: {error}"
            )
            return

        if self.session.resolving:
            try:
                await interaction.followup.send(
                    "⏳ This Daily Legend Race is already resolving.",
                    ephemeral=True,
                )
            except discord.HTTPException:
                pass
            return

        self.session.resolving = True
        start_turn = int(self.session.state.turn_number)
        simulated_turns = 0
        try:
            while not self.session.state.completed:
                player = self.session.state.teams[1][0]
                stamina_maximum = max(1.0, float(player.stamina_maximum))
                action = {
                    "action_type": (
                        "recover"
                        if float(player.stamina_remaining) <= stamina_maximum * 0.25
                        else "run"
                    )
                }
                # `resolve` owns ordinary completion, rewards, and attempt
                # finalization, so simulated races use the exact same path as
                # a manually played race.
                self.session.resolve(action)
                simulated_turns += 1
                if simulated_turns > 200:
                    raise RuntimeError("Daily Legend simulation exceeded 200 turns.")

            self.stop()
            await asyncio.wait_for(
                interaction.message.edit(
                    content=(
                        f"⏩ Simulated the remaining {simulated_turns} turn"
                        f"{'s' if simulated_turns != 1 else ''} "
                        f"from Turn {start_turn}."
                    ),
                    embed=self.session.build_embed(),
                    view=None,
                ),
                timeout=20,
            )
        except Exception as error:
            race_completed = self.session.attempt_finalized
            self.session.abort()
            self.stop()
            try:
                await asyncio.wait_for(
                    interaction.message.edit(
                        content=(
                            (
                                "❌ The Daily Legend Race completed, but its "
                                "simulation display hit an internal error. The "
                                "completed attempt remains consumed."
                            )
                            if race_completed
                            else (
                                "❌ The Daily Legend simulation was interrupted. "
                                "Your attempt was restored."
                            )
                        ),
                        embed=self.session.build_embed(),
                        view=None,
                    ),
                    timeout=20,
                )
            except (asyncio.TimeoutError, discord.HTTPException):
                pass
            print(
                "[DAILY LEGEND SIMULATION ERROR] "
                f"{type(error).__name__}: {error}"
            )
        finally:
            self.session.resolving = False
            self.refresh_buttons()

    @discord.ui.button(label="Run", emoji=RUN_EMOJI, style=discord.ButtonStyle.success)
    async def run(self, interaction, button):
        await self._act(interaction, {"action_type": "run"})

    @discord.ui.button(
        label="Recover", emoji=RECOVER_EMOJI, style=discord.ButtonStyle.primary
    )
    async def recover(self, interaction, button):
        await self._act(interaction, {"action_type": "recover"})

    @discord.ui.button(label="Push", emoji=PUSH_EMOJI, style=discord.ButtonStyle.danger)
    async def push(self, interaction, button):
        await self._act(
            interaction,
            {
                "action_type": "push",
                "target_team": 2,
                "target_slot": 1,
            },
        )

    @discord.ui.button(
        label="Simulate Rest",
        emoji="⏩",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def simulate_rest(self, interaction, button):
        await self._simulate_remaining(interaction)


class DailyLegendRaceSession:
    def __init__(
        self,
        owner,
        legend,
        state,
        attempt_session_id,
        encounter=None,
    ):
        self.owner = owner
        self.legend = legend
        self.state = state
        self.attempt_session_id = str(attempt_session_id)
        self.encounter = encounter
        self.secret_difficulty = bool(encounter and encounter.get("title"))
        self.view = DailyLegendRaceView(self)
        self.resolving = False
        self.recent_events = []
        self.result_text = None
        self.attempt_finalized = False
        self.state.teams[1][0]._trainer_name = get_club_trainer_name(
            self.owner.id,
            self.owner.display_name,
        )
        self.state.teams[2][0]._trainer_name = str(
            self.legend.get("trainer_name") or "Tracen Academy"
        )

    def resolve(self, player_action):
        if self.state.completed:
            return []
        self.state, _npc_action, presentations = resolve_daily_legend_turn(
            self.state,
            player_action,
        )
        self.recent_events = [
            event.get("message", "")
            for event in self.state.event_log
            if event.get("message")
        ][-8:]
        if self.state.completed:
            if self.state.winner_team == 1:
                reward = record_legend_victory(
                    self.owner.id,
                    self.legend,
                    self.encounter,
                    session_id=self.attempt_session_id,
                )
                self.attempt_finalized = True
                self.result_text = (
                    f"🏆 **Victory!** You defeated {self.legend['display_name']}."
                )
                reward_lines = []
                if reward["daily_reward_granted"]:
                    reward_lines.append(
                        f"• **{reward['daily_carats']:,} Carats** — "
                        "daily clear reward"
                    )
                    reward_lines.append(
                        f"• **{reward['daily_star_pieces']:,} "
                        f"{self.legend['display_name']} Star Pieces** — "
                        "daily clear reward"
                    )
                if reward["matchup_reward_granted"]:
                    reward_lines.append(
                        f"• **{reward['matchup_carats']:,} Carats** — "
                        "first historical matchup clear"
                    )
                    reward_lines.append(
                        f"• **{reward['matchup_star_pieces']:,} "
                        f"{self.legend['display_name']} Star Pieces** — "
                        "first Secret clear"
                    )
                if reward_lines:
                    self.result_text += "\n\n**Rewards**\n" + "\n".join(
                        reward_lines
                    )
                    self.result_text += (
                        f"\n**Total:** {reward['carats']:,} Carats and "
                        f"{reward['star_pieces']:,} Star Pieces"
                    )
                elif self.encounter:
                    self.result_text = (
                        f"🏆 **Victory!** You defeated "
                        f"{self.legend['display_name']} again.\n"
                        "Today's clear reward and this historical matchup's "
                        "first-clear bonus were already claimed."
                    )
                else:
                    self.result_text = (
                        f"🏆 **Victory!** You defeated "
                        f"{self.legend['display_name']} again. "
                        "Today's clear reward was already claimed."
                    )
                if reward.get("title_granted"):
                    self.result_text += (
                        f"\n🏷️ Hidden title unlocked: **{reward['title_granted']}**"
                    )
            else:
                complete_legend_attempt(self.attempt_session_id)
                self.attempt_finalized = True
                self.result_text = (
                    f"💫 **Defeat.** {self.legend['display_name']} won the race."
                )
            ACTIVE_DAILY_LEGEND_RACES.pop(int(self.owner.id), None)
            dialogue = legend_result_dialogue(
                self.legend,
                self.state.teams[1][0].trainee_card_id,
                self.state.winner_team == 1,
            )
            if dialogue:
                self.result_text += "\n\n" + "\n".join(
                    f"**{speaker}:** “{line}”" for speaker, line in dialogue
                )
        return presentations

    def abort(self):
        if not self.attempt_finalized:
            refund_legend_attempt(self.attempt_session_id)
            self.attempt_finalized = True
        ACTIVE_DAILY_LEGEND_RACES.pop(int(self.owner.id), None)

    def build_embed(self):
        conditions = self.state.conditions
        distance = float(conditions.distance_meters)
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
        progress = get_legend_progress(
            self.owner.id,
            self.legend["date"],
        )
        embed = discord.Embed(
            title=_legend_title(self.legend),
            description=(
                f"**{self.legend['display_name']}:** "
                f"“{legend_line(self.legend)}”\n\n"
                f"**Race:** {self.legend['race_name']}\n"
                f"**Difficulty:** "
                f"{'Secret' if self.secret_difficulty else 'Normal'}\n"
                f"**Racetrack:** {conditions.venue or 'Unknown'}\n"
                f"**Turn:** "
                f"{self.state.turn_number}\n"
                f"**Surface:** "
                f"{surface}\n"
                f"**Distance:** "
                f"{distance:,.0f}m "
                f"({distance_category})\n"
                f"**Attempts Remaining:** "
                f"{progress['attempts_remaining']}/"
                f"{DAILY_LEGEND_ATTEMPTS_PER_DAY}\n"
                f"**Stat Thresholds:** "
                f"{stat_thresholds or 'None'}"
            ),
            color=(
                discord.Color.green()
                if (self.state.completed and self.state.winner_team == 1)
                else discord.Color.gold()
            ),
        )
        racers = (
            (
                self.owner.display_name,
                self.state.teams[1][0],
            ),
            (
                "Daily Legend",
                self.state.teams[2][0],
            ),
        )
        for heading, uma in racers:
            displayed_position = min(
                float(uma.position),
                distance,
            )
            progress_bar = _bar(
                displayed_position,
                distance,
                length=13,
            )
            statuses = []
            if uma.finished:
                statuses.append("🏁 Finished")
            elif uma.stamina_remaining <= 0:
                statuses.append("Exhausted")
            if uma.rushed_turns > 0:
                statuses.append(f"{RUSHED_EMOJI} Rushed")
            if uma.stunned_turns > 0:
                statuses.append("💫 Stunned")
            if self.state.turn_number == 1 and uma.late_start:
                statuses.append(f"{LATE_START_EMOJI} Late Start")
            status_text = ""
            if statuses:
                status_text = "\n" + " • ".join(statuses)
            embed.add_field(
                name=heading,
                value=(
                    f"**{uma.display_name}** "
                    f"{_mood_emoji(uma.mood)}\n"
                    + (
                        f"{STAMINA_EMOJI} Stamina: "
                        f"**{uma.stamina_remaining:,.1f}/"
                        f"{uma.stamina_maximum:,.1f}**\n"
                        if heading == self.owner.display_name
                        else ""
                    )
                    + f"`{progress_bar}` "
                    f"{displayed_position:,.1f}"
                    f"/{distance:,.0f}m"
                    f"{status_text}"
                ),
                inline=False,
            )
        if self.recent_events:
            embed.add_field(
                name="Latest Turn",
                value="\n".join(f"• {event}" for event in self.recent_events)[:1024],
                inline=False,
            )
        if self.result_text:
            embed.add_field(
                name="Result",
                value=self.result_text,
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
            embed.set_footer(text="Race completed")
        else:
            embed.set_footer(text=("Choose your action below."))
        return embed
